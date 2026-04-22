#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sqlalchemy import desc

from server.database import SessionLocal
from server.global_hunter_backfill import (
    backfill_hunter_run_archive,
    build_archive_input_from_run,
    get_hunter_archive_counts,
    run_has_backfillable_snapshot,
)
from server.models import GlobalHunterRun


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill archive data for historical Global Hunter runs.")
    parser.add_argument("--run-id", type=int, help="只回填指定 run_id")
    parser.add_argument("--limit", type=int, default=50, help="批量模式最多处理多少条 run，默认 50")
    parser.add_argument("--force", action="store_true", help="即使已有 archive 也重新执行一次回填")
    parser.add_argument("--dry-run", action="store_true", help="只展示候选 run 和预估输入，不落库")
    parser.add_argument(
        "--statuses",
        default="completed,running,error",
        help="批量模式筛选状态，逗号分隔，默认 completed,running,error",
    )
    return parser.parse_args()


def _status_filter_values(raw: str) -> list[str]:
    values: list[str] = []
    for part in str(raw or "").replace(";", ",").split(","):
        value = str(part).strip()
        if value and value not in values:
            values.append(value)
    return values


def _iter_runs(db, args: argparse.Namespace) -> list[GlobalHunterRun]:
    if args.run_id:
        run = db.query(GlobalHunterRun).filter(GlobalHunterRun.id == int(args.run_id)).first()
        return [run] if run else []

    statuses = _status_filter_values(args.statuses)
    stmt = db.query(GlobalHunterRun)
    if statuses:
        stmt = stmt.filter(GlobalHunterRun.status.in_(statuses))
    return (
        stmt.order_by(desc(GlobalHunterRun.created_at), desc(GlobalHunterRun.id))
        .limit(max(1, int(args.limit)))
        .all()
    )


def main() -> int:
    args = parse_args()
    db = SessionLocal()
    try:
        runs = _iter_runs(db, args)
        if not runs:
            print("没有找到可处理的 Global Hunter run。")
            return 0

        stats = {
            "total": 0,
            "candidate": 0,
            "backfilled": 0,
            "skipped_existing": 0,
            "skipped_empty_snapshot": 0,
            "errors": 0,
        }

        for run in runs:
            stats["total"] += 1
            before = get_hunter_archive_counts(db, run.id)
            has_snapshot = run_has_backfillable_snapshot(run)
            should_skip_existing = (before["message_count"] > 0 or before["evidence_count"] > 0) and not args.force

            if should_skip_existing:
                if args.dry_run:
                    stats["skipped_existing"] += 1
            elif not has_snapshot:
                if args.dry_run:
                    stats["skipped_empty_snapshot"] += 1
            else:
                stats["candidate"] += 1

            if args.dry_run:
                payload_stats = {}
                if has_snapshot:
                    payload_stats = build_archive_input_from_run(run).get("stats", {})
                print(
                    "[dry-run]",
                    {
                        "run_id": run.id,
                        "status": run.status,
                        "created_at": run.created_at.isoformat() if run.created_at else None,
                        "objective": (run.user_objective or "")[:80],
                        "before": before,
                        "has_snapshot": has_snapshot,
                        "would_skip_existing": should_skip_existing,
                        "input_stats": payload_stats,
                    },
                )
                continue

            try:
                result = backfill_hunter_run_archive(db, run, force=args.force)
                print(result)
                if result["status"] == "backfilled":
                    stats["backfilled"] += 1
                elif result["status"] == "skipped_existing":
                    stats["skipped_existing"] += 1
                elif result["status"] == "skipped_empty_snapshot":
                    stats["skipped_empty_snapshot"] += 1
            except Exception as exc:
                db.rollback()
                stats["errors"] += 1
                print(
                    "[error]",
                    {
                        "run_id": run.id,
                        "status": run.status,
                        "created_at": run.created_at.isoformat() if run.created_at else None,
                        "error": str(exc),
                    },
                )

        print("[summary]", stats)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
