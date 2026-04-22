"""Background collector coordinator for pluggable intelligence sources."""
from __future__ import annotations

import logging
import threading
from server.database import SessionLocal
from server.intelligence_archive import (
    cleanup_old_intelligence_messages,
    upsert_intelligence_messages,
)
from server.intelligence_sources import SourceContext, build_intelligence_sources
from server.intelligence_sources.base import env_bool, env_int

logger = logging.getLogger(__name__)


class IntelligenceCollectorService:
    def __init__(self):
        self.enabled = env_bool("INTEL_ARCHIVE_COLLECTOR_ENABLED", True)
        self.interval_seconds = env_int("INTEL_ARCHIVE_COLLECTOR_INTERVAL_SECONDS", 600, minimum=60)
        self.retention_days = env_int("INTEL_ARCHIVE_RETENTION_DAYS", 14, minimum=1)
        self.cls_limit = env_int("INTEL_ARCHIVE_CLS_LIMIT", 30, minimum=5)
        self._context = SourceContext(
            interval_seconds=self.interval_seconds,
            cls_limit=self.cls_limit,
            rss_timeout_seconds=env_int(
                ["INTEL_SOURCE_RSS_TIMEOUT_SECONDS", "INTEL_ARCHIVE_RSS_TIMEOUT_SECONDS"],
                15,
                minimum=5,
            ),
        )
        self._sources = build_intelligence_sources()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        if not self.enabled:
            logger.info("[IntelCollector] disabled")
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="intel-collector", daemon=True)
            self._thread.start()
            source_descriptions = [source.describe() for source in self._sources]
            logger.info(
                "[IntelCollector] started interval=%ss retention=%sd sources=%s",
                self.interval_seconds,
                self.retention_days,
                source_descriptions,
            )
            if not self._sources:
                logger.warning("[IntelCollector] no enabled sources configured; collector will only run retention cleanup")

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            thread = self._thread
            self._thread = None
        if thread and thread.is_alive():
            thread.join(timeout=5)
        logger.info("[IntelCollector] stopped")

    def _run_loop(self) -> None:
        self.collect_once()
        while not self._stop_event.wait(self.interval_seconds):
            self.collect_once()

    def collect_once(self) -> None:
        db = SessionLocal()
        try:
            inserted_total = 0
            touched_total = 0
            source_stats: list[dict[str, object]] = []

            for source in self._sources:
                try:
                    fetch_result = source.collect(db, self._context)
                    if fetch_result.messages:
                        result = upsert_intelligence_messages(db, fetch_result.messages, commit=True)
                    else:
                        result = {"inserted_count": 0, "touched_count": 0}
                    inserted_total += int(result["inserted_count"])
                    touched_total += int(result["touched_count"])
                    source_stats.append(
                        {
                            "source": source.key,
                            "messages": len(fetch_result.messages),
                            "inserted": int(result["inserted_count"]),
                            "touched": int(result["touched_count"]),
                            **fetch_result.stats,
                        }
                    )
                except Exception as exc:
                    db.rollback()
                    logger.exception("[IntelCollector] source failed source=%s error=%s", source.key, exc)

            cleanup = cleanup_old_intelligence_messages(db, retention_days=self.retention_days)
            logger.info(
                "[IntelCollector] cycle done inserted=%s touched=%s deleted=%s sources=%s",
                inserted_total,
                touched_total,
                cleanup["deleted_messages"],
                source_stats,
            )
        except Exception as exc:
            db.rollback()
            logger.exception("[IntelCollector] cycle failed: %s", exc)
        finally:
            db.close()
