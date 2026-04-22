"""Background service for automatic post-hoc validation of Global Hunter runs."""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timedelta

from sqlalchemy import desc

from server.database import SessionLocal
from server.global_hunter_review import evaluate_hunter_run
from server.intelligence_archive import cleanup_old_intelligence_messages
from server.models import GlobalHunterRun, GlobalHunterRunEvaluation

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
    raw = (os.getenv("GLOBAL_HUNTER_AUTO_REVIEW_HORIZONS_DAYS") or "7,14,30").strip()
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
    return horizons or [7, 14, 30]


class GlobalHunterReviewService:
    def __init__(self):
        self.enabled = _env_bool("GLOBAL_HUNTER_AUTO_REVIEW_ENABLED", True)
        self.interval_seconds = _env_int("GLOBAL_HUNTER_AUTO_REVIEW_INTERVAL_SECONDS", 1800, minimum=300)
        self.lookback_days = _env_int("GLOBAL_HUNTER_AUTO_REVIEW_LOOKBACK_DAYS", 120, minimum=7)
        self.max_runs_per_cycle = _env_int("GLOBAL_HUNTER_AUTO_REVIEW_MAX_RUNS_PER_CYCLE", 30, minimum=1)
        self.max_evaluations_per_cycle = _env_int("GLOBAL_HUNTER_AUTO_REVIEW_MAX_EVALUATIONS_PER_CYCLE", 24, minimum=1)
        self.horizons = _load_horizons()
        self.retry_error_rows = _env_bool("GLOBAL_HUNTER_AUTO_REVIEW_RETRY_ERRORS", True)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        if not self.enabled:
            logger.info("[HunterAutoReview] disabled")
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="hunter-auto-review", daemon=True)
            self._thread.start()
            logger.info(
                "[HunterAutoReview] started interval=%ss lookback=%sd horizons=%s max_runs=%s max_evals=%s retry_errors=%s",
                self.interval_seconds,
                self.lookback_days,
                self.horizons,
                self.max_runs_per_cycle,
                self.max_evaluations_per_cycle,
                self.retry_error_rows,
            )

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            thread = self._thread
            self._thread = None
        if thread and thread.is_alive():
            thread.join(timeout=5)
        logger.info("[HunterAutoReview] stopped")

    def _run_loop(self) -> None:
        self.review_once()
        while not self._stop_event.wait(self.interval_seconds):
            self.review_once()

    def review_once(self) -> dict[str, object]:
        db = SessionLocal()
        try:
            now = datetime.now()
            lookback_cutoff = now - timedelta(days=self.lookback_days)
            runs = (
                db.query(GlobalHunterRun)
                .filter(GlobalHunterRun.status == "completed")
                .filter(GlobalHunterRun.created_at >= lookback_cutoff)
                .order_by(desc(GlobalHunterRun.created_at), desc(GlobalHunterRun.id))
                .limit(self.max_runs_per_cycle)
                .all()
            )

            stats: dict[str, object] = {
                "run_count": len(runs),
                "evaluated_count": 0,
                "completed_count": 0,
                "pending_count": 0,
                "skipped_completed": 0,
                "skipped_immature": 0,
                "skipped_error": 0,
                "errors": [],
            }

            for run in runs:
                created_at = run.created_at or now
                for horizon in self.horizons:
                    if int(stats["evaluated_count"]) >= self.max_evaluations_per_cycle:
                        break

                    mature_time = created_at + timedelta(days=horizon)
                    existing = (
                        db.query(GlobalHunterRunEvaluation)
                        .filter(
                            GlobalHunterRunEvaluation.run_id == run.id,
                            GlobalHunterRunEvaluation.eval_horizon_days == horizon,
                        )
                        .order_by(desc(GlobalHunterRunEvaluation.id))
                        .first()
                    )

                    if existing is not None and existing.status == "completed":
                        stats["skipped_completed"] = int(stats["skipped_completed"]) + 1
                        continue
                    if existing is not None and existing.status == "error" and not self.retry_error_rows:
                        stats["skipped_error"] = int(stats["skipped_error"]) + 1
                        continue
                    if now < mature_time:
                        stats["skipped_immature"] = int(stats["skipped_immature"]) + 1
                        continue

                    try:
                        result = evaluate_hunter_run(
                            db,
                            run_id=run.id,
                            horizon_days=horizon,
                            force=False,
                        )
                    except Exception as exc:
                        db.rollback()
                        logger.exception(
                            "[HunterAutoReview] evaluation failed run_id=%s horizon=%s error=%s",
                            run.id,
                            horizon,
                            exc,
                        )
                        errors = list(stats["errors"])
                        errors.append({"run_id": run.id, "horizon": horizon, "error": str(exc)})
                        stats["errors"] = errors[:10]
                        continue

                    stats["evaluated_count"] = int(stats["evaluated_count"]) + 1
                    if result.get("status") == "completed":
                        stats["completed_count"] = int(stats["completed_count"]) + 1
                    elif result.get("status") == "pending_window":
                        stats["pending_count"] = int(stats["pending_count"]) + 1

                if int(stats["evaluated_count"]) >= self.max_evaluations_per_cycle:
                    break

            # 每轮结束后清理过期消息，防止表无限膨胀
            try:
                cleanup_result = cleanup_old_intelligence_messages(db, retention_days=14)
                if cleanup_result.get("deleted_count", 0) > 0:
                    logger.info("[HunterAutoReview] cleanup: %s", cleanup_result)
            except Exception as exc:
                logger.warning("[HunterAutoReview] cleanup failed: %s", exc)

            logger.info("[HunterAutoReview] cycle done stats=%s", stats)
            return stats
        finally:
            db.close()
