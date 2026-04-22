from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.database import SessionLocal
from server.global_hunter_thesis import thesis_spec_for_run
from server.models import GlobalHunterRun


def _safe_json_loads(value: str | None, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except Exception:
        return default


def main() -> None:
    db = SessionLocal()
    try:
        rows = db.query(GlobalHunterRun).order_by(GlobalHunterRun.id.asc()).all()
        updated = 0
        skipped = 0
        for row in rows:
            existing = _safe_json_loads(row.thesis_spec_json, {})
            if isinstance(existing, dict) and any(existing.values()):
                skipped += 1
                continue
            row.thesis_spec_json = json.dumps(thesis_spec_for_run(row), ensure_ascii=False)
            updated += 1
        db.commit()
        print(json.dumps({"updated": updated, "skipped": skipped, "total": len(rows)}, ensure_ascii=False))
    finally:
        db.close()


if __name__ == "__main__":
    main()
