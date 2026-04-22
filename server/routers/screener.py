"""Screener API router"""
import json
import logging
from typing import Optional
from datetime import datetime
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from agent.nodes.screener_node import screener_node
from server.database import get_db
from server.models import ScreenerRun

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/screener")
def run_screener(
    top_n: int = Query(20, ge=1, le=50),
    min_market_cap: float = Query(10e9),
    max_pe: float = Query(50),
    min_volume: int = Query(1_000_000),
    sector: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """运行选股筛选"""
    result = screener_node(
        top_n=top_n,
        min_market_cap=min_market_cap,
        max_pe=max_pe,
        min_volume=min_volume,
        sector=sector,
    )

    # 存库 — 把 sector 写入 criteria
    criteria = result.get("criteria", {})
    if sector:
        criteria["sector"] = sector
    top_symbols = [r["symbol"] for r in result.get("results", [])]
    record = ScreenerRun(
        criteria_json=json.dumps(criteria),
        results_json=json.dumps(result.get("results", []), ensure_ascii=False, default=str),
        top_picks=",".join(top_symbols),
        total_screened=result.get("total_screened", 0),
        total_passed=result.get("total_passed", 0),
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    return {
        "id": record.id,
        "created_at": record.created_at,
        "total_screened": result.get("total_screened", 0),
        "total_passed": result.get("total_passed", 0),
        "results": result.get("results", []),
    }


@router.get("/api/screener/history")
def get_screener_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """获取选股历史"""
    q = db.query(ScreenerRun)
    total = q.count()
    records = (
        q.order_by(ScreenerRun.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    items = []
    for r in records:
        items.append({
            "id": r.id,
            "created_at": r.created_at,
            "top_picks": r.top_picks.split(",") if r.top_picks else [],
            "total_screened": r.total_screened,
            "total_passed": r.total_passed,
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/api/screener/{run_id}")
def get_screener_detail(run_id: int, db: Session = Depends(get_db)):
    """获取选股详情"""
    record = db.query(ScreenerRun).filter(ScreenerRun.id == run_id).first()
    if not record:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Screener run not found")

    return {
        "id": record.id,
        "created_at": record.created_at,
        "criteria": json.loads(record.criteria_json) if record.criteria_json else {},
        "results": json.loads(record.results_json) if record.results_json else [],
        "top_picks": record.top_picks.split(",") if record.top_picks else [],
        "total_screened": record.total_screened,
        "total_passed": record.total_passed,
    }
