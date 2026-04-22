"""Screener Service - 多维度选股筛选引擎

数据源:
- yfinance: S&P 500 成分股列表 + 行情/估值快照
- yfinance: ETF holdings (主题板块动态股票池)
- 技术面: RSI/趋势/均线
- 基本面: PE/PEG/盈利增长/分析师共识
- 动量: 1月涨跌幅
"""
import logging
import time
import random
from datetime import datetime, timezone, timedelta
from curl_cffi import requests as curl_requests
import yfinance as yf
import pandas as pd
from typing import Dict, Any, List, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

logger = logging.getLogger(__name__)

# --- 全局请求限流 ---
_last_request_time = 0
_MIN_REQUEST_INTERVAL = 1.2

# --- curl_cffi Session（impersonate chrome，防风控）---
_yf_session: curl_requests.Session | None = None


def _get_yf_session() -> curl_requests.Session:
    global _yf_session
    if _yf_session is None:
        _yf_session = curl_requests.Session(impersonate="chrome")
    return _yf_session


def _rate_limit():
    global _last_request_time
    now = time.time()
    elapsed = now - _last_request_time
    if elapsed < _MIN_REQUEST_INTERVAL:
        time.sleep(_MIN_REQUEST_INTERVAL - elapsed + random.uniform(0, 0.3))
    _last_request_time = time.time()


def _retry_with_backoff(func, *args, max_retries=3, **kwargs):
    for attempt in range(max_retries):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            if attempt == max_retries - 1:
                raise
            wait = (2 ** attempt) + random.uniform(0, 1)
            logger.warning(f"yfinance request failed (attempt {attempt+1}/{max_retries}), retrying in {wait:.1f}s: {e}")
            time.sleep(wait)

# ── 主题 ETF → 动态持仓 ─────────────────────────────────────
_THEME_ETFS = {
    "sp500": "SPY",
    "nasdaq100": "QQQ",
    "semiconductor": "SMH",
    "ai": "BOTZ",
    "crypto": "BITQ",
    "defense": "ITA",
    "china": "KWEB",
    "clean_energy": "ICLN",
    "cybersecurity": "CIBR",
    "cloud": "SKYY",
    "biotech": "XBI",
    "ev": "DRIV",
    "space": "UFO",
    "gold_miners": "GDX",
    "robotics": "ROBO",
    "nuclear": "URA",
    "lithium": "LIT",
    "fintech": "FINX",
}

_BJT = timezone(timedelta(hours=8))
_CACHE_RESET_HOUR = 8  # 北京时间每天 8:00 失效


def _cache_expired(ts: float) -> bool:
    """判断缓存是否过期：跨过了北京时间当天 8:00 就失效"""
    cached_bjt = datetime.fromtimestamp(ts, tz=_BJT)
    now_bjt = datetime.now(_BJT)
    today_reset = now_bjt.replace(hour=_CACHE_RESET_HOUR, minute=0, second=0, microsecond=0)
    if now_bjt < today_reset:
        today_reset -= timedelta(days=1)
    return cached_bjt < today_reset


# ETF 持仓缓存: {etf: {"symbols": [...], "ts": timestamp}}
_etf_holdings_cache: Dict[str, Dict] = {}

# info 缓存: {symbol: {"info": {...}, "ts": timestamp}}
_info_cache: Dict[str, Dict] = {}


def _fetch_etf_holdings(etf_symbol: str, max_holdings: int = 50) -> List[str]:
    """从 yfinance 获取 ETF 持仓，过滤非美股，返回 symbol 列表"""
    cached = _etf_holdings_cache.get(etf_symbol)
    if cached and not _cache_expired(cached["ts"]):
        return cached["symbols"]

    try:
        _rate_limit()
        session = _get_yf_session()
        etf = yf.Ticker(etf_symbol, session=session)
        funds_data = etf.get_funds_data()
        holdings_df = funds_data.top_holdings
        if holdings_df is None or holdings_df.empty:
            logger.warning(f"[ETF] No holdings data for {etf_symbol}")
            return []

        symbols = []
        for sym in holdings_df.index.tolist():
            sym = str(sym).strip()
            # 过滤非美股 (含 . 的通常是外国股票如 9988.HK, ABBN.SW)
            if "." in sym:
                continue
            # 过滤明显无效的
            if not sym or len(sym) > 6:
                continue
            symbols.append(sym.upper())

        symbols = symbols[:max_holdings]
        _etf_holdings_cache[etf_symbol] = {"symbols": symbols, "ts": time.time()}
        logger.info(f"[ETF] {etf_symbol}: fetched {len(symbols)} US holdings")
        return symbols
    except Exception as e:
        logger.warning(f"[ETF] Failed to fetch holdings for {etf_symbol}: {e}")
        return []

# ── 板块预设股票池 ──────────────────────────────────────────
# S&P 500 核心成分股（精选 100 只高流动性，ETF 动态持仓优先）
_SP500_CORE = [
    "AAPL", "MSFT", "AMZN", "NVDA", "GOOGL", "META", "TSLA", "BRK-B", "UNH", "JNJ",
    "JPM", "V", "XOM", "PG", "MA", "HD", "CVX", "MRK", "ABBV", "LLY",
    "PEP", "KO", "COST", "AVGO", "TMO", "MCD", "WMT", "CSCO", "ACN", "ABT",
    "CRM", "DHR", "LIN", "NEE", "TXN", "PM", "UNP", "RTX", "ORCL", "HON",
    "LOW", "AMGN", "IBM", "QCOM", "INTC", "AMD", "CAT", "BA", "GE", "AMAT",
    "SBUX", "GS", "BLK", "AXP", "MS", "ISRG", "MDLZ", "ADI", "GILD", "BKNG",
    "SYK", "VRTX", "REGN", "LRCX", "PANW", "KLAC", "SNPS", "CDNS", "MRVL", "NXPI",
    "CME", "PGR", "ADP", "MMC", "CB", "SCHW", "MU", "PYPL", "NOW", "ADBE",
    "CL", "SO", "DUK", "SHW", "ITW", "EMR", "PH", "ETN", "APD", "WM",
    "FDX", "NSC", "DE", "UBER", "ABNB", "COIN", "PLTR", "SNOW", "CRWD", "NET",
]

# NASDAQ 100 核心成分股（精选 100 只，ETF QQQ 动态持仓优先）
_NDX100_CORE = [
    "AAPL", "MSFT", "AMZN", "NVDA", "GOOGL", "META", "TSLA", "AVGO", "COST", "ADBE",
    "AMD", "QCOM", "INTC", "TXN", "AMAT", "LRCX", "KLAC", "MU", "MRVL", "NXPI",
    "SNPS", "CDNS", "ON", "SMCI", "ARM", "CRWD", "PANW", "FTNT", "ZS", "DDOG",
    "NET", "SNOW", "MDB", "TEAM", "WDAY", "NOW", "CRM", "ORCL", "CSCO", "IBM",
    "PLTR", "UBER", "ABNB", "BKNG", "PYPL", "ISRG", "GILD", "AMGN", "VRTX", "REGN",
    "MRNA", "ILMN", "DXCM", "IDXX", "AZN", "MELI", "PDD", "LULU", "MNST", "KDP",
    "MDLZ", "PEP", "KO", "SBUX", "CPRT", "ODFL", "FAST", "CTAS", "PAYX", "ADP",
    "CEG", "VST", "GEHC", "HON", "GE", "CAT", "DE", "ETN", "LIN", "ASML",
    "TSM", "MSTR", "COIN", "HOOD", "DASH", "TTD", "ROKU", "OKTA", "HUBS", "VEEV",
    "FSLR", "ENPH", "BKR", "EXC", "XEL", "DLTR", "ROST", "PCAR", "MCHP", "BIIB",
]

SECTOR_PRESETS = {
    "sp500": _SP500_CORE,
    "nasdaq100": _NDX100_CORE,
    "tech": ["AAPL", "MSFT", "GOOGL", "META", "AMZN", "CRM", "NOW", "ADBE", "ORCL", "CSCO", "IBM", "PANW", "CRWD", "NET", "SNOW", "PLTR", "UBER", "ABNB"],
    "semiconductor": ["NVDA", "AMD", "INTC", "AVGO", "QCOM", "TXN", "AMAT", "LRCX", "KLAC", "MU", "MRVL", "NXPI", "SNPS", "CDNS", "TSM", "ASML", "ON", "SMCI"],
    "crypto": ["COIN", "MSTR", "MARA", "RIOT", "CLSK", "HUT", "BITF", "CIFR", "BTBT", "CORZ"],
    "ai": ["NVDA", "MSFT", "GOOGL", "META", "PLTR", "SNOW", "AI", "SMCI", "DELL", "HPE", "AVGO", "AMD", "CRM", "NOW", "ADBE"],
    "china": ["BABA", "PDD", "JD", "BIDU", "NIO", "LI", "XPEV", "TME", "BILI", "ZH", "FUTU", "TIGR", "TAL", "EDU", "VNET"],
    "finance": ["JPM", "GS", "MS", "BAC", "WFC", "BLK", "SCHW", "AXP", "V", "MA", "CME", "ICE", "PYPL", "SQ", "COIN"],
    "healthcare": ["LLY", "UNH", "JNJ", "MRK", "ABBV", "PFE", "TMO", "AMGN", "GILD", "VRTX", "REGN", "ISRG", "SYK", "MDT", "DHR"],
    "energy": ["XOM", "CVX", "COP", "SLB", "EOG", "MPC", "PSX", "VLO", "OXY", "HAL", "DVN", "FANG", "PXD", "HES"],
    "consumer": ["TSLA", "AMZN", "HD", "MCD", "NKE", "SBUX", "LOW", "TJX", "COST", "WMT", "PG", "KO", "PEP", "CL", "MDLZ"],
    "defense": ["LMT", "RTX", "NOC", "GD", "BA", "LHX", "HII", "TDG", "HWM", "AXON"],
    "clean_energy": ["ENPH", "SEDG", "FSLR", "RUN", "PLUG", "BE", "NEE", "AES", "CSIQ", "JKS"],
    "cybersecurity": ["CRWD", "PANW", "FTNT", "ZS", "S", "OKTA", "CYBR", "TENB", "QLYS", "RPD"],
    "cloud": ["AMZN", "MSFT", "GOOGL", "SNOW", "NET", "DDOG", "MDB", "CFLT", "ESTC", "PATH"],
    "biotech": ["MRNA", "REGN", "VRTX", "GILD", "BIIB", "SGEN", "ALNY", "BMRN", "INCY", "EXAS"],
    "ev": ["TSLA", "RIVN", "LCID", "NIO", "LI", "XPEV", "F", "GM", "QS", "CHPT"],
    "space": ["RKLB", "ASTS", "LUNR", "RDW", "MNTS", "SPIR", "BKSY", "PL", "IRDM", "GSAT"],
    "gold_miners": ["NEM", "GOLD", "AEM", "FNV", "WPM", "GFI", "KGC", "AGI", "AU", "RGLD"],
    "robotics": ["ISRG", "ROK", "TER", "IRBT", "BRKS", "NOVT", "CGNX", "MKSI", "ANET", "ABB"],
    "nuclear": ["CCJ", "UEC", "DNN", "NXE", "LEU", "SMR", "OKLO", "CEG", "VST", "TLN"],
    "lithium": ["ALB", "SQM", "LTHM", "LAC", "PLL", "ALTM", "SGML", "IONQ", "ENVX", "QS"],
    "fintech": ["SQ", "PYPL", "AFRM", "SOFI", "UPST", "NU", "HOOD", "COIN", "BILL", "FOUR"],
}

# 小板块：ticker 数量少，自动放宽筛选条件
_SMALL_SECTORS = {"crypto", "defense", "china", "space", "ev"}
_HIGH_GROWTH_SECTORS = {"ai", "semiconductor", "biotech", "cloud", "cybersecurity", "robotics", "nuclear", "fintech"}


class ScreenerService:
    """多维度选股筛选引擎"""

    def screen(
        self,
        universe: Optional[List[str]] = None,
        sector: Optional[str] = None,
        top_n: int = 20,
        min_market_cap: float = 10e9,
        max_pe: float = 50,
        min_volume: int = 1_000_000,
    ) -> Dict[str, Any]:
        """
        多维度筛选，返回排名结果

        Args:
            universe: 自定义股票池（优先级最高）
            sector: 板块预设 key，从 SECTOR_PRESETS 取股票池
            top_n: 返回前 N 只
            min_market_cap: 最低市值
            max_pe: 最高 PE
            min_volume: 最低日均成交量
        """
        # universe 优先；其次 Finnhub 动态板块；其次 SECTOR_PRESETS 兜底；最后 sp500
        if universe:
            symbols = universe
        elif sector:
            symbols = self._resolve_sector_symbols(sector)
            # 小板块自动放宽筛选条件
            if sector in _SMALL_SECTORS:
                min_market_cap = min(min_market_cap, 1e9)
                max_pe = max(max_pe, 200)
                min_volume = min(min_volume, 100_000)
            elif sector in _HIGH_GROWTH_SECTORS:
                max_pe = max(max_pe, 500)
                min_market_cap = min(min_market_cap, 5e9)
        else:
            symbols = _SP500_CORE

        criteria = {
            "sector": sector,
            "min_market_cap": min_market_cap,
            "max_pe": max_pe,
            "min_volume": min_volume,
        }

        logger.info(f"[Screener] Screening {len(symbols)} stocks...")

        candidates = self._batch_screen(symbols)

        # 过滤
        allow_negative_pe = sector in _HIGH_GROWTH_SECTORS or sector in _SMALL_SECTORS if sector else False
        filtered = []
        for c in candidates:
            if c.get("market_cap", 0) < min_market_cap:
                continue
            pe = c.get("pe_ratio")
            if pe is not None:
                if pe > max_pe:
                    continue
                if pe <= 0 and not allow_negative_pe:
                    continue
            if c.get("volume", 0) < min_volume:
                continue
            filtered.append(c)

        # 评分
        for c in filtered:
            c["score"] = self._compute_score(c)

        # 排序
        filtered.sort(key=lambda x: x["score"], reverse=True)
        top = filtered[:top_n]

        logger.info(
            f"[Screener] {len(candidates)} fetched, "
            f"{len(filtered)} passed filter, top {len(top)} returned"
        )

        return {
            "total_screened": len(candidates),
            "total_passed": len(filtered),
            "criteria": criteria,
            "results": top,
        }

    def _resolve_sector_symbols(self, sector: str) -> List[str]:
        """解析板块对应的股票池：ETF 持仓 > Finnhub 动态 > SECTOR_PRESETS 兜底"""

        # 1) 主题板块：优先从 ETF 持仓动态获取
        if sector in _THEME_ETFS:
            etf = _THEME_ETFS[sector]
            max_n = 100 if sector in ("sp500", "nasdaq100") else 50
            symbols = _fetch_etf_holdings(etf, max_holdings=max_n)
            if symbols:
                logger.info(f"[Screener] Using ETF {etf} holdings for {sector}: {len(symbols)} stocks")
                return symbols
            # ETF 拉取失败，fallback 到 PRESETS
            if sector in SECTOR_PRESETS:
                logger.info(f"[Screener] ETF fallback to PRESETS for {sector}")
                return SECTOR_PRESETS[sector]

        # 2) GICS 板块：优先从 Finnhub universe 获取
        _KEY_TO_GICS = {
            "tech": "Technology",
            "finance": "Financial Services",
            "healthcare": "Healthcare",
            "energy": "Energy",
            "industrials": "Industrials",
            "consumer_cyclical": "Consumer Cyclical",
            "consumer_defensive": "Consumer Defensive",
            "consumer": "Consumer Cyclical",
            "communication": "Communication Services",
            "real_estate": "Real Estate",
            "utilities": "Utilities",
            "materials": "Basic Materials",
        }

        gics_name = _KEY_TO_GICS.get(sector)
        if gics_name:
            try:
                from agent.services.stock_universe import StockUniverseService
                symbols = StockUniverseService().get_stocks_by_sector(gics_name)
                if symbols:
                    if len(symbols) > 100:
                        symbols = symbols[:100]
                    logger.info(f"[Screener] Using Finnhub universe for {sector}: {len(symbols)} stocks")
                    return symbols
            except Exception as e:
                logger.warning(f"[Screener] Finnhub universe failed for {sector}: {e}")

        # 3) Fallback 到 SECTOR_PRESETS
        if sector in SECTOR_PRESETS:
            return SECTOR_PRESETS[sector]

        return _SP500_CORE

    def _batch_screen(self, symbols: List[str]) -> List[Dict[str, Any]]:
        """批量获取：yf.download 一次拉所有K线，info 并发拉"""
        # 1) 批量下载 K 线（单次请求）
        logger.info(f"[Screener] Batch downloading {len(symbols)} symbols...")
        try:
            session = _get_yf_session()
            _rate_limit()
            all_hist = yf.download(
                symbols, period="3mo", interval="1d",
                group_by="ticker", threads=True, progress=False,
                session=session,
            )
        except Exception as e:
            logger.warning(f"[Screener] Batch download failed: {e}")
            all_hist = pd.DataFrame()

        # 2) 并发拉 info（无法批量）
        info_map = {}
        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = {
                executor.submit(self._fetch_info, sym): sym
                for sym in symbols
            }
            for future in as_completed(futures):
                sym = futures[future]
                try:
                    info = future.result(timeout=20)
                    if info:
                        info_map[sym] = info
                except Exception:
                    pass

        # 3) 组装结果
        results = []
        is_single = len(symbols) == 1
        for sym in symbols:
            try:
                info = info_map.get(sym)
                if not info:
                    continue
                # 提取该股票的 close 序列
                if is_single:
                    close = all_hist["Close"] if "Close" in all_hist.columns else None
                else:
                    close = all_hist[sym]["Close"] if sym in all_hist.columns.get_level_values(0) else None
                if close is None or close.dropna().empty or len(close.dropna()) < 20:
                    continue
                close = close.dropna()
                data = self._build_screen_data(sym, info, close)
                if data:
                    results.append(data)
            except Exception as e:
                logger.debug(f"[Screener] {sym} assemble failed: {e}")

        return results

    def _fetch_info(self, symbol: str) -> Optional[dict]:
        """拉取单只股票 info（北京时间 8:00 失效）"""
        cached = _info_cache.get(symbol)
        if cached and not _cache_expired(cached["ts"]):
            return cached["info"]
        try:
            _rate_limit()
            session = _get_yf_session()
            info = _retry_with_backoff(lambda: yf.Ticker(symbol, session=session).info)
            _info_cache[symbol] = {"info": info, "ts": time.time()}
            return info
        except Exception:
            return None

    def _build_screen_data(self, symbol: str, info: dict, close: pd.Series) -> Optional[Dict[str, Any]]:
        """从 info + close 序列构建筛选数据"""
        price = info.get("currentPrice") or info.get("regularMarketPrice", 0)
        if not price:
            return None

        current = float(close.iloc[-1])
        sma_20 = float(close.rolling(20).mean().iloc[-1])
        sma_50 = float(close.rolling(50).mean().iloc[-1]) if len(close) >= 50 else sma_20

        # RSI
        delta = close.diff()
        gain = delta.where(delta > 0, 0).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rs = gain.iloc[-1] / loss.iloc[-1] if loss.iloc[-1] != 0 else 100
        rsi = 100 - (100 / (1 + rs))

        # 动量
        change_1m = 0
        if len(close) > 21:
            prev = float(close.iloc[-22])
            if prev > 0:
                change_1m = round(((current - prev) / prev) * 100, 2)

        # 趋势
        if current > sma_50 and sma_20 > sma_50:
            trend = "up"
        elif current < sma_50 and sma_20 < sma_50:
            trend = "down"
        else:
            trend = "sideways"

        return {
            "symbol": symbol,
            "price": round(price, 2),
            "market_cap": info.get("marketCap", 0),
            "pe_ratio": info.get("trailingPE"),
            "forward_pe": info.get("forwardPE"),
            "peg_ratio": info.get("pegRatio"),
            "eps_growth": info.get("earningsGrowth"),
            "revenue_growth": info.get("revenueGrowth"),
            "net_margin": info.get("profitMargins"),
            "analyst_consensus": self._get_consensus(info),
            "volume": info.get("volume", 0),
            "rsi": round(rsi, 1),
            "trend": trend,
            "above_sma50": current > sma_50,
            "change_1m": change_1m,
            "sector": info.get("sector", ""),
        }

    def _get_consensus(self, info: dict) -> str:
        """从 yfinance info 推断分析师共识"""
        rec = info.get("recommendationKey", "")
        if rec in ("strong_buy", "buy"):
            return "buy"
        elif rec in ("sell", "strong_sell"):
            return "sell"
        return "hold"

    def _compute_score(self, data: dict) -> float:
        """多维度综合评分 (0-10)"""
        score = 0.0

        # 技术面 (0-3)
        rsi = data.get("rsi", 50)
        if 30 < rsi < 70:
            score += 0.5
        if rsi < 30:
            score += 1.0  # 超卖反弹机会
        if data.get("trend") == "up":
            score += 1.0
        if data.get("above_sma50"):
            score += 0.5

        # 基本面 (0-3)
        pe = data.get("pe_ratio")
        peg = data.get("peg_ratio")
        if pe is not None and 5 < pe < 25:
            score += 1.0
        if peg is not None and 0 < peg < 1.5:
            score += 1.0
        eg = data.get("eps_growth")
        if eg is not None and eg > 0.10:
            score += 1.0

        # 动量 (0-2)
        change = data.get("change_1m", 0)
        if 3 < change < 20:
            score += 1.0
        elif 0 < change <= 3:
            score += 0.5

        # 分析师 (0-2)
        consensus = data.get("analyst_consensus", "hold")
        if consensus == "buy":
            score += 1.5
        elif consensus == "hold":
            score += 0.5

        return round(score, 1)
