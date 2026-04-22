"""Technical Indicators - 使用 pandas-ta 计算技术指标"""
import logging
import pandas as pd
import pandas_ta as ta
from typing import Dict, Any, List, Tuple

logger = logging.getLogger(__name__)


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """
    计算技术指标，追加到 DataFrame

    包含: MA, EMA, RSI, MACD, Bollinger Bands, ATR, ADX, CCI,
          Williams %R, KDJ/Stochastic, OBV, Volume SMA
    """
    # 均线
    df.ta.sma(length=7, append=True)
    df.ta.sma(length=20, append=True)
    df.ta.sma(length=50, append=True)
    df.ta.sma(length=200, append=True)
    df.ta.ema(length=9, append=True)
    df.ta.ema(length=12, append=True)
    df.ta.ema(length=26, append=True)

    # RSI
    df.ta.rsi(length=14, append=True)

    # MACD
    df.ta.macd(fast=12, slow=26, signal=9, append=True)

    # 布林带
    df.ta.bbands(length=20, std=2, append=True)

    # ATR (波动率)
    df.ta.atr(length=14, append=True)

    # ADX (趋势强度)
    df.ta.adx(length=14, append=True)

    # CCI (手动计算，pandas-ta 的 CCI 结果异常)
    tp = (df["high"] + df["low"] + df["close"]) / 3
    tp_sma = tp.rolling(20).mean()
    tp_md = tp.rolling(20).apply(lambda x: abs(x - x.mean()).mean(), raw=False)
    df["CCI_20"] = (tp - tp_sma) / (0.015 * tp_md)

    # Williams %R
    df.ta.willr(length=14, append=True)

    # 成交量均线（手动计算避免列名冲突）
    df["VOL_SMA_20"] = df["volume"].rolling(20).mean()

    # KDJ / Stochastic
    df.ta.stoch(k=14, d=3, smooth_k=3, append=True)

    # OBV (On-Balance Volume)
    df.ta.obv(append=True)

    return df


def detect_ma_crossover(df: pd.DataFrame) -> Dict[str, Any]:
    """检测均线交叉事件（金叉/死叉）"""
    result = {"golden_cross": False, "death_cross": False, "cross_days_ago": None, "cross_type": None}
    sma20 = df.get("SMA_20")
    sma50 = df.get("SMA_50")
    if sma20 is None or sma50 is None:
        return result

    diff = sma20 - sma50
    valid = diff.dropna()
    if len(valid) < 2:
        return result

    # 找最近一次交叉
    for i in range(len(valid) - 1, 0, -1):
        prev = valid.iloc[i - 1]
        curr = valid.iloc[i]
        if prev <= 0 < curr:
            result["golden_cross"] = True
            result["cross_type"] = "golden_cross"
            result["cross_days_ago"] = len(valid) - 1 - i
            break
        elif prev >= 0 > curr:
            result["death_cross"] = True
            result["cross_type"] = "death_cross"
            result["cross_days_ago"] = len(valid) - 1 - i
            break

    return result


def detect_obv_divergence(df: pd.DataFrame, lookback: int = 20) -> Dict[str, Any]:
    """检测 OBV 量价背离

    - 价格创新高但 OBV 未创新高 → bearish divergence
    - 价格创新低但 OBV 未创新低 → bullish divergence
    """
    result = {"divergence": None, "description": ""}
    if "OBV" not in df.columns or len(df) < lookback:
        return result

    recent = df.iloc[-lookback:]
    close = recent["close"]
    obv = recent["OBV"]

    price_high_idx = close.idxmax()
    price_low_idx = close.idxmin()
    obv_high_idx = obv.idxmax()
    obv_low_idx = obv.idxmin()

    # 价格在近期高点附近但 OBV 不在高点 → bearish
    if price_high_idx == close.index[-1] or (len(close) > 3 and close.iloc[-1] >= close.iloc[-4:].max() * 0.99):
        if obv.iloc[-1] < obv.max() * 0.95:
            result["divergence"] = "bearish"
            result["description"] = "价格处于近期高位但成交量能量(OBV)未同步创高，量价背离偏空"

    # 价格在近期低点附近但 OBV 不在低点 → bullish
    if price_low_idx == close.index[-1] or (len(close) > 3 and close.iloc[-1] <= close.iloc[-4:].min() * 1.01):
        if obv.iloc[-1] > obv.min() * 1.05:
            result["divergence"] = "bullish"
            result["description"] = "价格处于近期低位但成交量能量(OBV)未同步创低，量价背离偏多"

    return result


def calc_support_resistance(df: pd.DataFrame, lookback: int = 60) -> Dict[str, Any]:
    """计算关键支撑/阻力位

    方法: 近 N 根 K 线的局部高低点聚类
    """
    result = {"supports": [], "resistances": [], "nearest_support": None, "nearest_resistance": None}
    if len(df) < lookback:
        lookback = len(df)
    if lookback < 10:
        return result

    recent = df.iloc[-lookback:]
    close = float(recent["close"].iloc[-1])
    highs = recent["high"].values
    lows = recent["low"].values

    # 找局部极值点 (窗口=5)
    pivot_highs = []
    pivot_lows = []
    window = 5
    for i in range(window, len(highs) - window):
        if highs[i] == max(highs[i - window:i + window + 1]):
            pivot_highs.append(float(highs[i]))
        if lows[i] == min(lows[i - window:i + window + 1]):
            pivot_lows.append(float(lows[i]))

    # 聚类相近的价位 (误差 1.5%)
    supports = _cluster_levels(pivot_lows, threshold=0.015)
    resistances = _cluster_levels(pivot_highs, threshold=0.015)

    # 只保留当前价格附近的
    supports = sorted([s for s in supports if s < close * 0.995], reverse=True)[:3]
    resistances = sorted([r for r in resistances if r > close * 1.005])[:3]

    result["supports"] = [round(s, 2) for s in supports]
    result["resistances"] = [round(r, 2) for r in resistances]
    result["nearest_support"] = round(supports[0], 2) if supports else None
    result["nearest_resistance"] = round(resistances[0], 2) if resistances else None

    return result


def _cluster_levels(prices: List[float], threshold: float = 0.015) -> List[float]:
    """将相近价位聚类，返回聚类中心"""
    if not prices:
        return []
    prices = sorted(prices)
    clusters: List[List[float]] = [[prices[0]]]
    for p in prices[1:]:
        if abs(p - clusters[-1][-1]) / clusters[-1][-1] < threshold:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    # 返回每个聚类的均值，按出现次数排序（越多次触及越重要）
    result = [(sum(c) / len(c), len(c)) for c in clusters]
    result.sort(key=lambda x: x[1], reverse=True)
    return [r[0] for r in result]


def calc_stochastic_signal(df: pd.DataFrame) -> Dict[str, Any]:
    """从 KDJ/Stochastic 指标提取信号"""
    result = {"k": None, "d": None, "signal": "neutral", "description": ""}

    # pandas-ta stoch 输出列名: STOCHk_14_3_3, STOCHd_14_3_3
    k_col = [c for c in df.columns if c.startswith("STOCHk")]
    d_col = [c for c in df.columns if c.startswith("STOCHd")]
    if not k_col or not d_col:
        return result

    k_val = df[k_col[0]].iloc[-1]
    d_val = df[d_col[0]].iloc[-1]
    if pd.isna(k_val) or pd.isna(d_val):
        return result

    result["k"] = round(float(k_val), 1)
    result["d"] = round(float(d_val), 1)

    if k_val < 20 and d_val < 20:
        result["signal"] = "oversold"
        result["description"] = f"KDJ超卖区(K={result['k']},D={result['d']})"
    elif k_val > 80 and d_val > 80:
        result["signal"] = "overbought"
        result["description"] = f"KDJ超买区(K={result['k']},D={result['d']})"
    elif k_val > d_val and len(df) >= 2:
        prev_k = df[k_col[0]].iloc[-2]
        prev_d = df[d_col[0]].iloc[-2]
        if not pd.isna(prev_k) and not pd.isna(prev_d) and prev_k <= prev_d:
            result["signal"] = "golden_cross"
            result["description"] = f"KDJ金叉(K={result['k']}上穿D={result['d']})"
    elif k_val < d_val and len(df) >= 2:
        prev_k = df[k_col[0]].iloc[-2]
        prev_d = df[d_col[0]].iloc[-2]
        if not pd.isna(prev_k) and not pd.isna(prev_d) and prev_k >= prev_d:
            result["signal"] = "death_cross"
            result["description"] = f"KDJ死叉(K={result['k']}下穿D={result['d']})"

    return result


def detect_rsi_divergence(df: pd.DataFrame, lookback: int = 20) -> Dict[str, Any]:
    """检测 RSI 背离"""
    result = {"divergence": None, "description": ""}
    rsi_col = "RSI_14"
    if rsi_col not in df.columns or len(df) < lookback:
        return result
    recent = df.iloc[-lookback:]
    close, rsi = recent["close"], recent[rsi_col]
    if close.iloc[-1] >= close.iloc[-5:].max() * 0.99:
        if rsi.iloc[-1] < rsi.max() * 0.95:
            result["divergence"] = "bearish"
            result["description"] = f"价格近期高位但RSI({rsi.iloc[-1]:.1f})未同步创高，RSI顶背离"
    if close.iloc[-1] <= close.iloc[-5:].min() * 1.01:
        if rsi.iloc[-1] > rsi.min() * 1.05:
            result["divergence"] = "bullish"
            result["description"] = f"价格近期低位但RSI({rsi.iloc[-1]:.1f})未同步创低，RSI底背离"
    return result


def detect_macd_histogram_trend(df: pd.DataFrame) -> Dict[str, Any]:
    """检测 MACD 柱状图趋势"""
    result = {"trend": "flat", "description": ""}
    hist_col = "MACDh_12_26_9"
    if hist_col not in df.columns or len(df) < 5:
        return result
    hist = df[hist_col].dropna()
    if len(hist) < 3:
        return result
    expanding, shrinking = 0, 0
    for i in range(len(hist) - 1, max(len(hist) - 6, 0), -1):
        if abs(hist.iloc[i]) > abs(hist.iloc[i - 1]):
            expanding += 1
        else:
            shrinking += 1
    last_val = hist.iloc[-1]
    if last_val > 0 and expanding > shrinking:
        result.update(trend="bullish_expanding", description=f"MACD柱状图正值扩张({last_val:.3f})，多头动能增强")
    elif last_val > 0:
        result.update(trend="bullish_shrinking", description=f"MACD柱状图正值收缩({last_val:.3f})，多头动能减弱")
    elif last_val < 0 and expanding > shrinking:
        result.update(trend="bearish_expanding", description=f"MACD柱状图负值扩张({last_val:.3f})，空头动能增强")
    elif last_val < 0:
        result.update(trend="bearish_shrinking", description=f"MACD柱状图负值收缩({last_val:.3f})，空头动能减弱")
    return result


def detect_volume_anomaly(df: pd.DataFrame) -> Dict[str, Any]:
    """检测成交量异动"""
    result = {"ratio": 1.0, "anomaly": None, "consecutive_high": 0, "description": ""}
    if len(df) < 21:
        return result
    vol = df["volume"]
    vol_ma20 = vol.rolling(20).mean()
    if vol_ma20.iloc[-1] <= 0:
        return result
    ratio = vol.iloc[-1] / vol_ma20.iloc[-1]
    result["ratio"] = round(ratio, 2)
    consecutive = 0
    for i in range(len(vol) - 1, max(len(vol) - 10, 0), -1):
        if vol_ma20.iloc[i] > 0 and vol.iloc[i] / vol_ma20.iloc[i] > 1.3:
            consecutive += 1
        else:
            break
    result["consecutive_high"] = consecutive
    if ratio > 3:
        result.update(anomaly="extreme", description=f"成交量异常放大({ratio:.1f}倍于20日均量)")
    elif ratio > 2:
        result.update(anomaly="high", description=f"成交量显著放大({ratio:.1f}倍于20日均量)")
    elif ratio < 0.5:
        result.update(anomaly="low", description=f"成交量极度萎缩(仅{ratio:.1f}倍于20日均量)")
    return result


def detect_consecutive_days(df: pd.DataFrame) -> Dict[str, Any]:
    """检测连涨/连跌天数"""
    result = {"consecutive_up": 0, "consecutive_down": 0, "description": ""}
    if len(df) < 2:
        return result
    close = df["close"]
    up, down = 0, 0
    for i in range(len(close) - 1, 0, -1):
        if close.iloc[i] > close.iloc[i - 1]:
            if down > 0:
                break
            up += 1
        elif close.iloc[i] < close.iloc[i - 1]:
            if up > 0:
                break
            down += 1
        else:
            break
    result["consecutive_up"] = up
    result["consecutive_down"] = down
    if up >= 3:
        result["description"] = f"连涨{up}天"
    elif down >= 3:
        result["description"] = f"连跌{down}天"
    return result
