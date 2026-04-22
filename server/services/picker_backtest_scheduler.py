"""Background service for automatic picker run backtesting."""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timedelta

from sqlalchemy import desc

from server.database import SessionLocal
from server.services.picker_backtest_service import PickerBacktestService
from server.models import PickerRun, PickerRunBacktest

logger = logging.getLogger(__name__)

_FALSE_VALUES = {"0", "false", "no", "off"}


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() not in _FALSE_VALUES


def _env_int(name: str, default: int, *, minimum: int | None = None) -> int:
    value = os.getenv(name)
    try:
        parsed = int(value) if value is not None else int(default)
    except Exception:
        parsed = int(default)
    if minimum is not None:
        parsed = max(minimum, parsed)
    return parsed


def _load_horizons() -> list[int]:
    raw = (os.getenv("PICKER_AUTO_BACKTEST_HORIZONS_DAYS") or "5,10,30").strip()
    horizons: list[int] = []
    seen: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        try:
            value = int(part.strip())
        except Exception:
            continue
        if value <= 0 or value in seen:
            continue
        seen.add(value)
        horizons.append(value)
    return horizons or [5, 10, 30]


class PickerBacktestScheduler:
    """
    后台定时回测调度器。

    每隔 interval_seconds 检查所有 pending 的 PickerRun，
    对已到期的 run（T + horizon_days 后的交易日）触发回测。
    """
    def __init__(self):
        self.enabled = _env_bool("PICKER_AUTO_BACKTEST_ENABLED", True)
        self.interval_seconds = _env_int("PICKER_AUTO_BACKTEST_INTERVAL_SECONDS", 3600, minimum=300)
        self.lookback_days = _env_int("PICKER_AUTO_BACKTEST_LOOKBACK_DAYS", 60, minimum=7)
        self.max_runs_per_cycle = _env_int("PICKER_AUTO_BACKTEST_MAX_RUNS_PER_CYCLE", 20, minimum=1)
        self.horizons = _load_horizons()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        if not self.enabled:
            logger.info("[PickerBacktestScheduler] disabled")
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="picker-backtest-scheduler",
                daemon=True,
            )
            self._thread.start()
            logger.info(
                "[PickerBacktestScheduler] started interval=%ss lookback=%sd horizons=%s max_runs=%s",
                self.interval_seconds,
                self.lookback_days,
                self.horizons,
                self.max_runs_per_cycle,
            )

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            thread = self._thread
            self._thread = None
        if thread and thread.is_alive():
            thread.join(timeout=5)
        logger.info("[PickerBacktestScheduler] stopped")

    def _run_loop(self) -> None:
        self._evaluate_once()
        while not self._stop_event.wait(self.interval_seconds):
            self._evaluate_once()

    def _evaluate_once(self) -> dict:
        db = SessionLocal()
        try:
            now = datetime.now()
            lookback_cutoff = now - timedelta(days=self.lookback_days)

            # 查找所有 pending 状态且未到回测期的 runs
            runs = (
                db.query(PickerRun)
                .filter(PickerRun.backtest_status.in_(["pending", "failed"]))
                .filter(PickerRun.created_at >= lookback_cutoff)
                .order_by(desc(PickerRun.created_at))
                .limit(self.max_runs_per_cycle)
                .all()
            )

            evaluated = 0
            skipped_mature_not_due = 0
            errors = []

            for run in runs:
                created_at = run.created_at or now

                for horizon in self.horizons:
                    mature_date = created_at.date() + timedelta(days=horizon)
                    # 未到成熟日，跳过
                    if now.date() < mature_date:
                        skipped_mature_not_due += 1
                        continue

                    # 检查是否已有成功的回测记录
                    existing = (
                        db.query(PickerRunBacktest)
                        .filter(
                            PickerRunBacktest.picker_run_id == run.id,
                            PickerRunBacktest.eval_horizon_days == horizon,
                            PickerRunBacktest.eval_status == "completed",
                        )
                        .first()
                    )
                    if existing:
                        # 已完成则更新主表状态
                        if run.backtest_status != "evaluated":
                            run.backtest_status = "evaluated"
                            run.backtest_horizon_days = horizon
                            run.backtest_mean_return_pct = existing.mean_return_pct
                            run.backtest_win_rate = existing.win_rate
                            run.backtest_max_gain_pct = existing.max_gain_pct
                            run.backtest_max_loss_pct = existing.max_loss_pct
                            run.backtest_evaluated_at = existing.evaluated_at
                        continue

                    try:
                        svc = PickerBacktestService()
                        svc.evaluate_run(run.id, horizon_days=horizon)
                        evaluated += 1
                    except Exception as exc:
                        logger.warning(
                            "[PickerBacktestScheduler] evaluate_run %s horizon=%s failed: %s",
                            run.id, horizon, exc,
                        )
                        errors.append({"run_id": run.id, "horizon": horizon, "error": str(exc)})

                # 每处理完一个 run，提交一次
                try:
                    db.commit()
                except Exception:
                    db.rollback()

            stats = {
                "runs_checked": len(runs),
                "evaluated": evaluated,
                "skipped_mature_not_due": skipped_mature_not_due,
                "errors": errors[:10],
            }
            if evaluated > 0 or errors:
                logger.info("[PickerBacktestScheduler] cycle done: %s", stats)
            return stats
        finally:
            db.close()
