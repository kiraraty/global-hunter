"""Picker Evaluation API — 回测结果查询 + 历史表现统计"""
import json
import logging
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import desc, func

from server.database import get_db
from server.models import PickerRun, PickerRunBacktest, PickerRunMetric, EnsembleDecisionLog

logger = logging.getLogger(__name__)
router = APIRouter()


# ── GET /api/picker/evaluation/history ──────────────────────────

@router.get("/api/picker/evaluation/history")
def get_evaluation_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    horizon_days: int = Query(5, ge=1, le=30, description="回测周期（天）"),
    db: Session = Depends(get_db),
):
    """
    返回历史 Picker Run 的回测表现概览。

    包含：胜率、平均收益、LLM 过滤命中率、alpha vs 纯量化。
    """
    # 先查已完成回测的 run
    subq = (
        db.query(PickerRunBacktest.picker_run_id)
        .filter(
            PickerRunBacktest.eval_status == "completed",
            PickerRunBacktest.eval_horizon_days == horizon_days,
        )
        .distinct()
        .subquery()
    )

    total = (
        db.query(PickerRun)
        .join(subq, PickerRun.id == subq.c.picker_run_id)
        .count()
    )

    records = (
        db.query(PickerRun)
        .join(subq, PickerRun.id == subq.c.picker_run_id)
        .order_by(PickerRun.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    # 聚合统计
    stats = _compute_aggregate_stats(db, horizon_days)

    # 逐条明细
    items = []
    for r in records:
        backtest = (
            db.query(PickerRunBacktest)
            .filter(
                PickerRunBacktest.picker_run_id == r.id,
                PickerRunBacktest.eval_horizon_days == horizon_days,
            )
            .first()
        )
        metric = (
            db.query(PickerRunMetric)
            .filter(PickerRunMetric.picker_run_id == r.id)
            .first()
        )

        items.append({
            "run_id": r.id,
            "created_at": r.created_at,
            "top_picks": r.top_picks,
            "top_n": r.top_n,
            "total_candidates": r.total_candidates,
            "llm_model": r.llm_model,
            # 回测结果
            "mean_return_pct": backtest.mean_return_pct if backtest else None,
            "win_rate": backtest.win_rate if backtest else None,
            "alpha_vs_quant": backtest.alpha_from_llm_filter if backtest else None,
            # LLM 过滤命中率
            "llm_filter_hit_rate": metric.llm_filter_hit_rate if metric else None,
            "quant_pass_count": metric.quant_pass_count if metric else None,
            "llm_pass_count": metric.llm_pass_count if metric else None,
            # Benchmark
            "benchmark_ticker": backtest.benchmark_ticker if backtest else None,
            "benchmark_return_pct": backtest.benchmark_return_pct if backtest else None,
        })

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "horizon_days": horizon_days,
        "aggregate": stats,
    }


def _compute_aggregate_stats(db: Session, horizon_days: int) -> dict:
    """计算全局聚合统计"""
    rows = (
        db.query(PickerRunBacktest)
        .filter(
            PickerRunBacktest.eval_status == "completed",
            PickerRunBacktest.eval_horizon_days == horizon_days,
        )
        .all()
    )

    if not rows:
        return {
            "total_evaluated_runs": 0,
            "avg_win_rate": None,
            "avg_return_pct": None,
            "avg_alpha": None,
        }

    completed = [r for r in rows if r.eval_status == "completed"]
    n = len(completed)

    win_rates = [r.win_rate for r in completed if r.win_rate is not None]
    returns = [r.mean_return_pct for r in completed if r.mean_return_pct is not None]
    alphas = [r.alpha_from_llm_filter for r in completed if r.alpha_from_llm_filter is not None]

    return {
        "total_evaluated_runs": n,
        "avg_win_rate": round(sum(win_rates) / len(win_rates), 4) if win_rates else None,
        "avg_return_pct": round(sum(returns) / len(returns), 2) if returns else None,
        "avg_alpha": round(sum(alphas) / len(alphas), 2) if alphas else None,
    }


# ── GET /api/picker/evaluation/{run_id} ─────────────────────────

@router.get("/api/picker/evaluation/{run_id}")
def get_evaluation_detail(
    run_id: int,
    horizon_days: int = Query(5, ge=1, le=30),
    db: Session = Depends(get_db),
):
    """返回单次 Picker Run 的详细评估"""
    run = db.query(PickerRun).filter(PickerRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="PickerRun not found")

    backtest = (
        db.query(PickerRunBacktest)
        .filter(
            PickerRunBacktest.picker_run_id == run_id,
            PickerRunBacktest.eval_horizon_days == horizon_days,
        )
        .first()
    )

    metric = (
        db.query(PickerRunMetric)
        .filter(PickerRunMetric.picker_run_id == run_id)
        .first()
    )

    ensemble = (
        db.query(EnsembleDecisionLog)
        .filter(EnsembleDecisionLog.picker_run_id == run_id)
        .first()
    )

    # 解析 JSON 字段
    picks = json.loads(run.picks_json) if run.picks_json else []
    entry_prices = json.loads(run.entry_prices_json) if run.entry_prices_json else {}
    symbol_returns = (
        json.loads(backtest.symbol_returns_json)
        if backtest and backtest.symbol_returns_json
        else []
    )
    quant_candidates = (
        json.loads(ensemble.quant_candidates_json)
        if ensemble and ensemble.quant_candidates_json
        else []
    )
    llm_passed = (
        json.loads(ensemble.llm_filter_passed_json)
        if ensemble and ensemble.llm_filter_passed_json
        else []
    )
    llm_rejected = (
        json.loads(ensemble.llm_filter_rejected_json)
        if ensemble and ensemble.llm_filter_rejected_json
        else []
    )
    macro_raw = (
        json.loads(ensemble.macro_raw_json)
        if ensemble and ensemble.macro_raw_json
        else {}
    )

    return {
        "run_id": run_id,
        "created_at": run.created_at,
        "top_n": run.top_n,
        "llm_model": run.llm_model,
        # 决策链路
        "eval_status": backtest.eval_status if backtest else "pending",
        "eval_horizon_days": horizon_days,
        "macro_bias": ensemble.macro_bias if ensemble else None,
        "macro_raw": macro_raw,
        # 量化候选
        "quant_candidates_count": len(quant_candidates),
        "llm_filter_hit_rate": metric.llm_filter_hit_rate if metric else None,
        "quant_pass_count": metric.quant_pass_count if metric else None,
        "llm_pass_count": metric.llm_pass_count if metric else None,
        # LLM 过滤明细
        "llm_filter_passed": llm_passed,
        "llm_filter_rejected": llm_rejected,
        # 最终选股
        "picks": picks,
        "entry_prices": entry_prices,
        # 回测结果
        "symbol_returns": symbol_returns,
        "mean_return_pct": backtest.mean_return_pct if backtest else None,
        "win_rate": backtest.win_rate if backtest else None,
        "max_gain_pct": backtest.max_gain_pct if backtest else None,
        "max_loss_pct": backtest.max_loss_pct if backtest else None,
        "alpha_vs_quant": backtest.alpha_from_llm_filter if backtest else None,
        "benchmark_ticker": backtest.benchmark_ticker if backtest else None,
        "benchmark_return_pct": backtest.benchmark_return_pct if backtest else None,
        "evaluated_at": backtest.evaluated_at if backtest else None,
        # 原始 prompt / response（方便排查）
        "llm_filter_prompt": ensemble.llm_filter_prompt if ensemble else None,
        "llm_filter_response": ensemble.llm_filter_response if ensemble else None,
    }


# ── POST /api/picker/evaluation/{run_id}/trigger ────────────────

@router.post("/api/picker/evaluation/{run_id}/trigger")
def trigger_evaluation(
    run_id: int,
    horizon_days: int = Query(5, ge=1, le=30),
    db: Session = Depends(get_db),
):
    """手动触发某个 run 的回测评估（异步，实际计算由后台 worker 负责）"""
    from server.services.picker_backtest_service import PickerBacktestService

    run = db.query(PickerRun).filter(PickerRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="PickerRun not found")

    # 创建/更新 PickerRunBacktest 记录
    backtest = (
        db.query(PickerRunBacktest)
        .filter(
            PickerRunBacktest.picker_run_id == run_id,
            PickerRunBacktest.eval_horizon_days == horizon_days,
        )
        .first()
    )

    if backtest:
        backtest.eval_status = "pending"
        backtest.error_message = None
    else:
        backtest = PickerRunBacktest(
            picker_run_id=run_id,
            eval_horizon_days=horizon_days,
            eval_status="pending",
        )
        db.add(backtest)

    db.commit()
    db.refresh(backtest)

    # 触发后台评估（避免阻塞）
    from concurrent.futures import ThreadPoolExecutor
    executor = ThreadPoolExecutor(max_workers=1)

    def _run_eval():
        try:
            svc = PickerBacktestService()
            svc.evaluate_run(run_id, horizon_days=horizon_days)
        except Exception as e:
            logger.error(f"[Backtest] evaluation failed for run {run_id}: {e}")

    executor.submit(_run_eval)

    return {"run_id": run_id, "backtest_id": backtest.id, "status": "triggered"}
