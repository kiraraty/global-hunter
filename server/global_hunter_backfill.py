"""Compatibility helpers for backfilling archive data from historical Global Hunter runs."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from server.intelligence_archive import archive_hunter_intelligence
from server.models import GlobalHunterEvidenceCard, GlobalHunterRun, GlobalHunterRunMessageLink

_DEFAULT_QUERY_MAP = {
    "fed": "Latest Fed policy signals and interest rate path",
    "macro": "US CPI and GDP latest economic data outlook",
    "china": "中国最新货币与财政政策 股市监管",
    "sentiment_noise": "A股 最新散户情绪与博主讨论热点",
    "treasury": "Latest US Treasury issuance and liquidity signals",
    "geopolitical": "latest geopolitical risks market impact",
    "special_regime": "latest tariff sanctions trade war policy signals",
    "trump": "latest Trump tariff trade policy market impact",
}


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _safe_json_loads(value: str | None, default):
    if not value:
        return default
    try:
        import json

        return json.loads(value)
    except Exception:
        return default


def _float_or_zero(value: Any) -> float:
    try:
        return float(value)
    except Exception:
        return 0.0


def _dedupe_strings(values: list[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = _safe_text(value)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        ordered.append(normalized)
    return ordered


def _build_search_queries(plan: dict[str, Any], macro: dict[str, Any]) -> dict[str, str]:
    raw_queries = plan.get("search_queries") if isinstance(plan, dict) else {}
    queries = dict(raw_queries) if isinstance(raw_queries, dict) else {}
    keys = _dedupe_strings(list(queries.keys()) + list((macro or {}).keys()))
    output: dict[str, str] = {}
    for key in keys:
        query = _safe_text(queries.get(key))
        if not query:
            query = _DEFAULT_QUERY_MAP.get(key, key.replace("_", " "))
        output[key] = query
    return output


def _build_macro_bundle(
    plan: dict[str, Any],
    macro: dict[str, Any],
    *,
    fetched_at: str | None,
) -> dict[str, dict[str, Any]]:
    bundle: dict[str, dict[str, Any]] = {}
    queries = _build_search_queries(plan, macro)
    for key, query in queries.items():
        answer = _safe_text((macro or {}).get(key))
        if not answer:
            continue
        bundle[key] = {
            "provider": "tavily",
            "query": query,
            "answer": answer,
            "results": [],
            "freshness": "week",
            "fetched_at": fetched_at,
            "backfilled": True,
            "backfill_source": "run_snapshot",
        }
    return bundle


def _build_sector_news_cache(hk_etfs: list[dict[str, Any]], cn_etfs: list[dict[str, Any]]) -> dict[str, str]:
    cache: dict[str, str] = {}
    for item in (hk_etfs or []) + (cn_etfs or []):
        if not isinstance(item, dict):
            continue
        sector = _safe_text(item.get("sector"))
        news = _safe_text(item.get("sector_news"))
        if not sector or not news:
            continue
        if len(news) > len(_safe_text(cache.get(sector))):
            cache[sector] = news
    return cache


def _build_top_movers(hk_etfs: list[dict[str, Any]], cn_etfs: list[dict[str, Any]], *, limit: int = 3) -> list[tuple[str, dict[str, Any]]]:
    unique_sectors: dict[str, dict[str, Any]] = {}
    for item in (hk_etfs or []) + (cn_etfs or []):
        if not isinstance(item, dict):
            continue
        sector = _safe_text(item.get("sector"))
        us_symbol = _safe_text(item.get("us_lead"))
        change = _float_or_zero(item.get("us_change"))
        if not sector:
            continue
        current = unique_sectors.get(sector)
        if current is None or abs(change) > abs(_float_or_zero(current.get("change"))):
            unique_sectors[sector] = {"us": us_symbol, "change": change}
    ordered = sorted(unique_sectors.items(), key=lambda entry: abs(_float_or_zero(entry[1].get("change"))), reverse=True)
    return ordered[: max(1, int(limit))]


def _build_sector_news_bundle_cache(
    sector_news_cache: dict[str, str],
    top_movers: list[tuple[str, dict[str, Any]]],
    *,
    fetched_at: str | None,
) -> dict[str, dict[str, Any]]:
    output: dict[str, dict[str, Any]] = {}
    for sector_name, meta in top_movers:
        answer = _safe_text((sector_news_cache or {}).get(sector_name))
        if not answer:
            continue
        us_symbol = _safe_text((meta or {}).get("us"))
        output[sector_name] = {
            "provider": "tavily",
            "query": f"{sector_name} {us_symbol} sector performance outlook past week".strip(),
            "answer": answer,
            "results": [],
            "freshness": "week",
            "fetched_at": fetched_at,
            "backfilled": True,
            "backfill_source": "run_snapshot",
        }
    return output


def _infer_focus_markets(
    plan: dict[str, Any],
    hk_etfs: list[dict[str, Any]],
    cn_etfs: list[dict[str, Any]],
    drivers: dict[str, Any],
) -> list[str]:
    raw = plan.get("focus_markets") if isinstance(plan, dict) else []
    if isinstance(raw, list) and raw:
        return [str(item) for item in raw]
    markets: list[str] = []
    if hk_etfs:
        markets.append("港股")
    if cn_etfs:
        markets.append("A股")
    if drivers:
        markets.extend(["美股", "利率", "外汇", "商品"])
    return _dedupe_strings(markets) or ["美股", "A股", "港股"]


def run_has_backfillable_snapshot(run: GlobalHunterRun) -> bool:
    return any(
        [
            _safe_text(run.market_report),
            _safe_text(run.drivers_json),
            _safe_text(run.macro_json),
            _safe_text(run.telegraphs_json),
            _safe_text(run.alert_chains_json),
            _safe_text(run.hk_etfs_json),
            _safe_text(run.cn_etfs_json),
        ]
    )


def get_hunter_archive_counts(db: Session, run_id: int) -> dict[str, int]:
    message_count = (
        db.query(GlobalHunterRunMessageLink)
        .filter(GlobalHunterRunMessageLink.run_id == int(run_id))
        .count()
    )
    evidence_count = (
        db.query(GlobalHunterEvidenceCard)
        .filter(GlobalHunterEvidenceCard.run_id == int(run_id))
        .count()
    )
    return {
        "message_count": int(message_count),
        "evidence_count": int(evidence_count),
    }


def build_archive_input_from_run(run: GlobalHunterRun) -> dict[str, Any]:
    plan = _safe_json_loads(run.planner_json, {})
    drivers = _safe_json_loads(run.drivers_json, {})
    macro = _safe_json_loads(run.macro_json, {})
    telegraphs = _safe_json_loads(run.telegraphs_json, [])
    alert_chains = _safe_json_loads(run.alert_chains_json, [])
    hk_etfs = _safe_json_loads(run.hk_etfs_json, [])
    cn_etfs = _safe_json_loads(run.cn_etfs_json, [])
    fetched_at = run.created_at.isoformat() if run.created_at else None

    sector_news_cache = _build_sector_news_cache(hk_etfs, cn_etfs)
    top_movers = _build_top_movers(hk_etfs, cn_etfs, limit=3)
    macro_bundle = _build_macro_bundle(plan, macro, fetched_at=fetched_at)
    sector_news_bundle_cache = _build_sector_news_bundle_cache(
        sector_news_cache,
        top_movers,
        fetched_at=fetched_at,
    )

    normalized_plan = dict(plan or {})
    normalized_plan["focus_markets"] = _infer_focus_markets(normalized_plan, hk_etfs, cn_etfs, drivers)
    normalized_plan["search_queries"] = _build_search_queries(normalized_plan, macro)

    return {
        "objective": _safe_text(run.user_objective) or "历史 Global Hunter 回填",
        "plan": normalized_plan,
        "data": {
            "market_report": _safe_text(run.market_report),
            "drivers": drivers,
            "macro": macro,
            "macro_bundle": macro_bundle,
            "telegraphs": telegraphs,
            "alert_chains": alert_chains,
            "hk_etfs": hk_etfs,
            "cn_etfs": cn_etfs,
            "all_etfs": (hk_etfs or []) + (cn_etfs or []),
            "top_movers": top_movers,
            "sector_news_cache": sector_news_cache,
            "sector_news_bundle_cache": sector_news_bundle_cache,
            "archive_usage": {
                "backfilled": True,
                "backfill_source": "run_snapshot",
            },
        },
        "stats": {
            "macro_bundle_count": len(macro_bundle),
            "telegraph_count": len(telegraphs),
            "alert_count": len(alert_chains),
            "sector_news_count": len(sector_news_cache),
            "top_mover_count": len(top_movers),
        },
    }


def backfill_hunter_run_archive(
    db: Session,
    run: GlobalHunterRun,
    *,
    force: bool = False,
) -> dict[str, Any]:
    before = get_hunter_archive_counts(db, run.id)
    if not force and (before["message_count"] > 0 or before["evidence_count"] > 0):
        return {
            "status": "skipped_existing",
            "run_id": run.id,
            "before": before,
        }
    if not run_has_backfillable_snapshot(run):
        return {
            "status": "skipped_empty_snapshot",
            "run_id": run.id,
            "before": before,
        }

    payload = build_archive_input_from_run(run)
    archive_summary = archive_hunter_intelligence(
        db,
        run_id=run.id,
        objective=payload["objective"],
        plan=payload["plan"],
        data=payload["data"],
    )
    after = get_hunter_archive_counts(db, run.id)
    return {
        "status": "backfilled",
        "run_id": run.id,
        "before": before,
        "after": after,
        "input_stats": payload["stats"],
        "archive_summary": archive_summary,
    }
