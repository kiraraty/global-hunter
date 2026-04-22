"""Sector Service - 板块/行业数据（yfinance）

数据源:
- yfinance: 板块 ETF 表现 (XLK/XLF/XLE/XLV/XLI/XLP/XLU/XLY/XLC/XLRE/XLB)
- yfinance: ticker.info 行业分类
- yfinance: 同行对比
"""
import logging
import time
import random
from curl_cffi import requests as curl_requests
import yfinance as yf
from typing import Dict, Any, List, Optional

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


# --- 缓存 ---
_cache: Dict[str, Any] = {}
_CACHE_TTL = 600  # 10 分钟（板块数据变化慢）


def _cache_get(key: str):
    entry = _cache.get(key)
    if entry and (time.time() - entry[0]) < _CACHE_TTL:
        return entry[1]
    return None


def _cache_set(key: str, data):
    _cache[key] = (time.time(), data)

# 11 大 GICS 板块 ETF
_SECTOR_ETFS = {
    "XLK": "Technology",
    "XLF": "Financial Services",
    "XLV": "Healthcare",
    "XLE": "Energy",
    "XLI": "Industrials",
    "XLP": "Consumer Staples",
    "XLY": "Consumer Cyclical",
    "XLC": "Communication Services",
    "XLRE": "Real Estate",
    "XLU": "Utilities",
    "XLB": "Basic Materials",
}

# yfinance sector 名称 → ETF 映射
_SECTOR_TO_ETF = {
    "Technology": "XLK",
    "Financial Services": "XLF",
    "Healthcare": "XLV",
    "Energy": "XLE",
    "Industrials": "XLI",
    "Consumer Defensive": "XLP",
    "Consumer Staples": "XLP",
    "Consumer Cyclical": "XLY",
    "Consumer Discretionary": "XLY",
    "Communication Services": "XLC",
    "Real Estate": "XLRE",
    "Utilities": "XLU",
    "Basic Materials": "XLB",
}


class SectorService:
    """板块/行业数据服务"""

    def get_sector_data(self, symbol: str) -> Dict[str, Any]:
        """获取个股所属板块数据 + 同行对比 + 相对强度"""
        stock_info = self._get_stock_info(symbol)
        sector = stock_info.get("sector", "")
        industry = stock_info.get("industry", "")
        sector_etf = _SECTOR_TO_ETF.get(sector, "")

        sector_perf = self._get_sector_performance(sector_etf) if sector_etf else {}
        spy_perf = self._get_etf_performance("SPY")
        sector_vs_spy = round(
            sector_perf.get("change_1m", 0) - spy_perf.get("change_1m", 0), 2
        ) if sector_perf and spy_perf else 0

        all_sector_perfs = self._get_all_sector_rankings()
        sector_rank = self._calc_sector_rank(sector_etf, all_sector_perfs)

        # 个股 vs 板块 ETF 相对强度
        stock_vs_sector = self._calc_stock_vs_sector(symbol, sector_etf)

        # 板块轮动信号
        rotation = self._detect_sector_rotation(all_sector_perfs)

        peers = self._get_peers(symbol, sector, industry)

        signal, summary = self._analyze_sector(
            sector, sector_perf, sector_vs_spy, sector_rank,
            stock_vs_sector=stock_vs_sector, rotation=rotation,
        )

        return {
            "sector": sector,
            "industry": industry,
            "sector_etf": sector_etf,
            "sector_performance": sector_perf,
            "sector_vs_spy": sector_vs_spy,
            "sector_rank": sector_rank,
            "total_sectors": len(_SECTOR_ETFS),
            "stock_vs_sector": stock_vs_sector,
            "rotation": rotation,
            "industry_peers": peers,
            "sector_signal": signal,
            "sector_summary": summary,
        }

    def _get_stock_info(self, symbol: str) -> Dict[str, Any]:
        cache_key = f"stock_info:{symbol}"
        cached = _cache_get(cache_key)
        if cached is not None:
            return cached
        _rate_limit()
        session = _get_yf_session()
        try:
            info = _retry_with_backoff(lambda: yf.Ticker(symbol, session=session).info)
            result = {
                "sector": info.get("sector", ""),
                "industry": info.get("industry", ""),
            }
            _cache_set(cache_key, result)
            return result
        except Exception as e:
            logger.error(f"Stock info failed for {symbol}: {e}")
            return {}

    def _get_etf_performance(self, etf: str) -> Dict[str, float]:
        """获取 ETF 多周期涨跌幅"""
        cache_key = f"etf_perf:{etf}"
        cached = _cache_get(cache_key)
        if cached is not None:
            return cached
        _rate_limit()
        session = _get_yf_session()
        try:
            ticker = yf.Ticker(etf, session=session)
            hist = _retry_with_backoff(lambda: ticker.history(period="3mo", interval="1d"))
            if hist.empty or len(hist) < 5:
                return {}
            close_col = "Close" if "Close" in hist.columns else "close"
            close = hist[close_col]
            current = float(close.iloc[-1])
            result = {}
            for label, days in [("1d", 1), ("1w", 5), ("1m", 21), ("3m", len(close) - 1)]:
                if len(close) > days:
                    prev = float(close.iloc[-(days + 1)])
                    if prev > 0:
                        result[f"change_{label}"] = round(
                            ((current - prev) / prev) * 100, 2
                        )
            result["price"] = round(current, 2)
            _cache_set(cache_key, result)
            return result
        except Exception as e:
            logger.warning(f"ETF performance failed for {etf}: {e}")
            return {}

    def _get_sector_performance(self, sector_etf: str) -> Dict[str, float]:
        return self._get_etf_performance(sector_etf)

    def get_all_sector_rankings(self) -> List[Dict[str, Any]]:
        """公共接口：获取所有板块 ETF 排名"""
        return self._get_all_sector_rankings()

    def get_sector_overview(self) -> List[Dict[str, Any]]:
        """板块总览：ETF 涨跌 + Finnhub 成分股数量"""
        # 补充成分股数量
        try:
            from agent.services.stock_universe import StockUniverseService
            universe = StockUniverseService()
            sectors_info = {s["sector"]: s["count"] for s in universe.get_all_sectors()}
        except Exception as e:
            logger.warning(f"[SectorService] Universe data unavailable: {e}")
            sectors_info = {}

        # 始终返回 11 个板块，即使 ETF 数据拉不到
        result = []
        for etf, sector_name in _SECTOR_ETFS.items():
            perf = self._get_etf_performance(etf)
            result.append({
                "sector": sector_name,
                "etf": etf,
                "change_1d": perf.get("change_1d", 0),
                "change_1w": perf.get("change_1w", 0),
                "change_1m": perf.get("change_1m", 0),
                "change_3m": perf.get("change_3m", 0),
                "price": perf.get("price", 0),
                "stock_count": sectors_info.get(sector_name, 0),
            })
        result.sort(key=lambda x: x["change_1m"], reverse=True)
        return result

    def _get_all_sector_rankings(self) -> List[Dict[str, Any]]:
        """获取所有板块 1 月涨跌幅用于排名"""
        rankings = []
        for etf, name in _SECTOR_ETFS.items():
            perf = self._get_etf_performance(etf)
            if perf:
                rankings.append({
                    "etf": etf,
                    "sector": name,
                    "change_1m": perf.get("change_1m", 0),
                })
        rankings.sort(key=lambda x: x["change_1m"], reverse=True)
        return rankings

    def _calc_sector_rank(
        self, sector_etf: str, rankings: List[Dict]
    ) -> Optional[int]:
        for i, r in enumerate(rankings, 1):
            if r["etf"] == sector_etf:
                return i
        return None

    def _get_peers(
        self, symbol: str, sector: str, industry: str
    ) -> List[Dict[str, Any]]:
        """获取同行业 peer 对比（最多 5 个）"""
        # 常见行业 peer 映射（覆盖主流股票）
        _INDUSTRY_PEERS = {
            "Consumer Electronics": ["AAPL", "SONY", "SAMSUNG"],
            "Semiconductors": ["NVDA", "AMD", "INTC", "AVGO", "QCOM", "TSM"],
            "Software—Infrastructure": ["MSFT", "ORCL", "CRM", "NOW", "ADBE"],
            "Internet Content & Information": ["GOOGL", "META", "SNAP", "PINS"],
            "Internet Retail": ["AMZN", "BABA", "JD", "PDD", "MELI"],
            "Auto Manufacturers": ["TSLA", "TM", "F", "GM", "RIVN"],
            "Drug Manufacturers—General": ["JNJ", "PFE", "MRK", "LLY", "ABBV"],
            "Banks—Diversified": ["JPM", "BAC", "WFC", "C", "GS"],
        }

        peer_symbols = _INDUSTRY_PEERS.get(industry, [])
        # 如果没有预定义 peer，尝试从 yfinance 获取
        if not peer_symbols:
            try:
                ticker = yf.Ticker(symbol)
                # yfinance 没有直接的 peer API，用行业内知名股票
                peer_symbols = []
            except Exception:
                peer_symbols = []

        peers = []
        session = _get_yf_session()
        for ps in peer_symbols:
            if ps.upper() == symbol.upper():
                continue
            try:
                _rate_limit()
                info = _retry_with_backoff(lambda: yf.Ticker(ps, session=session).info)
                pe = info.get("trailingPE")
                mc = info.get("marketCap", 0)
                hist = _retry_with_backoff(lambda: yf.Ticker(ps, session=session).history(period="1mo", interval="1d"))
                change_1m = 0
                if not hist.empty and len(hist) > 1:
                    change_1m = round(
                        ((float(hist["Close"].iloc[-1]) - float(hist["Close"].iloc[0]))
                         / float(hist["Close"].iloc[0])) * 100, 2
                    )
                peers.append({
                    "symbol": ps,
                    "pe": round(pe, 1) if pe else None,
                    "market_cap": mc,
                    "change_1m": change_1m,
                })
            except Exception as e:
                logger.warning(f"Peer data failed for {ps}: {e}")
            if len(peers) >= 5:
                break

        return peers

    def _calc_stock_vs_sector(self, symbol: str, sector_etf: str) -> Optional[float]:
        """计算个股 vs 板块 ETF 的 1 月相对强度"""
        if not sector_etf:
            return None
        try:
            session = _get_yf_session()
            _rate_limit()
            stock_hist = yf.Ticker(symbol, session=session).history(period="1mo", interval="1d")
            _rate_limit()
            etf_hist = yf.Ticker(sector_etf, session=session).history(period="1mo", interval="1d")
            if stock_hist.empty or etf_hist.empty or len(stock_hist) < 5 or len(etf_hist) < 5:
                return None
            stock_ret = (float(stock_hist["Close"].iloc[-1]) / float(stock_hist["Close"].iloc[0]) - 1) * 100
            etf_ret = (float(etf_hist["Close"].iloc[-1]) / float(etf_hist["Close"].iloc[0]) - 1) * 100
            return round(stock_ret - etf_ret, 2)
        except Exception as e:
            logger.warning(f"Stock vs sector calc failed for {symbol}: {e}")
            return None

    def _detect_sector_rotation(self, rankings: List[Dict[str, Any]]) -> Dict[str, Any]:
        """检测板块轮动信号：防御型 vs 进攻型板块"""
        if not rankings:
            return {}
        defensive = {"XLP", "XLU", "XLV"}  # Consumer Staples, Utilities, Healthcare
        cyclical = {"XLY", "XLK", "XLF", "XLI"}  # Consumer Disc, Tech, Financials, Industrials

        top3 = {r["etf"] for r in rankings[:3]}
        bottom3 = {r["etf"] for r in rankings[-3:]}

        defensive_leading = len(top3 & defensive) >= 2
        cyclical_leading = len(top3 & cyclical) >= 2
        defensive_lagging = len(bottom3 & defensive) >= 2

        if defensive_leading and not cyclical_leading:
            return {"signal": "risk_off", "description": "防御型板块领涨，市场偏避险"}
        elif cyclical_leading and defensive_lagging:
            return {"signal": "risk_on", "description": "周期型板块领涨，市场偏进攻"}
        return {"signal": "mixed", "description": "板块轮动无明显方向"}

    def _analyze_sector(
        self, sector: str, perf: dict, vs_spy: float, rank: Optional[int],
        stock_vs_sector: Optional[float] = None, rotation: Optional[dict] = None,
    ) -> tuple:
        """分析板块强弱，返回 (signal, summary)"""
        if not perf:
            return "neutral", "板块数据不足"

        bullish = 0
        bearish = 0
        points = []

        change_1m = perf.get("change_1m", 0)
        if change_1m > 5:
            bullish += 1
            points.append(f"{sector}板块近1月涨{change_1m:.1f}%")
        elif change_1m < -5:
            bearish += 1
            points.append(f"{sector}板块近1月跌{change_1m:.1f}%")

        if vs_spy > 2:
            bullish += 1
            points.append(f"跑赢大盘{vs_spy:.1f}%")
        elif vs_spy < -2:
            bearish += 1
            points.append(f"跑输大盘{abs(vs_spy):.1f}%")

        if rank is not None:
            if rank <= 3:
                bullish += 1
                points.append(f"板块排名第{rank}")
            elif rank >= 9:
                bearish += 1
                points.append(f"板块排名第{rank}")

        # 个股 vs 板块相对强度
        if stock_vs_sector is not None:
            if stock_vs_sector > 5:
                bullish += 1
                points.append(f"个股跑赢板块{stock_vs_sector:.1f}%")
            elif stock_vs_sector < -5:
                bearish += 1
                points.append(f"个股跑输板块{abs(stock_vs_sector):.1f}%")

        # 板块轮动
        if rotation and rotation.get("signal") == "risk_off":
            bearish += 1
            points.append(rotation["description"])
        elif rotation and rotation.get("signal") == "risk_on":
            bullish += 1
            points.append(rotation["description"])

        if bullish > bearish:
            signal = "bullish"
        elif bearish > bullish:
            signal = "bearish"
        else:
            signal = "neutral"

        summary = "，".join(points) if points else f"{sector}板块表现中性"
        return signal, summary
