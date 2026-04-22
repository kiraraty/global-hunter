"""Sectors API router — 板块总览 + 板块详情"""
import logging
from fastapi import APIRouter, Query
from agent.services.sector_service import SectorService
from agent.services.stock_universe import StockUniverseService

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/sectors")
def get_sectors_overview():
    """板块总览：11 个 GICS 板块 + ETF 涨跌 + 成分股数量"""
    try:
        data = SectorService().get_sector_overview()
        return {"sectors": data}
    except Exception as e:
        logger.error(f"Sectors overview failed: {e}")
        return {"sectors": [], "error": str(e)}


@router.get("/api/sectors/{sector_name}")
def get_sector_detail(
    sector_name: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    """板块详情：成分股分页列表 + 板块 ETF 表现"""
    universe = StockUniverseService()
    stocks = universe.get_sector_stocks_detail(sector_name)

    total = len(stocks)
    start = (page - 1) * page_size
    end = start + page_size
    page_stocks = stocks[start:end]

    # 获取该板块 ETF 表现
    from agent.services.sector_service import _SECTOR_TO_ETF, SectorService
    etf = _SECTOR_TO_ETF.get(sector_name, "")
    etf_performance = {}
    if etf:
        try:
            etf_performance = SectorService()._get_etf_performance(etf)
        except Exception:
            pass

    return {
        "sector": sector_name,
        "etf": etf,
        "etf_performance": etf_performance,
        "stocks": page_stocks,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/api/universe/search")
def search_stocks(
    q: str = Query(..., min_length=1, description="搜索关键词"),
    limit: int = Query(20, ge=1, le=100),
):
    """按 symbol 或公司名搜索股票"""
    universe = StockUniverseService()
    results = universe.search(q, limit=limit)
    return {"results": results, "total": len(results)}
