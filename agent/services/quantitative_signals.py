"""Quantitative market signal computation — pure math, no LLM, no DB."""
from __future__ import annotations

import logging
import time
import random
from curl_cffi import requests as curl_requests
from typing import Any

import yfinance as yf

logger = logging.getLogger(__name__)

# --- 全局请求限流 ---
_last_request_time = 0
_MIN_REQUEST_INTERVAL = 1.2  # 每次请求间隔至少1.2秒

# --- 缓存层 ---
_q_cache: dict[str, Any] = {}
_CACHE_TTL = 300  # 5 分钟


def _q_cache_get(key: str):
    entry = _q_cache.get(key)
    if entry and (time.time() - entry[0]) < _CACHE_TTL:
        return entry[1]
    return None


def _q_cache_set(key: str, data):
    _q_cache[key] = (time.time(), data)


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


def _trend(drivers: dict, symbol: str) -> list[float]:
    return drivers.get(symbol, {}).get("trend", [])


def _price(drivers: dict, symbol: str) -> float:
    return float(drivers.get(symbol, {}).get("price", 0) or 0)


def _change(drivers: dict, symbol: str) -> float:
    return float(drivers.get(symbol, {}).get("change", 0) or 0)


def _roc(trend: list[float]) -> float | None:
    if len(trend) < 2 or trend[0] == 0:
        return None
    return round((trend[-1] / trend[0] - 1) * 100, 4)


def _ratio_roc(trend_a: list[float], trend_b: list[float]) -> float | None:
    if len(trend_a) < 2 or len(trend_b) < 2 or trend_b[0] == 0 or trend_b[-1] == 0 or trend_a[0] == 0:
        return None
    ratio_now = trend_a[-1] / trend_b[-1]
    ratio_start = trend_a[0] / trend_b[0]
    if ratio_start == 0:
        return None
    return round((ratio_now / ratio_start - 1) * 100, 4)


def _signal_vix_regime(drivers: dict) -> dict[str, Any]:
    vix = _price(drivers, "^VIX")
    vix3m = _price(drivers, "^VIX3M")
    ratio = round(vix / vix3m, 4) if vix3m > 0 else 1.0
    metrics = {"vix": vix, "vix3m": vix3m, "ratio": ratio}

    if vix <= 0 and vix3m <= 0:
        return _make("vix_regime", "VIX 数据缺失", "VIX 数据不可用", "neutral", 0, 0.5, 0, metrics=metrics)

    if vix > 30 or ratio > 1.15:
        return _make("vix_regime",
                      f"VIX 极端恐慌: {vix:.1f}, 期限结构比 {ratio:.2f}",
                      f"VIX 位于 {vix:.1f}，VIX/VIX3M={ratio:.2f} 深度 backwardation，市场处于极端恐慌状态。",
                      "bearish", 0.9, 0.93, 9,
                      why="VIX 期限结构倒挂表明短期恐慌显著超过中期预期，历史上对应大幅回调或危机窗口。",
                      invalidation="VIX 回落至 25 以下且 VIX/VIX3M < 1.0 则恐慌信号解除。",
                      assets=["us_equity", "hk_equity", "china_equity"],
                      source_tier="official", metrics=metrics)
    if vix > 25 or ratio > 1.05:
        return _make("vix_regime",
                      f"VIX 恐慌升温: {vix:.1f}, 期限结构比 {ratio:.2f}",
                      f"VIX={vix:.1f}，VIX/VIX3M={ratio:.2f}，期限结构接近或已进入 backwardation，风险偏好下降。",
                      "bearish", 0.7, 0.93, 7,
                      why="VIX 升至 25+ 或期限结构倒挂表明对冲需求激增，通常先于更大幅度回调。",
                      invalidation="VIX 跌回 20 以下且 ratio < 0.95 则恐慌信号证伪。",
                      assets=["us_equity", "hk_equity", "china_equity"],
                      source_tier="official", metrics=metrics)
    if vix < 15 and ratio < 0.9:
        return _make("vix_regime",
                      f"VIX 低位自满: {vix:.1f}, 期限结构比 {ratio:.2f}",
                      f"VIX={vix:.1f} 处于极低水平，VIX/VIX3M={ratio:.2f} 深度 contango，市场自满。",
                      "bullish", 0.6, 0.93, 5,
                      why="VIX 低位 + 正常 contango 说明市场波动预期平静，适合风险资产配置。但需警惕自满陷阱。",
                      invalidation="VIX 突破 18 以上或 ratio 升至 0.95+ 则自满窗口关闭。",
                      assets=["us_equity"],
                      source_tier="official", metrics=metrics)
    return _make("vix_regime", f"VIX 中性: {vix:.1f}", f"VIX={vix:.1f}，VIX/VIX3M={ratio:.2f}，无明确方向信号。",
                  "neutral", 0.3, 0.93, 3, metrics=metrics)


def _signal_credit_spread(drivers: dict) -> dict[str, Any]:
    roc = _ratio_roc(_trend(drivers, "HYG"), _trend(drivers, "IEF"))
    metrics = {"hyg_ief_roc_5d_pct": roc}
    if roc is None:
        return _make("credit_spread", "信用利差数据缺失", "HYG/IEF 数据不可用", "neutral", 0, 0.5, 0, metrics=metrics)

    if roc < -0.8:
        return _make("credit_spread",
                      f"信用利差急剧走阔: HYG/IEF 5日变化 {roc:+.2f}%",
                      f"高收益债相对国债 5 日下跌 {abs(roc):.2f}%，信用利差快速走阔，信用压力信号。",
                      "bearish", 0.85, 0.88, 8,
                      why="信用利差走阔 > 0.8% 反映市场对违约风险的定价急升，是 risk-off 的领先信号。",
                      invalidation="HYG/IEF 比值反弹超过 0.3% 则信用压力缓解。",
                      assets=["us_equity", "hk_equity", "rates"],
                      source_tier="derived", metrics=metrics)
    if roc < -0.3:
        return _make("credit_spread",
                      f"信用利差走阔: HYG/IEF 5日变化 {roc:+.2f}%",
                      f"高收益债相对国债 5 日下跌 {abs(roc):.2f}%，信用利差温和走阔。",
                      "bearish", 0.6, 0.88, 6,
                      why="信用利差走阔反映风险溢价上升，对权益资产偏负面。",
                      invalidation="HYG/IEF 比值企稳或反弹则信号减弱。",
                      assets=["us_equity", "rates"],
                      source_tier="derived", metrics=metrics)
    if roc > 0.3:
        return _make("credit_spread",
                      f"信用利差收窄: HYG/IEF 5日变化 {roc:+.2f}%",
                      f"高收益债相对国债 5 日上涨 {roc:.2f}%，信用利差收窄，风险偏好改善。",
                      "bullish", 0.6, 0.88, 6,
                      why="信用利差收窄表明市场对信用风险的担忧下降，利好风险资产。",
                      invalidation="HYG/IEF 比值回落超过 0.3% 则改善信号证伪。",
                      assets=["us_equity", "rates"],
                      source_tier="derived", metrics=metrics)
    return _make("credit_spread", f"信用利差平稳: HYG/IEF 5日变化 {roc:+.2f}%",
                  f"HYG/IEF 5 日变化 {roc:+.2f}%，信用利差无显著方向。", "neutral", 0.3, 0.88, 3, metrics=metrics)


def _signal_yield_level(drivers: dict) -> dict[str, Any]:
    tnx = _price(drivers, "^TNX")
    tnx_chg = _change(drivers, "^TNX")
    metrics = {"tnx_yield_pct": tnx, "tnx_5d_change_pct": tnx_chg}
    if tnx <= 0:
        return _make("yield_level", "美债收益率数据缺失", "^TNX 数据不可用", "neutral", 0, 0.5, 0, metrics=metrics)

    if tnx > 5.0:
        return _make("yield_level",
                      f"10Y 美债收益率极高: {tnx:.2f}%",
                      f"10 年美债收益率 {tnx:.2f}%，处于极端高位，金融条件严重收紧。",
                      "bearish", 0.9, 0.92, 9,
                      why="5%+ 的 10 年美债利率对所有久期资产构成严重估值压力。",
                      invalidation="10Y 回落 20bps+ 则极端信号缓解。",
                      assets=["rates", "us_equity", "china_equity", "hk_equity"],
                      source_tier="official", metrics=metrics)
    if tnx > 4.5 and tnx_chg > 0:
        return _make("yield_level",
                      f"10Y 美债收益率高位上行: {tnx:.2f}% ({tnx_chg:+.1f}%)",
                      f"10 年美债 {tnx:.2f}% 且仍在上行（5 日变动 {tnx_chg:+.1f}%），高估值资产承压。",
                      "bearish", 0.7, 0.92, 7,
                      why="4.5%+ 且上行的利率环境压制成长股估值，推升资金成本。",
                      invalidation="10Y 回落 10bps+ 且方向反转则信号减弱。",
                      assets=["rates", "us_equity", "hk_equity"],
                      source_tier="official", metrics=metrics)
    if tnx < 3.8 and tnx_chg < 0:
        return _make("yield_level",
                      f"10Y 美债收益率低位下行: {tnx:.2f}% ({tnx_chg:+.1f}%)",
                      f"10 年美债 {tnx:.2f}% 且继续下行，低利率环境利好成长资产。",
                      "bullish", 0.65, 0.92, 6,
                      why="利率下行降低折现率，对成长股和长久期资产形成估值支撑。",
                      invalidation="10Y 反弹 10bps+ 则利率下行信号证伪。",
                      assets=["rates", "us_equity"],
                      source_tier="official", metrics=metrics)
    return _make("yield_level", f"10Y 美债收益率中性: {tnx:.2f}%",
                  f"10Y={tnx:.2f}%，5 日变动 {tnx_chg:+.1f}%，无极端信号。", "neutral", 0.3, 0.92, 3, metrics=metrics)


def _signal_risk_appetite(drivers: dict) -> dict[str, Any]:
    roc = _ratio_roc(_trend(drivers, "SPY"), _trend(drivers, "TLT"))
    metrics = {"spy_tlt_roc_5d_pct": roc}
    if roc is None:
        return _make("risk_appetite", "风险偏好数据缺失", "SPY/TLT 数据不可用", "neutral", 0, 0.5, 0, metrics=metrics)

    if roc < -2.5:
        return _make("risk_appetite",
                      f"剧烈 risk-off 轮动: SPY/TLT 5日 {roc:+.2f}%",
                      f"SPY 相对 TLT 5 日下跌 {abs(roc):.2f}%，资金大幅涌入国债避险。",
                      "bearish", 0.9, 0.87, 8,
                      why="SPY/TLT 比值急跌表明机构级 flight-to-quality，通常伴随权益市场大幅调整。",
                      invalidation="SPY/TLT 比值反弹超 1% 则避险轮动耗尽。",
                      assets=["us_equity", "etf", "rates"],
                      source_tier="derived", metrics=metrics)
    if roc < -1.0:
        return _make("risk_appetite",
                      f"Risk-off 轮动: SPY/TLT 5日 {roc:+.2f}%",
                      f"SPY 相对 TLT 5 日下跌 {abs(roc):.2f}%，资金从权益转向国债。",
                      "bearish", 0.65, 0.87, 6,
                      why="SPY/TLT 下行反映风险偏好降温，权益仓位需谨慎。",
                      invalidation="SPY/TLT 反弹超 1% 则 risk-off 信号消退。",
                      assets=["us_equity", "etf", "rates"],
                      source_tier="derived", metrics=metrics)
    if roc > 1.0:
        return _make("risk_appetite",
                      f"Risk-on 轮动: SPY/TLT 5日 {roc:+.2f}%",
                      f"SPY 相对 TLT 5 日上涨 {roc:.2f}%，资金从国债转向权益。",
                      "bullish", 0.65, 0.87, 6,
                      why="SPY/TLT 上行表明风险偏好回升，权益资产获资金青睐。",
                      invalidation="SPY/TLT 回落超 1% 则 risk-on 信号减弱。",
                      assets=["us_equity", "etf"],
                      source_tier="derived", metrics=metrics)
    return _make("risk_appetite", f"风险偏好中性: SPY/TLT 5日 {roc:+.2f}%",
                  f"SPY/TLT 5 日变化 {roc:+.2f}%，风险偏好无明确方向。", "neutral", 0.3, 0.87, 3, metrics=metrics)


def _signal_usd_momentum(drivers: dict) -> dict[str, Any]:
    roc = _roc(_trend(drivers, "DX-Y.NYB"))
    metrics = {"dxy_roc_5d_pct": roc}
    if roc is None:
        return _make("usd_momentum", "美元数据缺失", "DXY 数据不可用", "neutral", 0, 0.5, 0, metrics=metrics)

    if abs(roc) > 2.0:
        strength = 0.9
    else:
        strength = 0.65

    if roc > 0.8:
        return _make("usd_momentum",
                      f"美元走强: DXY 5日 {roc:+.2f}%",
                      f"美元指数 5 日上涨 {roc:.2f}%，美元走强收紧全球流动性条件。",
                      "bearish", strength, 0.88, 7,
                      why="美元走强压制新兴市场、大宗商品和离岸中资资产。",
                      invalidation="DXY 回落超 0.5% 则美元动量信号消退。",
                      assets=["fx", "commodity", "china_equity", "hk_equity"],
                      source_tier="derived", metrics=metrics)
    if roc < -0.8:
        return _make("usd_momentum",
                      f"美元走弱: DXY 5日 {roc:+.2f}%",
                      f"美元指数 5 日下跌 {abs(roc):.2f}%，流动性条件边际放松。",
                      "bullish", strength, 0.88, 6,
                      why="美元走弱释放全球流动性，利好新兴市场和大宗商品。",
                      invalidation="DXY 反弹超 0.5% 则弱势美元信号证伪。",
                      assets=["fx", "commodity", "china_equity", "hk_equity"],
                      source_tier="derived", metrics=metrics)
    return _make("usd_momentum", f"美元中性: DXY 5日 {roc:+.2f}%",
                  f"DXY 5 日变化 {roc:+.2f}%，无明确方向。", "neutral", 0.3, 0.88, 3, metrics=metrics)


def _signal_gold_momentum(drivers: dict, extended_data: dict | None) -> dict[str, Any]:
    roc_5d = _roc(_trend(drivers, "GLD"))
    gld_20d = (extended_data or {}).get("GLD_20d", [])
    roc_20d = _roc(gld_20d) if len(gld_20d) >= 2 else None
    acceleration = round(roc_5d - (roc_20d * 5 / 20), 4) if roc_5d is not None and roc_20d is not None else None
    metrics = {"gld_roc_5d_pct": roc_5d, "gld_roc_20d_pct": roc_20d, "acceleration": acceleration}

    if roc_5d is None:
        return _make("gold_momentum", "黄金数据缺失", "GLD 数据不可用", "neutral", 0, 0.5, 0, metrics=metrics)

    if roc_5d > 1.5 and (acceleration is None or acceleration > 0.5):
        return _make("gold_momentum",
                      f"黄金加速上涨: 5日 {roc_5d:+.2f}%, 加速度 {acceleration if acceleration is not None else 'N/A'}",
                      f"GLD 5 日上涨 {roc_5d:.2f}%，fear bid 增强，避险情绪升温。",
                      "bearish", 0.7, 0.85, 7,
                      why="黄金加速上行通常反映市场对尾部风险的对冲需求激增，对权益资产偏负面。",
                      invalidation="GLD 5 日 ROC 转负则 fear bid 消退。",
                      assets=["gold", "commodity", "us_equity"],
                      source_tier="derived", metrics=metrics)
    if roc_5d < -1.0 and (acceleration is None or acceleration < -0.5):
        return _make("gold_momentum",
                      f"黄金动量衰退: 5日 {roc_5d:+.2f}%, 加速度 {acceleration if acceleration is not None else 'N/A'}",
                      f"GLD 5 日下跌 {abs(roc_5d):.2f}%，避险需求减弱，风险偏好回升。",
                      "bullish", 0.6, 0.85, 5,
                      why="黄金走弱反映避险情绪消退，资金可能回流权益市场。",
                      invalidation="GLD 5 日 ROC 转正则避险可能重新启动。",
                      assets=["gold", "us_equity"],
                      source_tier="derived", metrics=metrics)
    return _make("gold_momentum", f"黄金中性: 5日 {roc_5d:+.2f}%",
                  f"GLD 5 日变化 {roc_5d:+.2f}%，无明确加速/减速信号。", "neutral", 0.3, 0.85, 3, metrics=metrics)


def _signal_northbound(northbound_flow: dict | None) -> dict[str, Any]:
    net_in = float((northbound_flow or {}).get("net_in_bn", 0) or 0)
    metrics = {"net_in_bn_cny": net_in}

    if net_in == 0 and not northbound_flow:
        return _make("northbound_flow", "北向资金数据缺失", "北向资金数据不可用", "neutral", 0, 0.5, 0, metrics=metrics)

    strength = 0.9 if abs(net_in) > 80 else 0.65

    if net_in > 30:
        return _make("northbound_flow",
                      f"北向资金净流入 {net_in:.0f} 亿",
                      f"北向资金净流入 {net_in:.0f} 亿元，外资主动买入 A 股。",
                      "bullish", strength, 0.90, 7,
                      why="北向资金是 A/H 股重要的边际定价力量，持续净流入通常预示市场偏强。",
                      invalidation=f"北向资金反转为净流出 > 20 亿则信号失效。",
                      assets=["china_equity", "hk_equity"],
                      source_tier="official", metrics=metrics)
    if net_in < -30:
        return _make("northbound_flow",
                      f"北向资金净流出 {abs(net_in):.0f} 亿",
                      f"北向资金净流出 {abs(net_in):.0f} 亿元，外资撤离 A 股。",
                      "bearish", strength, 0.90, 7,
                      why="北向资金大幅流出通常反映外资对中国宏观或政策的担忧加剧。",
                      invalidation=f"北向资金反转为净流入 > 20 亿则信号失效。",
                      assets=["china_equity", "hk_equity"],
                      source_tier="official", metrics=metrics)
    return _make("northbound_flow", f"北向资金中性: {net_in:+.0f} 亿",
                  f"北向资金净额 {net_in:+.0f} 亿，无显著方向。", "neutral", 0.3, 0.90, 3, metrics=metrics)


def _signal_market_breadth(drivers: dict) -> dict[str, Any]:
    roc = _ratio_roc(_trend(drivers, "RSP"), _trend(drivers, "SPY"))
    metrics = {"rsp_spy_roc_5d_pct": roc}
    if roc is None:
        return _make("market_breadth", "市场宽度数据缺失", "RSP/SPY 数据不可用", "neutral", 0, 0.5, 0, metrics=metrics)

    if roc < -1.0:
        return _make("market_breadth",
                      f"市场宽度严重恶化: RSP/SPY 5日 {roc:+.2f}%",
                      f"等权 S&P 相对市值加权 5 日下跌 {abs(roc):.2f}%，领涨极度集中，市场脆弱。",
                      "bearish", 0.85, 0.86, 8,
                      why="宽度严重恶化表明只有少数大盘股在支撑指数，内部已经走弱，是回调的前置信号。",
                      invalidation="RSP/SPY 比值反弹超 0.5% 则宽度信号改善。",
                      assets=["us_equity", "etf"],
                      source_tier="derived", metrics=metrics)
    if roc < -0.3:
        return _make("market_breadth",
                      f"市场宽度收窄: RSP/SPY 5日 {roc:+.2f}%",
                      f"等权 S&P 相对市值加权 5 日下跌 {abs(roc):.2f}%，领涨集中度上升。",
                      "bearish", 0.6, 0.86, 5,
                      why="市场宽度收窄意味着上涨参与度下降，持续性存疑。",
                      invalidation="RSP/SPY 比值企稳或反弹则宽度担忧缓解。",
                      assets=["us_equity", "etf"],
                      source_tier="derived", metrics=metrics)
    if roc > 0.3:
        return _make("market_breadth",
                      f"市场宽度扩张: RSP/SPY 5日 {roc:+.2f}%",
                      f"等权 S&P 相对市值加权 5 日上涨 {roc:.2f}%，上涨参与度健康。",
                      "bullish", 0.6, 0.86, 6,
                      why="宽度扩张表明不仅头部大盘股上涨，中小盘也在跟进，行情更健康持久。",
                      invalidation="RSP/SPY 比值回落超 0.3% 则宽度改善信号消退。",
                      assets=["us_equity", "etf"],
                      source_tier="derived", metrics=metrics)
    return _make("market_breadth", f"市场宽度中性: RSP/SPY 5日 {roc:+.2f}%",
                  f"RSP/SPY 5 日变化 {roc:+.2f}%，宽度无显著变化。", "neutral", 0.3, 0.86, 3, metrics=metrics)


def _make(
    signal_id: str,
    title: str,
    claim: str,
    direction: str,
    strength: float,
    confidence: float,
    importance: float,
    *,
    why: str = "",
    invalidation: str = "",
    assets: list[str] | None = None,
    source_tier: str = "derived",
    metrics: dict | None = None,
) -> dict[str, Any]:
    return {
        "signal_id": signal_id,
        "title": title,
        "claim": claim,
        "direction": direction,
        "strength": strength,
        "confidence": confidence,
        "importance_score": importance,
        "why_it_matters": why,
        "invalidation_hint": invalidation,
        "impacted_assets": assets or [],
        "source_tier": source_tier,
        "metrics": metrics or {},
    }


def fetch_extended_data() -> dict[str, Any]:
    """获取需要更长回看窗口的数据（20 日 GLD）。"""
    cache_key = "extended_data_gld"
    cached = _q_cache_get(cache_key)
    if cached is not None:
        return cached

    extended: dict[str, Any] = {}
    _rate_limit()
    session = _get_yf_session()

    try:
        def _do_fetch():
            return yf.download("GLD", period="1mo", interval="1d", progress=False, session=session)

        gld = _retry_with_backoff(_do_fetch)
        if not gld.empty:
            closes = gld["Close"].dropna()
            if hasattr(closes, "values"):
                extended["GLD_20d"] = [float(v) for v in closes.tail(20).values.flatten()]
    except Exception as exc:
        logger.warning("Extended data fetch failed for GLD: %s", exc)

    _q_cache_set(cache_key, extended)
    return extended


def compute_quant_signals(
    drivers: dict[str, dict[str, Any]],
    northbound_flow: dict[str, Any] | None = None,
    extended_data: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """计算 8 个量化市场信号。纯计算，无 LLM/DB 调用。"""
    return [
        _signal_vix_regime(drivers),
        _signal_credit_spread(drivers),
        _signal_yield_level(drivers),
        _signal_risk_appetite(drivers),
        _signal_usd_momentum(drivers),
        _signal_gold_momentum(drivers, extended_data),
        _signal_northbound(northbound_flow),
        _signal_market_breadth(drivers),
    ]
