"""Learning-style feedback summaries derived from post-hoc evaluations."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta
import json
from typing import Any

from sqlalchemy.orm import Session

from server.models import (
    GlobalHunterEvidenceCard,
    GlobalHunterRunEvaluation,
    GlobalHunterRunMessageLink,
    IntelligenceMessage,
)


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _score_or_none(value: Any) -> float | None:
    try:
        score = float(value)
    except Exception:
        return None
    return score


def _safe_json_loads(value: str | None, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except Exception:
        return default


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 4)


def _temporal_decay(evaluated_at: datetime | None, *, half_life_days: float = 60.0) -> float:
    """越新的评估权重越高。半衰期 60 天，180 天前的评估衰减到 ~12.5%。"""
    if evaluated_at is None:
        return 0.5
    age_days = max(0.0, (datetime.now() - evaluated_at).total_seconds() / 86400.0)
    return max(0.1, math.exp(-0.693 * age_days / half_life_days))


def _normalize_weight(avg_score: float | None, sample_count: int, *, penalty: float = 0.0) -> float:
    if avg_score is None:
        return 1.0
    quality = max(0.0, min(1.0, avg_score / 100.0))
    sample_bonus = min(0.18, max(0, sample_count - 1) * 0.03)
    return round(max(0.5, 0.7 + quality * 0.6 + sample_bonus - penalty), 3)


def _average(values: list[float], default: float = 1.0) -> float:
    numbers = [float(value) for value in values if value is not None]
    if not numbers:
        return default
    return round(sum(numbers) / len(numbers), 4)


def _serialize_feedback_item(name: str, scores: list[float], run_ids: set[int]) -> dict[str, Any]:
    avg_score = _mean(scores)
    return {
        "name": name,
        "sample_count": len(scores),
        "run_count": len(run_ids),
        "avg_validation_score": avg_score,
        "weight": _normalize_weight(avg_score, len(scores)),
    }


def summarize_learning_rank(
    feedback: dict[str, Any] | None,
    *,
    category: str | None = None,
    event_type: str | None = None,
    sources: list[str] | None = None,
) -> dict[str, Any]:
    category_weights = (feedback or {}).get("category_weights") or {}
    source_weights = (feedback or {}).get("source_weights") or {}
    event_type_weights = (feedback or {}).get("event_type_weights") or {}

    category_key = _safe_text(category)
    event_type_key = _safe_text(event_type)
    normalized_sources = [value for value in [ _safe_text(item) for item in (sources or []) ] if value]

    category_weight = float(category_weights.get(category_key, 1.0))
    event_type_weight = float(event_type_weights.get(event_type_key, 1.0))
    source_component = _average([float(source_weights.get(source, 1.0)) for source in normalized_sources], default=1.0)
    rank_score = round(event_type_weight * 0.45 + category_weight * 0.35 + source_component * 0.20, 4)

    if rank_score >= 1.18:
        rank_label = "高命中偏置"
    elif rank_score >= 1.05:
        rank_label = "轻度加权"
    elif rank_score <= 0.9:
        rank_label = "低命中降权"
    else:
        rank_label = "中性权重"

    summary = (
        f"事件 {event_type_key or '未标注'} x{event_type_weight:.2f} | "
        f"类别 {category_key or '未分类'} x{category_weight:.2f} | "
        f"来源 x{source_component:.2f}"
    )
    return {
        "feedback_rank_score": rank_score,
        "feedback_rank_label": rank_label,
        "feedback_weight_breakdown": {
            "event_type_weight": round(event_type_weight, 4),
            "category_weight": round(category_weight, 4),
            "source_weight": round(source_component, 4),
        },
        "feedback_summary": summary,
    }


def build_hunter_learning_feedback(
    db: Session,
    *,
    lookback_days: int = 180,
    min_samples: int = 2,
    horizons: list[int] | None = None,
    max_items: int = 6,
) -> dict[str, Any]:
    cutoff = datetime.now() - timedelta(days=max(1, int(lookback_days)))
    stmt = (
        db.query(GlobalHunterRunEvaluation)
        .filter(GlobalHunterRunEvaluation.status == "completed")
        .filter(
            (GlobalHunterRunEvaluation.evaluated_at.is_(None))
            | (GlobalHunterRunEvaluation.evaluated_at >= cutoff)
        )
        .order_by(GlobalHunterRunEvaluation.evaluated_at.desc(), GlobalHunterRunEvaluation.id.desc())
    )
    if horizons:
        normalized_horizons = [max(1, int(item)) for item in horizons]
        stmt = stmt.filter(GlobalHunterRunEvaluation.eval_horizon_days.in_(normalized_horizons))

    evaluation_rows = stmt.all()
    if not evaluation_rows:
        return {
            "summary": {
                "evaluation_count": 0,
                "category_count": 0,
                "source_count": 0,
                "event_type_count": 0,
                "lookback_days": lookback_days,
            },
            "top_categories": [],
            "bottom_categories": [],
            "top_sources": [],
            "top_event_types": [],
            "category_weights": {},
            "source_weights": {},
            "event_type_weights": {},
        }

    run_ids = sorted({row.run_id for row in evaluation_rows if row.run_id is not None})

    # 提取每个 run 的 critic verdict 和 source_tier 占比，用于 verdict-aware 惩罚
    run_critic_meta: dict[int, dict[str, Any]] = {}
    for row in evaluation_rows:
        if row.run_id is None:
            continue
        payload = _safe_json_loads(row.payload_json, {})
        critic = payload.get("critic") or {}
        thesis = payload.get("thesis_assessment") or {}
        tier_breakdown = {
            item["name"]: item["count"]
            for item in (critic.get("source_tier_breakdown") or [])
            if isinstance(item, dict) and "name" in item
        }
        total_cards = sum(tier_breakdown.values()) or 1
        run_critic_meta[int(row.run_id)] = {
            "verdict": _safe_text(thesis.get("verdict")),
            "ai_search_ratio": tier_breakdown.get("ai_search", 0) / total_cards,
            "weak_patterns": critic.get("weak_patterns") or [],
        }

    evidence_rows = (
        db.query(GlobalHunterEvidenceCard)
        .filter(GlobalHunterEvidenceCard.run_id.in_(run_ids))
        .all()
    )
    message_rows = (
        db.query(GlobalHunterRunMessageLink.run_id, IntelligenceMessage.source_name)
        .join(IntelligenceMessage, IntelligenceMessage.id == GlobalHunterRunMessageLink.message_id)
        .filter(GlobalHunterRunMessageLink.run_id.in_(run_ids))
        .all()
    )

    evidence_by_run: dict[int, set[str]] = defaultdict(set)
    for row in evidence_rows:
        category = _safe_text(row.category)
        if row.run_id is not None and category:
            evidence_by_run[int(row.run_id)].add(category)

    sources_by_run: dict[int, set[str]] = defaultdict(set)
    for run_id, source_name in message_rows:
        source = _safe_text(source_name)
        if run_id is not None and source:
            sources_by_run[int(run_id)].add(source)

    category_scores: dict[str, list[float]] = defaultdict(list)
    category_runs: dict[str, set[int]] = defaultdict(set)
    source_scores: dict[str, list[float]] = defaultdict(list)
    source_runs: dict[str, set[int]] = defaultdict(set)
    event_type_scores: dict[str, list[float]] = defaultdict(list)
    event_type_runs: dict[str, set[int]] = defaultdict(set)
    # verdict-aware 惩罚累计：contradicted run 里高 AI ratio 的 source 累计惩罚
    source_verdict_penalties: dict[str, list[float]] = defaultdict(list)

    for row in evaluation_rows:
        score = _score_or_none(row.validation_score)
        if score is None:
            continue
        run_id = int(row.run_id)
        meta = run_critic_meta.get(run_id, {})
        # 时间衰减：近期评估贡献更大
        decay = _temporal_decay(row.evaluated_at)
        weighted_score = score * decay
        for category in evidence_by_run.get(run_id, set()):
            category_scores[category].append(weighted_score)
            category_runs[category].add(run_id)
        for source in sources_by_run.get(run_id, set()):
            source_scores[source].append(weighted_score)
            source_runs[source].add(run_id)
            # contradicted + 高 AI ratio → 对该 source 追加惩罚
            if meta.get("verdict") == "contradicted" and meta.get("ai_search_ratio", 0) > 0.35:
                source_verdict_penalties[source].append(meta["ai_search_ratio"] * 0.15)
    event_types_by_run: dict[int, set[str]] = defaultdict(set)
    for row in evidence_rows:
        payload = _safe_json_loads(row.payload_json, {})
        event_type = _safe_text(payload.get("event_type"))
        if row.run_id is None or not event_type:
            continue
        event_types_by_run[int(row.run_id)].add(event_type)

    evaluation_scores_by_run: dict[int, list[float]] = defaultdict(list)
    for row in evaluation_rows:
        score = _score_or_none(row.validation_score)
        if score is None:
            continue
        decay = _temporal_decay(row.evaluated_at)
        evaluation_scores_by_run[int(row.run_id)].append(score * decay)

    for run_id, event_types in event_types_by_run.items():
        matching_scores = evaluation_scores_by_run.get(run_id, [])
        for event_type in event_types:
            for score in matching_scores:
                event_type_scores[event_type].append(score)
                event_type_runs[event_type].add(run_id)

    category_items = [
        _serialize_feedback_item(name, scores, category_runs[name])
        for name, scores in category_scores.items()
        if len(scores) >= max(1, int(min_samples))
    ]
    category_items.sort(
        key=lambda item: (
            item.get("avg_validation_score") or 0,
            item.get("sample_count") or 0,
            item.get("name") or "",
        ),
        reverse=True,
    )

    source_items = []
    for name, scores in source_scores.items():
        if len(scores) < max(1, int(min_samples)):
            continue
        penalty = _mean(source_verdict_penalties.get(name, [])) or 0.0
        item = _serialize_feedback_item(name, scores, source_runs[name])
        if penalty > 0:
            item["weight"] = _normalize_weight(
                _mean(scores), len(scores), penalty=penalty,
            )
            item["verdict_penalty"] = round(penalty, 4)
        source_items.append(item)
    source_items.sort(
        key=lambda item: (
            item.get("avg_validation_score") or 0,
            item.get("sample_count") or 0,
            item.get("name") or "",
        ),
        reverse=True,
    )

    top_categories = category_items[:max_items]
    bottom_categories = list(reversed(category_items[-max_items:])) if category_items else []
    top_sources = source_items[:max_items]
    event_type_items = [
        _serialize_feedback_item(name, scores, event_type_runs[name])
        for name, scores in event_type_scores.items()
        if len(scores) >= max(1, int(min_samples))
    ]
    event_type_items.sort(
        key=lambda item: (
            item.get("avg_validation_score") or 0,
            item.get("sample_count") or 0,
            item.get("name") or "",
        ),
        reverse=True,
    )
    top_event_types = event_type_items[:max_items]

    return {
        "summary": {
            "evaluation_count": len(evaluation_rows),
            "category_count": len(category_items),
            "source_count": len(source_items),
            "event_type_count": len(event_type_items),
            "lookback_days": lookback_days,
        },
        "top_categories": top_categories,
        "bottom_categories": bottom_categories,
        "top_sources": top_sources,
        "top_event_types": top_event_types,
        "category_weights": {item["name"]: item["weight"] for item in category_items},
        "source_weights": {item["name"]: item["weight"] for item in source_items},
        "event_type_weights": {item["name"]: item["weight"] for item in event_type_items},
    }
