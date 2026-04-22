"""Sector Agent - 板块/行业采集 Agent

整合 SectorService，输出结构化 sector_view。
"""
import logging
from typing import Dict, Any
from agent.services.sector_service import SectorService

logger = logging.getLogger(__name__)


def sector_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """
    Sector Agent: 采集板块/行业数据，输出 sector_view

    数据源:
    - yfinance: 板块 ETF 表现
    - yfinance: 行业分类 + 同行对比
    """
    sources: Dict[str, str] = {}

    try:
        symbol = state.get("symbol", "AAPL")
        svc = SectorService()

        try:
            sector_data = svc.get_sector_data(symbol)
            sources["sector_etf"] = "ok"
            sources["peers"] = "ok" if sector_data.get("industry_peers") else "empty"
        except Exception as e:
            logger.error(f"[SectorAgent] fetch failed: {e}")
            sector_data = {
                "sector": "",
                "industry": "",
                "sector_signal": "neutral",
                "sector_summary": f"板块数据获取失败: {e}",
            }
            sources["sector_etf"] = f"error: {e}"
            sources["peers"] = f"error: {e}"

        _log_sector(symbol, sector_data)

        return {
            "sector_view": sector_data,
            "data_sources": {"sector": sources},
        }

    except Exception as e:
        logger.error(f"[SectorAgent] unexpected failure: {e}", exc_info=True)
        sources["_fatal"] = f"error: {e}"
        return {
            "sector_view": {},
            "data_sources": {"sector": sources},
        }


def _log_sector(symbol: str, data: dict):
    """日志输出板块摘要"""
    parts = [symbol]

    sector = data.get("sector")
    if sector:
        parts.append(f"sector={sector}")

    etf = data.get("sector_etf")
    perf = data.get("sector_performance", {})
    if etf and perf.get("change_1m") is not None:
        parts.append(f"{etf} 1m={perf['change_1m']:+.1f}%")

    rank = data.get("sector_rank")
    total = data.get("total_sectors")
    if rank:
        parts.append(f"rank={rank}/{total or '?'}")

    vs_spy = data.get("sector_vs_spy")
    if vs_spy is not None:
        parts.append(f"vs_SPY={vs_spy:+.1f}%")

    parts.append(f"signal={data.get('sector_signal', '?')}")

    logger.info(f"[SectorAgent] {', '.join(parts)}")
