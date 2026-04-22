"""Fundamental Agent - 基本面采集 Agent

整合 FundamentalService，输出结构化 fundamental_view。
"""
import logging
from typing import Dict, Any
from agent.services.fundamental import FundamentalService

logger = logging.getLogger(__name__)


def fundamental_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """
    Fundamental Agent: 采集基本面数据，输出 fundamental_view

    数据源:
    - yfinance: PE/PB/PS/PEG/marketCap/EPS/margins
    - Finnhub: analyst recommendations, price target
    """
    sources: Dict[str, str] = {}

    try:
        symbol = state.get("symbol", "AAPL")
        svc = FundamentalService()

        try:
            fundamental_data = svc.get_fundamentals(symbol)
            sources["yfinance"] = "ok"
            sources["finnhub_analyst"] = "ok"
        except Exception as e:
            logger.error(f"[FundamentalAgent] fetch failed: {e}")
            fundamental_data = {
                "valuation": {},
                "earnings": {},
                "analyst": {},
                "fundamental_signal": "neutral",
                "fundamental_summary": f"基本面数据获取失败: {e}",
            }
            sources["yfinance"] = f"error: {e}"
            sources["finnhub_analyst"] = f"error: {e}"

        _log_fundamental(symbol, fundamental_data)

        return {
            "fundamental_view": fundamental_data,
            "data_sources": {"fundamental": sources},
        }

    except Exception as e:
        logger.error(f"[FundamentalAgent] unexpected failure: {e}", exc_info=True)
        sources["_fatal"] = f"error: {e}"
        return {
            "fundamental_view": {},
            "data_sources": {"fundamental": sources},
        }


def _log_fundamental(symbol: str, data: dict):
    """日志输出基本面摘要"""
    parts = [symbol]

    val = data.get("valuation", {})
    if val.get("pe_ratio") is not None:
        parts.append(f"PE={val['pe_ratio']:.1f}")
    if val.get("market_cap") is not None:
        mc = val["market_cap"]
        if mc >= 1e12:
            parts.append(f"MCap={mc/1e12:.1f}T")
        elif mc >= 1e9:
            parts.append(f"MCap={mc/1e9:.1f}B")

    analyst = data.get("analyst", {})
    if analyst.get("consensus"):
        parts.append(f"consensus={analyst['consensus']}")
    if analyst.get("target_median"):
        parts.append(f"target=${analyst['target_median']:.0f}")

    parts.append(f"signal={data.get('fundamental_signal', '?')}")

    logger.info(f"[FundamentalAgent] {', '.join(parts)}")
