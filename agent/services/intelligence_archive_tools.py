"""Agent-side archive query toolkit for Global Hunter."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from server.global_hunter_feedback import build_hunter_learning_feedback
from server.intelligence_archive import build_event_clusters, query_intelligence_messages, serialize_message
from server.models import GlobalHunterEvidenceCard, IntelligenceMessage


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _safe_json_loads(value: str | None, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except Exception:
        return default


def _compile_pattern(pattern: str) -> re.Pattern[str]:
    raw = _safe_text(pattern)
    if not raw:
        raw = ".*"
    try:
        return re.compile(raw, re.IGNORECASE)
    except re.error:
        return re.compile(re.escape(raw), re.IGNORECASE)


def _truncate(text: str, limit: int = 180) -> str:
    value = _safe_text(text)
    if len(value) <= limit:
        return value
    return value[: limit - 3].rstrip() + "..."


def _build_excerpt(text: str, match: re.Match[str], *, context_chars: int = 70) -> str:
    start = max(0, match.start() - context_chars)
    end = min(len(text), match.end() + context_chars)
    excerpt = text[start:end]
    if start > 0:
        excerpt = "..." + excerpt
    if end < len(text):
        excerpt += "..."
    return excerpt.replace("\n", " ").strip()


def _now_utc_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _serialize_evidence_card(row: GlobalHunterEvidenceCard) -> dict[str, Any]:
    payload = _safe_json_loads(row.payload_json, {})
    return {
        "id": row.id,
        "category": row.category,
        "title": row.title,
        "claim": row.claim,
        "direction": row.direction,
        "strength": row.strength,
        "confidence": row.confidence,
        "importance_score": row.importance_score,
        "why_it_matters": row.why_it_matters,
        "impacted_assets": _safe_json_loads(row.impacted_assets_json, []),
        "invalidation_hint": row.invalidation_hint,
        "source_message_ids": _safe_json_loads(row.source_message_ids_json, []),
        "payload": payload,
        "event_type": payload.get("event_type"),
        "asset_scope": payload.get("asset_scope") or [],
        "regime_tags": payload.get("regime_tags") or [],
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _dedupe_by_id(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[Any] = set()
    output: list[dict[str, Any]] = []
    for item in items:
        item_id = item.get("id")
        if item_id in seen:
            continue
        seen.add(item_id)
        output.append(item)
    return output


def glob_archive_titles(
    db: Session,
    *,
    pattern: str,
    lookback_hours: int = 96,
    categories: list[str] | None = None,
    source_names: list[str] | None = None,
    source_types: list[str] | None = None,
    limit: int = 12,
) -> list[dict[str, Any]]:
    regex = _compile_pattern(pattern)
    rows = query_intelligence_messages(
        db,
        lookback_hours=lookback_hours,
        categories=categories,
        source_names=source_names,
        source_types=source_types,
        limit=max(limit * 8, 60),
    )

    results: list[dict[str, Any]] = []
    for row in rows:
        title = _safe_text(row.title)
        if not title or not regex.search(title):
            continue
        results.append(
            {
                "id": row.id,
                "title": title,
                "category": row.category,
                "source_name": row.source_name,
                "source_type": row.source_type,
                "published_at": row.published_at.isoformat() if row.published_at else None,
                "importance_score": row.importance_score,
            }
        )
        if len(results) >= limit:
            break
    return results


def grep_archive_messages(
    db: Session,
    *,
    pattern: str,
    lookback_hours: int = 96,
    categories: list[str] | None = None,
    source_names: list[str] | None = None,
    source_types: list[str] | None = None,
    limit: int = 12,
    context_chars: int = 70,
) -> list[dict[str, Any]]:
    regex = _compile_pattern(pattern)
    rows = query_intelligence_messages(
        db,
        lookback_hours=lookback_hours,
        categories=categories,
        source_names=source_names,
        source_types=source_types,
        limit=max(limit * 10, 80),
    )

    results: list[dict[str, Any]] = []
    for row in rows:
        search_text = "\n".join(
            part for part in [_safe_text(row.title), _safe_text(row.summary), _safe_text(row.content)] if part
        )
        if not search_text:
            continue
        match = regex.search(search_text)
        if not match:
            continue
        results.append(
            {
                "id": row.id,
                "title": _safe_text(row.title) or _truncate(_safe_text(row.summary), 80) or "无标题消息",
                "matched_text": _build_excerpt(search_text, match, context_chars=context_chars),
                "category": row.category,
                "source_name": row.source_name,
                "source_type": row.source_type,
                "published_at": row.published_at.isoformat() if row.published_at else None,
                "importance_score": row.importance_score,
            }
        )
        if len(results) >= limit:
            break
    return results


def read_archive_message(db: Session, message_id: int) -> dict[str, Any] | None:
    row = db.query(IntelligenceMessage).filter(IntelligenceMessage.id == int(message_id)).first()
    if row is None:
        return None
    return serialize_message(row)


def query_evidence_cards(
    db: Session,
    *,
    lookback_hours: int = 120,
    keyword: str | None = None,
    categories: list[str] | None = None,
    impacted_assets: list[str] | None = None,
    limit: int = 12,
) -> list[dict[str, Any]]:
    cutoff = _now_utc_naive() - timedelta(hours=max(1, int(lookback_hours)))
    stmt = db.query(GlobalHunterEvidenceCard).filter(GlobalHunterEvidenceCard.created_at >= cutoff)

    if categories:
        stmt = stmt.filter(GlobalHunterEvidenceCard.category.in_(categories))
    if keyword:
        pattern = f"%{keyword}%"
        stmt = stmt.filter(
            or_(
                GlobalHunterEvidenceCard.title.ilike(pattern),
                GlobalHunterEvidenceCard.claim.ilike(pattern),
                GlobalHunterEvidenceCard.why_it_matters.ilike(pattern),
                GlobalHunterEvidenceCard.impacted_assets_json.ilike(pattern),
            )
        )
    if impacted_assets:
        asset_filters = [GlobalHunterEvidenceCard.impacted_assets_json.ilike(f"%{asset}%") for asset in impacted_assets if _safe_text(asset)]
        if asset_filters:
            stmt = stmt.filter(or_(*asset_filters))

    rows = (
        stmt.order_by(
            desc(GlobalHunterEvidenceCard.importance_score),
            desc(GlobalHunterEvidenceCard.confidence),
            desc(GlobalHunterEvidenceCard.created_at),
            desc(GlobalHunterEvidenceCard.id),
        )
        .limit(max(1, int(limit)))
        .all()
    )
    return [_serialize_evidence_card(row) for row in rows]


def read_evidence_card(db: Session, evidence_id: int) -> dict[str, Any] | None:
    row = db.query(GlobalHunterEvidenceCard).filter(GlobalHunterEvidenceCard.id == int(evidence_id)).first()
    if row is None:
        return None
    return _serialize_evidence_card(row)


def _build_seed_terms(objective: str, plan: dict[str, Any] | None) -> list[str]:
    seeds: list[str] = []
    for item in (plan or {}).get("watch_dimensions") or []:
        value = _safe_text(item)
        if value and value not in seeds:
            seeds.append(value)
    for item in (plan or {}).get("focus_markets") or []:
        value = _safe_text(item)
        if value and value not in seeds:
            seeds.append(value)

    objective_text = _safe_text(objective)
    for token in re.split(r"[，,。；;、/\s]+", objective_text):
        token = _safe_text(token)
        if len(token) < 2:
            continue
        if token not in seeds:
            seeds.append(token)
        if len(seeds) >= 10:
            break
    return seeds[:10]


def build_archive_research_brief(
    db: Session,
    *,
    objective: str,
    plan: dict[str, Any] | None,
    lookback_hours: int = 120,
    max_items: int = 5,
) -> dict[str, Any]:
    search_queries = (plan or {}).get("search_queries") or {}
    seed_terms = _build_seed_terms(objective, plan)
    learning_feedback = build_hunter_learning_feedback(
        db,
        lookback_days=max(30, int((lookback_hours + 23) // 24)),
        min_samples=2,
        max_items=max_items,
    )
    category_weights = learning_feedback.get("category_weights") or {}
    source_weights = learning_feedback.get("source_weights") or {}
    event_type_weights = learning_feedback.get("event_type_weights") or {}

    category_hits: list[dict[str, Any]] = []
    for category, query_text in list(search_queries.items())[:6]:
        rows = query_intelligence_messages(
            db,
            lookback_hours=lookback_hours,
            categories=[str(category)],
            limit=2,
        )
        if not rows:
            continue
        category_hits.append(
            {
                "category": str(category),
                "query": _safe_text(query_text),
                "learned_weight": category_weights.get(str(category), 1.0),
                "items": [
                    {
                        "id": row.id,
                        "title": _safe_text(row.title) or "无标题消息",
                        "summary": _truncate(_safe_text(row.summary) or _safe_text(row.content), 160),
                        "source_name": row.source_name,
                    }
                    for row in rows[:2]
                ],
            }
        )

    title_hits: list[dict[str, Any]] = []
    content_hits: list[dict[str, Any]] = []
    evidence_hits: list[dict[str, Any]] = []
    for term in seed_terms[:5]:
        title_hits.extend(
            glob_archive_titles(
                db,
                pattern=term,
                lookback_hours=lookback_hours,
                limit=2,
            )
        )
        content_hits.extend(
            grep_archive_messages(
                db,
                pattern=term,
                lookback_hours=lookback_hours,
                limit=2,
            )
        )
        evidence_hits.extend(
            query_evidence_cards(
                db,
                lookback_hours=lookback_hours,
                keyword=term,
                limit=2,
            )
        )

    category_hits.sort(
        key=lambda item: (
            float(item.get("learned_weight") or 1.0),
            len(item.get("items") or []),
            item.get("category") or "",
        ),
        reverse=True,
    )
    title_hits = _dedupe_by_id(title_hits)
    title_hits.sort(
        key=lambda item: (
            float(source_weights.get(_safe_text(item.get("source_name")), 1.0)),
            float(item.get("importance_score") or 0),
            int(item.get("id") or 0),
        ),
        reverse=True,
    )
    title_hits = title_hits[:max_items]

    content_hits = _dedupe_by_id(content_hits)
    content_hits.sort(
        key=lambda item: (
            float(source_weights.get(_safe_text(item.get("source_name")), 1.0)),
            float(item.get("importance_score") or 0),
            int(item.get("id") or 0),
        ),
        reverse=True,
    )
    content_hits = content_hits[:max_items]
    evidence_hits = _dedupe_by_id(evidence_hits)
    evidence_hits.sort(
        key=lambda item: (
            float(event_type_weights.get(_safe_text(item.get("event_type")), 1.0)),
            float(category_weights.get(_safe_text(item.get("category")), 1.0)),
            float(item.get("importance_score") or 0),
            float(item.get("confidence") or 0),
            int(item.get("id") or 0),
        ),
        reverse=True,
    )
    evidence_hits = evidence_hits[:max_items]

    title_reads = [read_archive_message(db, item["id"]) for item in title_hits[:3]]
    title_reads = [item for item in title_reads if item]
    title_reads.sort(
        key=lambda item: (
            float(source_weights.get(_safe_text(item.get("source_name")), 1.0)),
            float(item.get("importance_score") or 0),
            int(item.get("id") or 0),
        ),
        reverse=True,
    )
    evidence_reads = [read_evidence_card(db, item["id"]) for item in evidence_hits[:3]]
    evidence_reads = [item for item in evidence_reads if item]
    cluster_candidate_ids = []
    for bucket in category_hits:
        cluster_candidate_ids.extend([item.get("id") for item in bucket.get("items") or []])
    cluster_candidate_ids.extend([item.get("id") for item in title_hits])
    cluster_candidate_ids.extend([item.get("id") for item in content_hits])
    dedup_cluster_ids: list[int] = []
    seen_cluster_ids: set[int] = set()
    for item_id in cluster_candidate_ids:
        if not item_id or item_id in seen_cluster_ids:
            continue
        seen_cluster_ids.add(int(item_id))
        dedup_cluster_ids.append(int(item_id))
    cluster_messages = [read_archive_message(db, item_id) for item_id in dedup_cluster_ids[:20]]
    cluster_messages = [item for item in cluster_messages if item]
    event_clusters = build_event_clusters(cluster_messages, max_clusters=max_items)

    lines = [
        "【Archive Toolkit 检索结果】",
        f"检索窗口: 最近 {lookback_hours} 小时",
        f"种子词: {', '.join(seed_terms[:6]) if seed_terms else '无'}",
        "",
        "1. 查询桶回查",
    ]

    if category_hits:
        for bucket in category_hits[:max_items]:
            sample = bucket["items"][0]
            lines.append(
                f"- {bucket['category']}: {len(bucket['items'])} 条 | {_truncate(sample['title'], 72)} | {_truncate(sample['summary'], 96)}"
            )
    else:
        lines.append("- 无直接查询桶命中")

    lines.extend(["", "2. 标题命中"])
    if title_reads:
        for idx, item in enumerate(title_reads, start=1):
            lines.append(
                f"{idx}) [{item.get('source_name')}/{item.get('category')}] {_truncate(item.get('title') or '无标题消息', 78)}"
            )
    else:
        lines.append("- 无标题命中")

    lines.extend(["", "3. 内容命中"])
    if content_hits:
        for idx, item in enumerate(content_hits[:max_items], start=1):
            lines.append(
                f"{idx}) [{item.get('source_name')}/{item.get('category')}] {_truncate(item.get('matched_text') or '', 140)}"
            )
    else:
        lines.append("- 无内容命中")

    lines.extend(["", "4. 证据卡命中"])
    if evidence_reads:
        for idx, item in enumerate(evidence_reads, start=1):
            lines.append(
                f"{idx}) [{item.get('direction')}/{item.get('category')}] {_truncate(item.get('title') or '未命名证据', 72)}"
            )
            lines.append(f"   主张: {_truncate(item.get('claim') or '', 128)}")
    else:
        lines.append("- 无证据卡命中")

    lines.extend(["", "5. 事件簇摘要"])
    if event_clusters:
        for idx, item in enumerate(event_clusters[:3], start=1):
            lines.append(
                f"{idx}) [{item.get('category')}] {_truncate(item.get('title') or '未命名事件', 76)}"
            )
            lines.append(
                f"   {item.get('message_count', 0)} 条消息 / {item.get('source_count', 0)} 个来源 | 关键词: {', '.join(item.get('sample_terms') or []) or '无'}"
            )
    else:
        lines.append("- 暂无可归并的事件簇")

    lines.extend(["", "6. 历史验证反馈"])
    top_categories = learning_feedback.get("top_categories") or []
    top_sources = learning_feedback.get("top_sources") or []
    top_event_types = learning_feedback.get("top_event_types") or []
    if top_categories:
        lines.append(
            "- 高命中证据类别: "
            + " / ".join(
                f"{item.get('name')}({item.get('avg_validation_score')}分/{item.get('sample_count')}样本)"
                for item in top_categories[:3]
            )
        )
    else:
        lines.append("- 高命中证据类别: 暂无足够样本")
    if top_sources:
        lines.append(
            "- 高命中消息源: "
            + " / ".join(
                f"{item.get('name')}({item.get('avg_validation_score')}分/{item.get('sample_count')}样本)"
                for item in top_sources[:3]
            )
        )
    else:
        lines.append("- 高命中消息源: 暂无足够样本")
    if top_event_types:
        lines.append(
            "- 高命中事件类型: "
            + " / ".join(
                f"{item.get('name')}({item.get('avg_validation_score')}分/{item.get('sample_count')}样本)"
                for item in top_event_types[:3]
            )
        )
    else:
        lines.append("- 高命中事件类型: 暂无足够样本")

    return {
        "seed_terms": seed_terms,
        "category_hits": category_hits,
        "title_hits": title_hits,
        "content_hits": content_hits,
        "evidence_hits": evidence_hits,
        "event_clusters": event_clusters,
        "learning_feedback": learning_feedback,
        "prompt_text": "\n".join(lines),
        "summary": {
            "seed_term_count": len(seed_terms),
            "category_hit_count": len(category_hits),
            "title_hit_count": len(title_hits),
            "content_hit_count": len(content_hits),
            "evidence_hit_count": len(evidence_hits),
            "event_cluster_count": len(event_clusters),
            "feedback_category_count": len(top_categories),
            "feedback_source_count": len(top_sources),
            "feedback_event_type_count": len(top_event_types),
        },
    }
