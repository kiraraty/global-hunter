"""Batch Analysis API router"""
import logging
from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from server.batch import create_batch_job, get_batch_job, start_batch_job

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/batch-analysis")
def trigger_batch(
    screener_run_id: int = Query(...),
    symbols: str = Query(..., description="Comma-separated symbols, e.g. AAPL,MSFT,NVDA"),
    timeframe: str = Query("1d"),
):
    """启动后台批量分析，立即返回 job_id"""
    symbol_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not symbol_list:
        raise HTTPException(400, "No symbols provided")
    if len(symbol_list) > 10:
        raise HTTPException(400, "Max 10 symbols per batch")

    job = create_batch_job(screener_run_id, symbol_list, timeframe)
    start_batch_job(job)

    return {
        "job_id": job.job_id,
        "symbols": symbol_list,
        "status": "running",
    }


@router.get("/api/batch-analysis/{job_id}")
def poll_batch(job_id: str):
    """轮询批量分析进度"""
    job = get_batch_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found (may have expired after server restart)")

    stocks = {}
    for sym, sj in job.stocks.items():
        stocks[sym] = {
            "status": sj.status,
            "analysis_id": sj.analysis_id,
            "error": sj.error,
            "llm_action": sj.llm_action,
            "llm_confidence": sj.llm_confidence,
            "llm_risk_level": sj.llm_risk_level,
            "llm_sentiment": sj.llm_sentiment,
        }

    return {
        "job_id": job.job_id,
        "screener_run_id": job.screener_run_id,
        "status": job.status,
        "total": len(job.symbols),
        "completed": job.completed_count,
        "failed": job.failed_count,
        "current_symbol": job.current_symbol,
        "stocks": stocks,
    }
