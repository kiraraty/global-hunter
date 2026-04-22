"""Macro Agent - 宏观环境采集 Agent

整合 Finnhub 报价 + 经济日历，输出结构化 macro_view。
直接复用 code-m 的 MacroService。
"""
import logging
from typing import Dict, Any
from agent.services.macro_service import MacroService

logger = logging.getLogger(__name__)


def macro_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """
    Macro Agent: 采集宏观经济数据，输出 macro_view

    数据源:
    - Finnhub: SPY/QQQ/GLD/TLT/UUP 报价
    - 汇通财经/ForexFactory: 经济日历
    """
    sources: Dict[str, str] = {}

    try:
        macro_service = MacroService()

        try:
            macro_data = macro_service.get_macro_data()
            sources["finnhub"] = "ok"
            sources["calendar"] = "ok"
        except Exception as e:
            logger.error(f"[MacroAgent] fetch failed: {e}")
            macro_data = {
                "macro_bias": "neutral",
                "macro_summary": f"宏观数据获取失败: {e}",
                "upcoming_events": [],
            }
            sources["finnhub"] = f"error: {e}"
            sources["calendar"] = f"error: {e}"

        macro_view = {
            "spy": macro_data.get("spy"),
            "qqq": macro_data.get("qqq"),
            "gld": macro_data.get("gld"),
            "tlt": macro_data.get("tlt"),
            "uup": macro_data.get("uup"),
            "vixy": macro_data.get("vixy"),
            "tnx": macro_data.get("^tnx"),
            "fed": macro_data.get("fed", {}),
            "upcoming_events": macro_data.get("upcoming_events", []),
            "macro_bias": macro_data.get("macro_bias", "neutral"),
            "macro_summary": macro_data.get("macro_summary", ""),
        }

        _log_macro(macro_view)

        return {
            "macro_view": macro_view,
            "data_sources": {"macro": sources},
        }

    except Exception as e:
        logger.error(f"[MacroAgent] unexpected failure: {e}", exc_info=True)
        sources["_fatal"] = f"error: {e}"
        return {
            "macro_view": {},
            "data_sources": {"macro": sources},
        }


def _log_macro(view: dict):
    """日志输出宏观摘要"""
    parts = []

    spy = view.get("spy")
    if spy:
        parts.append(f"SPY={spy['price']}({spy['change_pct']:+.1f}%)")

    gld = view.get("gld")
    if gld:
        parts.append(f"GLD={gld['price']}({gld['change_pct']:+.1f}%)")

    events = view.get("upcoming_events", [])
    high_soon = [e for e in events if e.get("impact") == "High" and e.get("days_away", 99) <= 2]
    if high_soon:
        parts.append(f"近期事件={len(high_soon)}个")

    parts.append(f"bias={view.get('macro_bias', '?')}")

    logger.info(f"[MacroAgent] {', '.join(parts)}")
