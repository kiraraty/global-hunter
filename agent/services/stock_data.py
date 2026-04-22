"""Stock Data Service - yfinance 行情数据 + 技术分析

替代 code-m 的 CCXT/Binance market_data.py
"""
import logging
import time
import random
from curl_cffi import requests as curl_requests
import yfinance as yf
import pandas as pd
from typing import Dict, Any

logger = logging.getLogger(__name__)

# --- 请求限流 ---
_last_request_time = 0
_MIN_REQUEST_INTERVAL = 1.2  # 每次请求间隔至少1.2秒（留余量）

# --- curl_cffi Session（impersonate chrome，防风控）---
_yf_session: curl_requests.Session | None = None


def _get_yf_session() -> curl_requests.Session:
    """返回复用的 curl_cffi session，impersonate 真实浏览器"""
    global _yf_session
    if _yf_session is None:
        _yf_session = curl_requests.Session(impersonate="chrome")
    return _yf_session


def _rate_limit():
    """限流：确保请求间隔至少1.2秒"""
    global _last_request_time
    now = time.time()
    elapsed = now - _last_request_time
    if elapsed < _MIN_REQUEST_INTERVAL:
        time.sleep(_MIN_REQUEST_INTERVAL - elapsed + random.uniform(0, 0.3))
    _last_request_time = time.time()


def _retry_with_backoff(func, *args, max_retries=3, **kwargs):
    """带指数退避的重试包装"""
    for attempt in range(max_retries):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            if attempt == max_retries - 1:
                raise
            wait = (2 ** attempt) + random.uniform(0, 1)
            logger.warning(f"yfinance request failed (attempt {attempt+1}/{max_retries}), retrying in {wait:.1f}s: {e}")
            time.sleep(wait)

# --- yfinance 缓存层 ---
_cache: Dict[str, Any] = {}  # key -> (timestamp, data)
_CACHE_TTL = 300  # 5 分钟


def _cache_get(key: str):
    """从缓存获取，过期返回 None"""
    entry = _cache.get(key)
    if entry and (time.time() - entry[0]) < _CACHE_TTL:
        return entry[1]
    return None


def _cache_set(key: str, data):
    """写入缓存"""
    _cache[key] = (time.time(), data)

_TF_MAP = {
    "1d": {"period": "1y", "interval": "1d"},
    "1w": {"period": "2y", "interval": "1wk"},
    "1h": {"period": "1mo", "interval": "1h"},
}


def fetch_ohlcv(symbol: str, period: str = "3mo", interval: str = "1d") -> pd.DataFrame:
    cache_key = f"ohlcv:{symbol}:{period}:{interval}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    _rate_limit()  # 限流
    session = _get_yf_session()  # curl_cffi impersonate session

    def _do_fetch():
        ticker = yf.Ticker(symbol, session=session)
        return ticker.history(period=period, interval=interval)

    try:
        df = _retry_with_backoff(_do_fetch)
    except Exception:
        df = pd.DataFrame()

    # yfinance 对部分 ticker 在短 period 下返回空，用更长 period 兜底
    if df is None or df.empty:
        fallbacks = {"1d": "5d", "5d": "1mo", "1mo": "3mo"}
        fb = fallbacks.get(period)
        if fb:
            try:
                df = _retry_with_backoff(lambda: yf.Ticker(symbol, session=session).history(period=fb, interval=interval))
            except Exception:
                df = pd.DataFrame()

    if df is None or df.empty:
        raise ValueError(f"无法获取 {symbol} 的行情数据，请检查股票代码是否正确")
    df.columns = [c.lower() for c in df.columns]
    df = df[["open", "high", "low", "close", "volume"]].copy()
    _cache_set(cache_key, df)
    return df


def fetch_quote(symbol: str) -> Dict[str, Any]:
    cache_key = f"quote:{symbol}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    _rate_limit()  # 限流
    session = _get_yf_session()  # curl_cffi impersonate session

    try:
        ticker = yf.Ticker(symbol, session=session)
        info = ticker.info or {}
        hist = _retry_with_backoff(lambda: ticker.history(period="2d", interval="1d"))

        price = info.get("currentPrice") or info.get("regularMarketPrice", 0)
        prev_close = info.get("previousClose") or info.get("regularMarketPreviousClose", 0)

        if not price and not hist.empty:
            close_col = "Close" if "Close" in hist.columns else "close"
            price = float(hist[close_col].iloc[-1])
            if len(hist) >= 2:
                prev_close = float(hist[close_col].iloc[-2])

        change_1d = 0.0
        if prev_close and prev_close > 0:
            change_1d = round(((price - prev_close) / prev_close) * 100, 2)

        volume = info.get("volume") or info.get("regularMarketVolume", 0)

        result = {
            "price": round(price, 2) if price else 0,
            "change_1d": change_1d,
            "volume": volume,
            "prev_close": round(prev_close, 2) if prev_close else 0,
        }
        _cache_set(cache_key, result)
        return result
    except Exception as e:
        logger.warning(f"fetch_quote failed for {symbol}: {e}")
        return {"price": 0, "change_1d": 0, "volume": 0, "prev_close": 0}


def run_stock_analysis(symbol: str, timeframe: str = "1d") -> Dict[str, Any]:
    try:
        from agent.services.indicators import (
            compute_indicators,
            detect_ma_crossover,
            detect_obv_divergence,
            calc_support_resistance,
            calc_stochastic_signal,
            detect_rsi_divergence,
            detect_macd_histogram_trend,
            detect_volume_anomaly,
            detect_consecutive_days,
        )

        tf_params = _TF_MAP.get(timeframe, _TF_MAP["1d"])
        df = fetch_ohlcv(symbol, **tf_params)

        if len(df) < 20:
            return {"error": f"Insufficient data for {symbol}: {len(df)} bars"}

        df = compute_indicators(df)
        quote = fetch_quote(symbol)

        # 提取最后一行指标为 dict
        last = df.iloc[-1]
        ind = {
            "rsi": _safe_float(last, "RSI_14"),
            "sma_7": _safe_float(last, "SMA_7"),
            "sma_20": _safe_float(last, "SMA_20"),
            "sma_50": _safe_float(last, "SMA_50"),
            "sma_200": _safe_float(last, "SMA_200"),
            "ema_9": _safe_float(last, "EMA_9"),
            "ema_12": _safe_float(last, "EMA_12"),
            "ema_26": _safe_float(last, "EMA_26"),
            "macd": _safe_float(last, "MACD_12_26_9"),
            "macd_signal": _safe_float(last, "MACDs_12_26_9"),
            "macd_hist": _safe_float(last, "MACDh_12_26_9"),
            "bb_upper": _safe_float(last, "BBU_20_2.0") or _safe_float(last, "BBU_20_2.0_2.0"),
            "bb_mid": _safe_float(last, "BBM_20_2.0") or _safe_float(last, "BBM_20_2.0_2.0"),
            "bb_lower": _safe_float(last, "BBL_20_2.0") or _safe_float(last, "BBL_20_2.0_2.0"),
            "atr": _safe_float(last, "ATRr_14"),
            "adx": _safe_float(last, "ADX_14"),
            "cci": _safe_float(last, "CCI_20"),
            "willr": _safe_float(last, "WILLR_14"),
            "obv": _safe_float(last, "OBV"),
        }

        # 高级信号检测
        ma_cross = detect_ma_crossover(df)
        obv_div = detect_obv_divergence(df)
        support_resistance = calc_support_resistance(df)
        stoch_signal = calc_stochastic_signal(df)
        rsi_div = detect_rsi_divergence(df)
        macd_hist_trend = detect_macd_histogram_trend(df)
        vol_anomaly = detect_volume_anomaly(df)
        consec_days = detect_consecutive_days(df)

        tech_summary = _analyze_signals(
            symbol, timeframe, df, ind,
            ma_cross=ma_cross,
            obv_div=obv_div,
            support_resistance=support_resistance,
            stoch_signal=stoch_signal,
            rsi_div=rsi_div,
            macd_hist_trend=macd_hist_trend,
            vol_anomaly=vol_anomaly,
            consec_days=consec_days,
        )
        market_summary = {
            "price": quote["price"],
            "change_1d": quote["change_1d"],
            "volume": quote["volume"],
        }

        return {"tech_summary": tech_summary, "market_summary": market_summary}

    except Exception as e:
        import traceback
        logger.error(f"Stock analysis failed for {symbol}: {e}\n{traceback.format_exc()}")
        return {"error": str(e)}


def _safe_float(row, col, default=None):
    """从 DataFrame 行中安全提取 float 值"""
    import math
    try:
        val = row.get(col)
        if val is None or (isinstance(val, float) and math.isnan(val)):
            return default
        return float(val)
    except (TypeError, ValueError, KeyError):
        return default


def _analyze_signals(
    symbol: str, timeframe: str, df: pd.DataFrame, ind: Dict[str, Any],
    ma_cross: Dict[str, Any] | None = None,
    obv_div: Dict[str, Any] | None = None,
    support_resistance: Dict[str, Any] | None = None,
    stoch_signal: Dict[str, Any] | None = None,
    rsi_div: Dict[str, Any] | None = None,
    macd_hist_trend: Dict[str, Any] | None = None,
    vol_anomaly: Dict[str, Any] | None = None,
    consec_days: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    close = df["close"].iloc[-1]
    _g = lambda k, d: ind[k] if ind.get(k) is not None else d
    rsi = _g("rsi", 50)
    sma_20 = _g("sma_20", close)
    sma_50 = _g("sma_50", close)
    sma_200 = _g("sma_200", close)
    macd = _g("macd", 0)
    macd_signal = _g("macd_signal", 0)
    bb_upper = _g("bb_upper", close)
    bb_lower = _g("bb_lower", close)
    bb_mid = _g("bb_mid", close)
    atr = _g("atr", 0)
    adx = _g("adx", 25)
    cci = _g("cci", 0)
    willr = _g("willr", -50)

    if close > sma_50 and sma_20 > sma_50:
        trend = "uptrend"
    elif close < sma_50 and sma_20 < sma_50:
        trend = "downtrend"
    else:
        trend = "sideways"

    # 长期趋势 (SMA200)
    if close > sma_200:
        long_trend = "above_200"
    else:
        long_trend = "below_200"

    # ADX 趋势强度
    if adx > 40:
        trend_strength = "strong"
    elif adx > 25:
        trend_strength = "moderate"
    else:
        trend_strength = "weak"

    volatility_pct = (atr / close * 100) if close > 0 else 0
    if volatility_pct > 3:
        volatility = "high"
    elif volatility_pct > 1.5:
        volatility = "medium"
    else:
        volatility = "low"

    vol = df["volume"]
    vol_ma = vol.rolling(20).mean()
    vol_ratio = 1.0
    if not vol_ma.empty and vol_ma.iloc[-1] > 0:
        vol_ratio = vol.iloc[-1] / vol_ma.iloc[-1]
        volume_trend = "increasing" if vol_ratio > 1.3 else "decreasing" if vol_ratio < 0.7 else "normal"
    else:
        volume_trend = "normal"

    breakout = close > bb_upper or close < bb_lower

    # --- 评分 ---
    score = 0.0
    # 趋势
    if trend == "uptrend":
        score += 0.2
    elif trend == "downtrend":
        score -= 0.2
    # MACD
    if macd > macd_signal:
        score += 0.15
    else:
        score -= 0.15
    # RSI
    if rsi < 30:
        score += 0.1
    elif rsi > 70:
        score -= 0.1
    # 价格 vs SMA20
    if close > sma_20:
        score += 0.1
    else:
        score -= 0.1
    # 量价配合
    if volume_trend == "increasing" and trend == "uptrend":
        score += 0.1
    elif volume_trend == "increasing" and trend == "downtrend":
        score -= 0.1

    # MA 交叉信号
    if ma_cross:
        if ma_cross.get("golden_cross") and (ma_cross.get("cross_days_ago") or 0) <= 5:
            score += 0.15
        elif ma_cross.get("death_cross") and (ma_cross.get("cross_days_ago") or 0) <= 5:
            score -= 0.15

    # OBV 量价背离
    if obv_div:
        if obv_div.get("divergence") == "bearish":
            score -= 0.1
        elif obv_div.get("divergence") == "bullish":
            score += 0.1

    # KDJ/Stochastic
    if stoch_signal:
        sig = stoch_signal.get("signal", "neutral")
        if sig == "oversold":
            score += 0.1
        elif sig == "overbought":
            score -= 0.1
        elif sig == "golden_cross":
            score += 0.05
        elif sig == "death_cross":
            score -= 0.05

    # RSI 背离
    if rsi_div and rsi_div.get("divergence") == "bearish":
        score -= 0.1
    elif rsi_div and rsi_div.get("divergence") == "bullish":
        score += 0.1

    # MACD 柱状图趋势
    if macd_hist_trend:
        mht = macd_hist_trend.get("trend", "")
        if mht == "bullish_expanding":
            score += 0.1
        elif mht == "bearish_expanding":
            score -= 0.1

    # ADX 趋势强度加权
    if adx > 25:
        if trend == "uptrend":
            score += 0.05
        elif trend == "downtrend":
            score -= 0.05

    # SMA200 长期趋势
    if close > sma_200:
        score += 0.05
    else:
        score -= 0.05

    strength_score = round(max(0, min(1, 0.5 + score)), 2)

    if strength_score >= 0.65:
        signal = "buy"
    elif strength_score <= 0.35:
        signal = "sell"
    else:
        signal = "hold"

    result = {
        "symbol": symbol,
        "timeframe": timeframe,
        "signal": signal,
        "trend": trend,
        "long_trend": long_trend,
        "trend_strength": trend_strength,
        "rsi": float(round(rsi, 1)),
        "adx": float(round(adx, 1)),
        "cci": float(round(cci, 1)),
        "willr": float(round(willr, 1)),
        "volatility": volatility,
        "volatility_pct": round(volatility_pct, 2),
        "volume_trend": volume_trend,
        "breakout": bool(breakout),
        "strength_score": float(strength_score),
        # 原始均线数据供 LLM 分析
        "indicators": {
            "sma_7": round(ind.get("sma_7") or 0, 2),
            "sma_20": round(sma_20, 2),
            "sma_50": round(sma_50, 2),
            "sma_200": round(sma_200, 2),
            "ema_9": round(ind.get("ema_9") or 0, 2),
            "macd": round(macd, 4),
            "macd_signal": round(macd_signal, 4),
            "macd_hist": round(ind.get("macd_hist") or 0, 4),
            "bb_upper": round(bb_upper, 2),
            "bb_mid": round(bb_mid, 2),
            "bb_lower": round(bb_lower, 2),
            "atr": round(atr, 2),
            "vol_ratio": round(vol_ratio, 3),
        },
    }

    # 附加高级信号
    if ma_cross:
        result["ma_crossover"] = ma_cross
    if obv_div and obv_div.get("divergence"):
        result["obv_divergence"] = obv_div
    if support_resistance:
        result["support_resistance"] = support_resistance
    if stoch_signal and stoch_signal.get("signal") != "neutral":
        result["stochastic"] = stoch_signal
    if rsi_div and rsi_div.get("divergence"):
        result["rsi_divergence"] = rsi_div
    if macd_hist_trend and macd_hist_trend.get("trend") != "flat":
        result["macd_histogram"] = macd_hist_trend
    if vol_anomaly and vol_anomaly.get("anomaly"):
        result["volume_anomaly"] = vol_anomaly
    if consec_days and (consec_days.get("consecutive_up", 0) >= 3 or consec_days.get("consecutive_down", 0) >= 3):
        result["consecutive_days"] = consec_days

    return result
