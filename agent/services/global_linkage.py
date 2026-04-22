import yfinance as yf
import pandas as pd
import time
import random
import os
from datetime import datetime
from curl_cffi import requests as curl_requests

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

# 1. 行业映射字典
SECTOR_LEADERS = {
    "AI_Compute": {
        "symbol": "NVDA",
        "hk_etf": "3033.HK",
        "cn_etf": "512480.SH",
        "name": "AI算力",
    },
    "Smart_Auto": {
        "symbol": "TSLA",
        "hk_etf": "1211.HK",
        "cn_etf": "515030.SH",
        "name": "智驾机器人",
    },
    "Global_Consumer": {
        "symbol": "AAPL",
        "hk_etf": "285.HK",
        "cn_etf": "159732.SZ",
        "name": "果链消费",
    },
    "China_Tech": {
        "symbol": "KWEB",
        "hk_etf": "3032.HK",
        "cn_etf": "513180.SH",
        "name": "中概互联",
    },
    "Battery_Tech": {
        "symbol": "LIT",
        "hk_etf": "2845.HK",
        "cn_etf": "511400.SH",
        "name": "新能源电池",
    },
}

# 2. 情绪指标映射
SENTIMENT_INDICATORS = {
    "TLT": "利率水位",
    "ARKK": "高风险成长偏好",
    "XLV": "避险/医疗",
    "YINN": "对华情绪",
    "GLD": "黄金",
    "USO": "原油",
    "XLE": "能源",
}

# 3. 跨市场联动因果图谱 (猎手核心逻辑库)
CAUSAL_LINKAGE_MAP = {
    "USO": {  # 原油
        "impact": "能源价格上涨",
        "positive": ["512220.SH", "515220.SH"], # 煤炭 (替代能源)
        "negative": ["515030.SH", "2845.HK"], # 新能源/整车 (成本压力)
        "logic": "能源替代效应：油价上涨推动煤炭需求及化工成本上行"
    },
    "DX-Y.NYB": { # 美元指数
        "impact": "美元走强/流动性收紧",
        "positive": ["518880.SH"], # 黄金 (若伴随避险)
        "negative": ["3033.HK", "159915.SZ", "2800.HK"], # 港股/创业板 (外资流出)
        "logic": "流动性虹吸：强美元压制新兴市场估值，港股首当其冲"
    },
    "^TNX": { # 美债10Y
        "impact": "无风险利率上行",
        "positive": ["510880.SH"], # 红利/价值 (相对抗跌)
        "negative": ["512480.SH", "3115.HK", "588000.SH"], # 半导体/科创/成长 (估值杀跌)
        "logic": "估值锚定：利率上行直接杀高估值成长股定价"
    },
    "GLD": { # 黄金
        "impact": "避险情绪波动",
        "positive": ["518880.SH", "3010.HK"],
        "logic": "避险映射：全球避险溢价传导"
    }
}

def get_market_drivers():
    """
    全维度数据获取 (优化版：批量下载 + 自动补全)
    """
    macro_symbols = {
        "SPY": "标普500",
        "QQQ": "纳指100",
        "^TNX": "10Y美债收益率",
        "CNH=X": "离岸人民币",
        "DX-Y.NYB": "美元指数",
        "^VIX": "恐慌指数",
        "^VIX3M": "3个月VIX",
        "JPY=X": "日元汇率",
        "EURUSD=X": "欧元美元",
    }

    # 补充 screener 使用的所有 symbol
    screener_symbols = [
        "VWO", "VTV", "VUG", "IJH", "DIA", "SMH",
        "XLP", "VYM", "PICK", "XLY", "KWEB", "GLD", "USO", "XLV",
        # 量化信号层
        "HYG", "IEF", "RSP", "SHY", "TLT",
    ]

    all_symbols = list(set(
        list(macro_symbols.keys())
        + [v["symbol"] for v in SECTOR_LEADERS.values()]
        + list(SENTIMENT_INDICATORS.keys())
        + screener_symbols
    ))

    print(f"📡 正在批量扫描 {len(all_symbols)} 个全球核心风向标...")

    results = {}
    failed_symbols = []

    def _parse_hist(hist):
        """从 yfinance history DataFrame 提取 price/change/trend，失败返回 None。"""
        try:
            hist = hist.dropna()
            if hist.empty:
                return None
            closes = hist["Close"].dropna().tail(5).tolist()
            if not closes:
                return None
            last = closes[-1]
            if len(closes) < 2:
                # 外汇等稀疏市场只有1个点：只返回价格，change=0
                return {
                    "price": round(float(last), 2),
                    "change": 0.0,
                    "trend": [round(float(x), 4) for x in closes],
                }
            prev = closes[-2]
            return {
                "price": round(float(last), 2),
                "change": round(float((last / prev - 1) * 100), 2),
                "trend": [round(float(x), 4) for x in closes],
            }
        except Exception:
            return None

    def _chunked_download(symbols: list, chunk_size=15, max_retries=2):
        """分块批量下载，每块带重试"""
        all_data = []
        for i in range(0, len(symbols), chunk_size):
            chunk = symbols[i:i + chunk_size]
            for attempt in range(max_retries):
                try:
                    session = _get_yf_session()
                    _rate_limit()
                    data = yf.download(chunk, period="7d", interval="1d", group_by='ticker', progress=False, auto_adjust=False, session=session)
                    all_data.append(data)
                    break
                except Exception as e:
                    if attempt == max_retries - 1:
                        logger.warning(f"Chunk {i//chunk_size} failed after {max_retries} attempts: {e}")
                        all_data.append(None)
                    else:
                        wait = (2 ** attempt) + random.uniform(0, 1)
                        time.sleep(wait)
        return all_data

    def _merge_chunks(chunks):
        """将多个 DataFrame 合并为一个"""
        import pandas as pd
        if not chunks:
            return pd.DataFrame()
        result = chunks[0]
        for df in chunks[1:]:
            if df is not None and not df.empty:
                result = pd.concat([result, df], axis=1)
        return result

    # 第一轮：分块批量下载（每批15个symbol，防Yahoo拒绝）
    try:
        chunks = _chunked_download(all_symbols, chunk_size=15)
        data = _merge_chunks(chunks)
        for sym in all_symbols:
            try:
                hist = data[sym] if len(all_symbols) > 1 else data
                parsed = _parse_hist(hist)
                if parsed:
                    results[sym] = parsed
                else:
                    failed_symbols.append(sym)
            except Exception:
                failed_symbols.append(sym)
    except Exception as e:
        print(f"  ✗ 批量下载失败: ({str(e)[:80]}...)")
        failed_symbols = list(all_symbols)

    # 第二轮：对失败的 symbol 单独重试（yf.Ticker 更稳定）
    # 外汇对稀疏数据用更长 period
    _FOREX_SHORT_PERIOD = {"CNH=X", "USDJPY=X", "EURUSD=X", "GBPUSD=X", "JPY=X"}
    if failed_symbols:
        print(f"  ⚡ 批量下载缺失 {len(failed_symbols)} 个 symbol，单独重试: {', '.join(failed_symbols[:10])}{'...' if len(failed_symbols) > 10 else ''}")
        session = _get_yf_session()
        for sym in failed_symbols:
            try:
                _rate_limit()
                period = "5d" if sym in _FOREX_SHORT_PERIOD else "7d"
                ticker = yf.Ticker(sym, session=session)
                hist = ticker.history(period=period, interval="1d", auto_adjust=False)
                parsed = _parse_hist(hist)
                if parsed:
                    results[sym] = parsed
                    continue
            except Exception:
                pass
            # 重试也失败，置零
            results[sym] = {"price": 0, "change": 0, "trend": []}

    missing = [s for s, v in results.items() if v["price"] == 0]
    if missing:
        print(f"  ⚠️  仍无法获取: {', '.join(missing[:10])}{'...' if len(missing) > 10 else ''}")
    else:
        print(f"  ✓ 全部 {len(results)} 个 symbol 获取成功")

    return results


def analyze_linkage(drivers):
    macro_report = "【全景博弈扫描】\n"
    # ... 保持之前的分析逻辑 ...
    opps = []
    for k, v in SECTOR_LEADERS.items():
        change = drivers.get(v["symbol"], {}).get("change", 0)
        if abs(change) > 1.2:
            opps.append(
                {
                    "name": v["name"],
                    "trigger": v["symbol"],
                    "change": change,
                    "hk_etf": v["hk_etf"],
                }
            )
    return macro_report, opps


if __name__ == "__main__":
    drivers = get_market_drivers()
    print("\n✅ 扫描完成，共获取数据点:", len(drivers))
