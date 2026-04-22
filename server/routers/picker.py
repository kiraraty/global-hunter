"""Picker API router — AI 智能选股"""
import asyncio
import json
import logging
from datetime import datetime
from fastapi import APIRouter, Depends, Query, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from agent.picker import run_picker, run_picker_streaming
from server.database import get_db
from server.models import PickerRun, EnsembleDecisionLog, PickerRunMetric

logger = logging.getLogger(__name__)

router = APIRouter()


def _extract_entry_prices(picks: list) -> dict:
    """从 picks 中提取各标的的入场价"""
    return {
        p.get("symbol") or p.get("ticker"): p.get("price")
        for p in picks
        if p.get("price") is not None
    }


def _flatten_screener_candidates(screener_results: dict) -> list:
    """把 screener_results {sector_key: {results: [candidate...]}} 扁平化成 [{symbol, sector, ...}]"""
    candidates = []
    for sector_key, data in (screener_results or {}).items():
        if not isinstance(data, dict):
            continue
        for c in (data.get("results") or []):
            c = dict(c)
            c["sector"] = sector_key
            candidates.append(c)
    return candidates


def _save_ensemble_logs(db: Session, run_id: int, result: dict) -> None:
    """将量化中间结果和宏观数据写入 EnsembleDecisionLog + PickerRunMetric"""
    picks = result.get("picks", [])
    screener_results = result.get("screener_results") or {}
    macro_data = result.get("macro_data") or {}

    # ── EnsembleDecisionLog ──────────────────────────────────────
    # 构造 macro_raw：只保留原始数值字段
    macro_raw = {}
    for key in ("spy", "qqq", "gld", "tlt", "uup", "vixy", "^tnx"):
        entry = macro_data.get(key)
        if entry and isinstance(entry, dict):
            macro_raw[key] = {
                "price": entry.get("price"),
                "change_pct": entry.get("change_pct"),
            }

    ensemble = EnsembleDecisionLog(
        picker_run_id=run_id,
        quant_candidates_json=json.dumps(_flatten_screener_candidates(screener_results), ensure_ascii=False, default=str),
        llm_filter_prompt=result.get("llm_prompt"),
        llm_filter_response=result.get("llm_response"),
        llm_filter_passed_json=json.dumps(
            [p.get("symbol") or p.get("ticker") for p in picks], ensure_ascii=False
        ),
        macro_raw_json=json.dumps(macro_raw, ensure_ascii=False),
        macro_bias=macro_data.get("macro_bias"),
        macro_signals_json=json.dumps(macro_data.get("upcoming_events", [])[:5], ensure_ascii=False, default=str),
        hot_topics_json=json.dumps(result.get("hot_topics", []), ensure_ascii=False, default=str),
        final_picks_json=result.get("picks_json") or json.dumps(picks, ensure_ascii=False, default=str),
        pick_reasoning=result.get("reasoning"),
    )
    db.add(ensemble)
    db.flush()

    # ── PickerRunMetric ────────────────────────────────────────
    all_candidates = _flatten_screener_candidates(screener_results)
    total_passed = len(all_candidates)
    llm_passed_count = len(picks)

    metric = PickerRunMetric(
        picker_run_id=run_id,
        ensemble_log_id=ensemble.id,
        candidate_metrics_json=json.dumps(all_candidates, ensure_ascii=False, default=str),
        quant_pass_count=total_passed,
        llm_pass_count=llm_passed_count,
        llm_filter_hit_rate=round(llm_passed_count / total_passed, 4) if total_passed > 0 else None,
    )
    db.add(metric)


@router.post("/api/picker")
def create_picker(
    sectors: str = Query(None, description="逗号分隔的板块 key，如 tech,semiconductor"),
    top_n: int = Query(10, ge=1, le=30),
    db: Session = Depends(get_db),
):
    sector_list = [s.strip() for s in sectors.split(",") if s.strip()] if sectors else None

    result = run_picker(sectors=sector_list, top_n=top_n)

    if result.get("error") and not result.get("picks"):
        raise HTTPException(status_code=500, detail=result["error"])

    picks = result.get("picks", [])
    entry_prices = _extract_entry_prices(picks)
    total_candidates = sum(
        d.get("total_passed", 0)
        for d in (result.get("screener_results") or {}).values()
        if isinstance(d, dict) and "total_passed" in d
    )

    record = PickerRun(
        sectors_json=json.dumps(result.get("sectors", []), ensure_ascii=False),
        top_n=top_n,
        macro_json=json.dumps(result.get("macro_data", {}), ensure_ascii=False, default=str),
        sector_rankings_json=json.dumps(result.get("sector_rankings", []), ensure_ascii=False, default=str),
        screener_results_json=json.dumps(result.get("screener_results", {}), ensure_ascii=False, default=str),
        picks_json=json.dumps(picks, ensure_ascii=False, default=str),
        macro_summary=result.get("macro_summary"),
        sector_rationale=result.get("sector_rationale"),
        risk_factors_json=json.dumps(result.get("risk_factors", []), ensure_ascii=False),
        reasoning=result.get("reasoning"),
        llm_prompt=result.get("llm_prompt"),
        llm_response=result.get("llm_response"),
        llm_model=result.get("llm_model"),
        top_picks=",".join(p.get("symbol", "") or p.get("ticker", "") for p in picks),
        total_candidates=total_candidates,
        entry_prices_json=json.dumps(entry_prices, ensure_ascii=False),
        backtest_status="pending",
    )
    db.add(record)
    db.flush()  # 获取 record.id，但不提交

    # 同一事务内写入 ensemble log
    _save_ensemble_logs(db, record.id, result)

    db.commit()
    db.refresh(record)

    return {
        "id": record.id,
        "created_at": record.created_at,
        "top_n": top_n,
        "picks": picks,
        "macro_summary": result.get("macro_summary"),
        "sector_rationale": result.get("sector_rationale"),
        "risk_factors": result.get("risk_factors", []),
        "reasoning": result.get("reasoning"),
        "total_candidates": total_candidates,
        "llm_model": result.get("llm_model"),
    }


@router.get("/api/picker/stream")
async def stream_picker(
    sectors: str = Query(None, description="逗号分隔的板块 key"),
    top_n: int = Query(10, ge=1, le=30),
    db: Session = Depends(get_db),
):
    """SSE 流式选股：实时推送每个步骤的进度"""
    sector_list = [s.strip() for s in sectors.split(",") if s.strip()] if sectors else None
    queue = asyncio.Queue()
    loop = asyncio.get_event_loop()

    def _fmt(obj):
        return json.dumps(obj, ensure_ascii=False, default=str)

    def progress_callback(step, status, msg=None, detail=None):
        evt = {"step": step, "status": status, "msg": msg}
        if detail:
            evt["detail"] = detail
        asyncio.run_coroutine_threadsafe(queue.put(evt), loop)

    async def generate():
        task = loop.run_in_executor(
            None,
            lambda: run_picker_streaming(
                sectors=sector_list, top_n=top_n, callback=progress_callback,
            ),
        )

        while not task.done():
            try:
                event = await asyncio.wait_for(queue.get(), timeout=0.3)
                yield f"data: {_fmt(event)}\n\n"
            except asyncio.TimeoutError:
                yield ": heartbeat\n\n"

        # drain remaining events
        while not queue.empty():
            event = await queue.get()
            yield f"data: {_fmt(event)}\n\n"

        result = task.result()

        # save to DB
        try:
            picks = result.get("picks", [])
            entry_prices = _extract_entry_prices(picks)
            total_candidates = sum(
                d.get("total_passed", 0)
                for d in (result.get("screener_results") or {}).values()
                if isinstance(d, dict) and "total_passed" in d
            )
            record = PickerRun(
                sectors_json=json.dumps(result.get("sectors", []), ensure_ascii=False),
                top_n=top_n,
                macro_json=json.dumps(result.get("macro_data", {}), ensure_ascii=False, default=str),
                sector_rankings_json=json.dumps(result.get("sector_rankings", []), ensure_ascii=False, default=str),
                screener_results_json=json.dumps(result.get("screener_results", {}), ensure_ascii=False, default=str),
                picks_json=json.dumps(picks, ensure_ascii=False, default=str),
                macro_summary=result.get("macro_summary"),
                sector_rationale=result.get("sector_rationale"),
                risk_factors_json=json.dumps(result.get("risk_factors", []), ensure_ascii=False),
                reasoning=result.get("reasoning"),
                llm_prompt=result.get("llm_prompt"),
                llm_response=result.get("llm_response"),
                llm_model=result.get("llm_model"),
                top_picks=",".join(p.get("symbol", "") or p.get("ticker", "") for p in picks),
                total_candidates=total_candidates,
                entry_prices_json=json.dumps(entry_prices, ensure_ascii=False),
                backtest_status="pending",
            )
            db.add(record)
            db.flush()  # 获取 record.id，但不提交

            # 同一事务内写入 ensemble log
            _save_ensemble_logs(db, record.id, result)

            db.commit()
            db.refresh(record)

            final = {
                "id": record.id,
                "created_at": str(record.created_at),
                "top_n": top_n,
                "picks": picks,
                "macro_summary": result.get("macro_summary"),
                "sector_rationale": result.get("sector_rationale"),
                "risk_factors": result.get("risk_factors", []),
                "reasoning": result.get("reasoning"),
                "total_candidates": total_candidates,
                "llm_model": result.get("llm_model"),
            }
        except Exception as e:
            logger.error(f"[Picker SSE] save failed: {e}")
            final = {"error": str(e)}

        yield f"data: {_fmt({'step': 'complete', 'status': 'done', 'result': final})}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/api/picker/history")
def get_picker_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    q = db.query(PickerRun)
    total = q.count()
    records = (
        q.order_by(PickerRun.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    items = []
    for r in records:
        items.append({
            "id": r.id,
            "created_at": r.created_at,
            "top_n": r.top_n,
            "top_picks": r.top_picks,
            "total_candidates": r.total_candidates,
            "macro_summary": r.macro_summary,
            "llm_model": r.llm_model,
            "batch_job_id": r.batch_job_id,
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/api/picker/{run_id}")
def get_picker_detail(run_id: int, db: Session = Depends(get_db)):
    record = db.query(PickerRun).filter(PickerRun.id == run_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Picker run not found")

    return {
        "id": record.id,
        "created_at": record.created_at,
        "top_n": record.top_n,
        "sectors": json.loads(record.sectors_json) if record.sectors_json else [],
        "picks": json.loads(record.picks_json) if record.picks_json else [],
        "macro_summary": record.macro_summary,
        "sector_rationale": record.sector_rationale,
        "risk_factors": json.loads(record.risk_factors_json) if record.risk_factors_json else [],
        "reasoning": record.reasoning,
        "macro_data": json.loads(record.macro_json) if record.macro_json else None,
        "sector_rankings": json.loads(record.sector_rankings_json) if record.sector_rankings_json else None,
        "screener_results": json.loads(record.screener_results_json) if record.screener_results_json else None,
        "top_picks": record.top_picks,
        "total_candidates": record.total_candidates,
        "llm_prompt": record.llm_prompt,
        "llm_response": record.llm_response,
        "llm_model": record.llm_model,
        "batch_job_id": record.batch_job_id,
    }


@router.put("/api/picker/{run_id}/batch")
def link_batch_job(run_id: int, batch_job_id: str = Query(...), db: Session = Depends(get_db)):
    """关联批量分析 job ID"""
    record = db.query(PickerRun).filter(PickerRun.id == run_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Picker run not found")
    record.batch_job_id = batch_job_id
    db.commit()
    return {"id": run_id, "batch_job_id": batch_job_id}
