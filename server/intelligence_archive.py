"""Persistence helpers for Global Hunter intelligence archives."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc
from sqlalchemy.orm import Session

from server.global_hunter_feedback import build_hunter_learning_feedback, summarize_learning_rank
from server.models import (
    GlobalHunterEvidenceCard,
    GlobalHunterRunMessageLink,
    IntelligenceMessage,
    now_bjt,
)

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+/_-]{1,}|[\u4e00-\u9fff]{2,}")
_EN_STOPWORDS = {
    "latest", "today", "week", "weeks", "month", "months", "market", "markets", "policy", "signals", "signal",
    "official", "officials", "report", "reports", "news", "outlook", "update", "updates", "analysis", "statement",
    "search", "result", "results", "summary", "live", "breaking", "says", "said", "will", "with", "from", "that",
    "into", "after", "amid", "more", "over", "under", "about", "latest", "federal", "reserve", "the", "and", "for",
    "are", "was", "were", "has", "have", "had", "its", "their", "this", "those", "these", "as", "on", "off",
}
_ZH_STOPWORDS = {
    "最新", "今日", "本周", "上周", "市场", "政策", "信号", "消息", "资讯", "报道", "分析", "摘要", "新闻", "结果",
    "快讯", "表示", "指出", "发布", "更新", "有关", "进行", "影响", "相关", "继续", "可能", "以及",
}
_SUMMARY_SOURCE_TYPES = {"tavily_answer", "firecrawl_search_summary"}
_EVENT_TYPE_KEYWORDS = {
    "liquidity": ("liquidity", "funding", "流动性", "资金面", "缩表", "扩表", "回购", "repo", "qt", "qe"),
    "rates": ("rate", "rates", "yield", "yields", "利率", "收益率", "美债", "国债", "加息", "降息"),
    "inflation": ("inflation", "cpi", "ppi", "pce", "通胀", "物价", "滞胀"),
    "growth": ("gdp", "payroll", "就业", "增长", "经济", "消费", "pmi", "nonfarm", "retail sales"),
    "policy": ("fed", "fomc", "央行", "政策", "财政", "stimulus", "support", "监管", "国常会", "证监会", "pbc"),
    "geopolitics": ("war", "conflict", "tariff", "sanction", "地缘", "冲突", "制裁", "关税", "贸易战"),
    "currency": ("fx", "dollar", "usd", "rmb", "cny", "cnh", "yen", "汇率", "人民币", "美元", "日元"),
    "commodity": ("oil", "crude", "gold", "gas", "commodity", "原油", "黄金", "大宗商品"),
    "credit": ("credit", "default", "spread", "bank", "银行", "违约", "信用", "利差"),
    "sentiment": ("sentiment", "risk appetite", "vix", "情绪", "风险偏好", "波动率"),
    "rotation": ("sector", "rotation", "板块", "轮动", "风格", "成长", "价值"),
}
_ASSET_SCOPE_KEYWORDS = {
    "us_equity": ("spx", "spy", "qqq", "nasdaq", "标普", "纳指", "美股", "us equities", "s&p"),
    "china_equity": ("a股", "沪深", "上证", "深证", "科创", "创业板", "中证"),
    "hk_equity": ("港股", "恒生", "恒指", "恒科", "hsi", "hang seng"),
    "crypto": ("btc", "bitcoin", "eth", "crypto", "加密", "数字货币"),
    "rates": ("yield", "利率", "收益率", "美债", "债券", "国债", "rates"),
    "fx": ("fx", "usd", "dollar", "rmb", "cny", "cnh", "yen", "eur", "汇率", "美元", "人民币", "日元", "欧元"),
    "gold": ("gold", "黄金", "gld"),
    "oil": ("oil", "原油", "uso", "crude"),
    "commodity": ("commodity", "大宗商品", "铜", "煤", "能源"),
    "etf": ("etf", "基金"),
}
_REGIME_TAG_KEYWORDS = {
    "risk_on": ("risk-on", "risk on", "回暖", "反弹", "宽松", "support", "stimulus", "beta", "成长占优"),
    "risk_off": ("risk-off", "risk off", "避险", "防御", "回撤", "压力", "承压", "波动放大"),
    "liquidity_crunch": ("liquidity crunch", "tight liquidity", "资金紧", "流动性收缩", "美元走强", "funding stress"),
    "policy_put": ("policy put", "政策托底", "稳增长", "supportive policy", "stimulus", "政策支持"),
    "inflation_shock": ("inflation shock", "通胀冲击", "油价飙升", "商品上涨", "再通胀"),
    "inflation_repricing": ("repricing", "重新定价", "higher for longer", "长端收益率上行", "利率重估"),
}
_CATEGORY_DEFAULT_EVENT_TYPES = {
    "telegraph": "policy",
    "macro_query": "macro",
    "chain_alert": "rotation",
    "sector_mover": "rotation",
    "market_driver": "sentiment",
    "event_cluster": "macro",
}
_EVENT_TYPE_DEFAULT_ASSET_SCOPE = {
    "liquidity": ["rates", "fx"],
    "rates": ["rates", "us_equity"],
    "inflation": ["commodity", "rates"],
    "growth": ["us_equity", "china_equity"],
    "policy": ["us_equity", "china_equity", "hk_equity"],
    "geopolitics": ["commodity", "fx"],
    "currency": ["fx"],
    "commodity": ["commodity", "gold", "oil"],
    "credit": ["rates", "us_equity"],
    "sentiment": ["us_equity", "etf"],
    "rotation": ["etf", "us_equity", "china_equity", "hk_equity"],
}
_OFFICIAL_SOURCE_KEYWORDS = ("fed", "bls", "ecb", "treasury", "pbc", "gov", "mof", "statistics", "bureau")
_PRIMARY_MEDIA_KEYWORDS = ("cls", "cnbc", "reuters", "bloomberg", "wsj", "ft", "coindesk")
_SENTENCE_SPLIT_RE = re.compile(r"[。；;!?！？\n]+")


def _json_text(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _truncate(text: str, limit: int = 280) -> str:
    raw = _safe_text(text)
    if len(raw) <= limit:
        return raw
    return raw[: limit - 3] + "..."


def _dedupe_strings(values: list[Any], *, limit: int = 6, min_len: int = 2) -> list[str]:
    rows: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _safe_text(value)
        if len(text) < min_len:
            continue
        key = re.sub(r"[\s,，:：。；;!！?？]+", "", text.lower())
        if key in seen:
            continue
        seen.add(key)
        rows.append(text)
        if len(rows) >= limit:
            break
    return rows


def _parse_datetime(value: Any) -> datetime | None:
    if value in (None, "", 0):
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc).replace(tzinfo=None)
        except Exception:
            return None

    text = str(value).strip()
    if not text:
        return None

    if text.isdigit():
        try:
            ts = int(text[:10]) if len(text) >= 10 else int(text)
            return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)
        except Exception:
            return None

    iso_candidate = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(iso_candidate)
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError:
        return None


def _hash_parts(*parts: Any) -> str:
    joined = "||".join(_safe_text(part) for part in parts if _safe_text(part))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def build_message_dedup_key(message: dict[str, Any]) -> str:
    return _hash_parts(
        message.get("source_type"),
        message.get("source_name"),
        message.get("category"),
        message.get("external_id"),
        message.get("url"),
        message.get("query_text"),
        message.get("title"),
        _truncate(message.get("content"), 400),
        message.get("published_at"),
    )


def build_evidence_dedup_key(run_id: int, card: dict[str, Any]) -> str:
    return _hash_parts(
        run_id,
        card.get("category"),
        card.get("title"),
        card.get("claim"),
        card.get("direction"),
    )


def _float_or_none(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except Exception:
        return None


def _normalize_cls_official_level(value: Any, default: int = 1) -> int:
    if value in (None, ""):
        return default
    try:
        return max(1, int(value))
    except Exception:
        pass

    label = _safe_text(value).upper()
    if not label:
        return default
    return {
        "S": 4,
        "A": 4,
        "B": 3,
        "C": 2,
        "D": 1,
    }.get(label, default)


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def _statement_has_fact_pattern(text: str) -> bool:
    raw = _safe_text(text)
    if not raw:
        return False
    fact_keywords = ("公告", "发布", "公布", "数据显示", "会议", "决议", "讲话", "表示", "同比", "环比", "bps", "基点")
    return any(keyword in raw for keyword in fact_keywords) or bool(re.search(r"\d", raw))


def _split_sentences(*texts: Any, limit: int = 8) -> list[str]:
    rows: list[str] = []
    for text in texts:
        raw = _safe_text(text)
        if not raw:
            continue
        for part in _SENTENCE_SPLIT_RE.split(raw):
            normalized = part.strip(" ,，:：")
            if normalized:
                rows.append(_truncate(normalized, 160))
            if len(rows) >= limit:
                return _dedupe_strings(rows, limit=limit)
    return _dedupe_strings(rows, limit=limit)


def _looks_like_interpretation_sentence(text: str) -> bool:
    raw = _safe_text(text).lower()
    if not raw:
        return False
    keywords = (
        "意味着", "说明", "反映", "表明", "暗示", "指向", "推升", "压制", "利好", "利空", "拖累",
        "可能", "预计", "需要关注", "risk", "support", "pressure", "imply", "suggest", "could",
    )
    return any(keyword in raw for keyword in keywords)


def _looks_like_sentiment_sentence(text: str) -> bool:
    raw = _safe_text(text).lower()
    if not raw:
        return False
    keywords = (
        "情绪", "风险偏好", "避险", "热度", "拥挤", "panic", "fear", "greed", "sentiment",
        "risk appetite", "positioning", "flow", "资金回流", "risk-on", "risk-off",
    )
    return any(keyword in raw for keyword in keywords)


def _extract_fact_points(*, title: str, claim: str, core_fact: str) -> list[str]:
    candidates = [core_fact]
    for sentence in _split_sentences(title, claim, limit=6):
        if _statement_has_fact_pattern(sentence) and not _looks_like_interpretation_sentence(sentence):
            candidates.append(sentence)
    return _dedupe_strings(candidates, limit=4)


def _extract_interpretation_points(*, claim: str, why_it_matters: str, market_interpretation: str) -> list[str]:
    candidates = [market_interpretation]
    for sentence in _split_sentences(why_it_matters, claim, limit=8):
        if _looks_like_interpretation_sentence(sentence):
            candidates.append(sentence)
    return _dedupe_strings(candidates, limit=4)


def _extract_sentiment_points(
    *,
    statement_type: str,
    event_type: str,
    direction: str,
    sentiment_snapshot: str | None,
    claim: str,
    why_it_matters: str,
) -> list[str]:
    candidates: list[str] = []
    if sentiment_snapshot:
        candidates.append(sentiment_snapshot)
    for sentence in _split_sentences(claim, why_it_matters, limit=8):
        if _looks_like_sentiment_sentence(sentence):
            candidates.append(sentence)
    if statement_type == "sentiment" or event_type == "sentiment":
        direction_text = {
            "bullish": "当前情绪倾向支持风险资产继续获得响应。",
            "bearish": "当前情绪偏谨慎，风险资产更容易承压。",
            "mixed": "当前情绪分歧明显，短线更容易反复拉扯。",
            "watch": "当前情绪仍处在观察区，尚未形成单边共识。",
        }.get(_safe_text(direction).lower())
        if direction_text:
            candidates.append(direction_text)
    return _dedupe_strings(candidates, limit=4)


def _derive_rumor_flags(*, statement_type: str, uncertainty_flags: list[str], title: str, claim: str) -> list[str]:
    rows: list[str] = []
    joined = f"{_safe_text(title)} {_safe_text(claim)}"
    if statement_type == "rumor":
        rows.append("当前卡片被识别为传闻型陈述，需要等待更高等级来源确认。")
    if "rumor_risk" in uncertainty_flags:
        rows.append("证据中存在传闻风险，不能直接当成确定事实。")
    if any(token in joined for token in ("传闻", "据传", "未经证实")):
        rows.append("原文含有未证实措辞，建议降低权重并继续交叉验证。")
    return _dedupe_strings(rows, limit=3)


def _freshness_score_from_datetime(value: Any) -> float:
    dt = _parse_datetime(value)
    if dt is None:
        return 0.55
    hours = max(0.0, (_now_utc_naive() - dt).total_seconds() / 3600.0)
    if hours <= 6:
        return 1.0
    # 指数衰减：从 6h 的 1.0 平滑衰减到 720h+ 的 0.36
    # score = 0.36 + 0.64 * exp(-0.0028 * (hours - 6))
    # 24h → ~0.96, 72h → ~0.87, 168h → ~0.73, 720h → ~0.48
    score = 0.36 + 0.64 * math.exp(-0.0028 * (hours - 6))
    return round(max(0.36, min(1.0, score)), 4)


def _infer_source_tier(
    *,
    category: str,
    payload: dict[str, Any],
    source_names: list[str],
) -> str:
    if category == "quantitative_signal":
        return _safe_text(payload.get("source_tier")) or "derived"
    if category in {"market_driver", "chain_alert", "sector_mover"}:
        return "derived"
    if category == "event_cluster" and len(source_names) >= 2:
        return "multi_source"

    source_type = _safe_text(payload.get("source_type") or payload.get("provider")).lower()
    source_name = _safe_text(payload.get("source_name") or payload.get("provider") or (source_names[0] if source_names else "")).lower()

    if source_type in {"tavily_answer", "firecrawl_search_summary"}:
        return "ai_search"
    if source_type in {"cls_telegraph"}:
        return "primary_media"
    if source_type in {"tavily_result", "firecrawl_search_result"}:
        return "secondary_media"
    if source_type in {"rss_feed"}:
        if any(keyword in source_name for keyword in _OFFICIAL_SOURCE_KEYWORDS):
            return "official"
        if any(keyword in source_name for keyword in _PRIMARY_MEDIA_KEYWORDS):
            return "primary_media"
        return "secondary_media"
    if any(keyword in source_name for keyword in _OFFICIAL_SOURCE_KEYWORDS):
        return "official"
    if any(keyword in source_name for keyword in _PRIMARY_MEDIA_KEYWORDS):
        return "primary_media"
    if source_name in {"tavily", "firecrawl"}:
        return "ai_search"
    return "secondary_media"


def _infer_statement_type(
    *,
    category: str,
    event_type: str,
    source_tier: str,
    title: str,
    claim: str,
    interpretation: str,
) -> str:
    joined = " ".join(item for item in [title, claim, interpretation] if _safe_text(item))
    lowered = joined.lower()
    if any(token in joined for token in ("传闻", "据传", "未经证实")) or "rumor" in lowered:
        return "rumor"
    if category == "quantitative_signal":
        return "fact"
    if category in {"market_driver", "chain_alert", "sector_mover"}:
        return "market_signal"
    if event_type == "sentiment" or any(token in joined for token in ("情绪", "热度", "risk appetite", "热议")):
        return "sentiment"
    if category == "macro_query":
        return "interpretation"
    if source_tier == "official" or _statement_has_fact_pattern(claim) or _statement_has_fact_pattern(title):
        return "fact"
    return "interpretation"


def _derive_evidence_basis(
    *,
    category: str,
    statement_type: str,
    source_tier: str,
    cross_source_count: int,
) -> str:
    if category == "quantitative_signal":
        return "quantitative_computation"
    if category == "market_driver":
        return "price_action"
    if category == "chain_alert":
        return "causal_chain"
    if category == "event_cluster":
        return "multi_source_cluster" if cross_source_count >= 2 else "single_source_cluster"
    if source_tier == "official":
        return "official_release"
    if source_tier == "ai_search":
        return "ai_summary"
    if statement_type == "fact":
        return "media_report"
    return "analysis_summary"


def _derive_uncertainty_flags(
    *,
    category: str,
    statement_type: str,
    source_tier: str,
    evidence_basis: str,
    freshness_score: float,
    cross_source_count: int,
    source_names: list[str],
    payload: dict[str, Any],
) -> list[str]:
    flags: list[str] = []
    if source_tier == "ai_search":
        flags.append("ai_summary_only")
    if statement_type == "rumor":
        flags.append("rumor_risk")
    if freshness_score < 0.55:
        flags.append("stale_signal")
    if cross_source_count <= 1 and category == "event_cluster":
        flags.append("single_source_cluster")
    if category in {"market_driver", "chain_alert", "sector_mover"}:
        flags.append("derived_signal")
    if not source_names and category not in {"market_driver", "chain_alert"}:
        flags.append("no_direct_source_mapping")
    if evidence_basis in {"analysis_summary", "ai_summary"} and statement_type == "interpretation":
        flags.append("interpretation_bias")
    if not any(_parse_datetime(payload.get(key)) for key in ("published_at", "latest_seen_at", "fetched_at", "ctime")):
        flags.append("no_timestamp")
    return list(dict.fromkeys(flags))


def _derive_sentiment_snapshot(*, event_type: str, direction: str) -> str | None:
    direction_key = _safe_text(direction).lower()
    if event_type == "sentiment":
        return {
            "bullish": "情绪偏正面，风险资产更容易得到增量资金响应。",
            "bearish": "情绪偏谨慎，防御仓位和避险交易更占优。",
            "mixed": "情绪分歧较大，短线更容易来回反复。",
            "watch": "情绪尚未形成单边一致预期。",
        }.get(direction_key, "情绪处在观察区。")
    if direction_key == "bullish":
        return "市场对这条线索的第一反应偏正面。"
    if direction_key == "bearish":
        return "市场对这条线索的第一反应偏谨慎。"
    return None


def _derive_core_fact(title: str, claim: str, statement_type: str) -> str:
    base = _safe_text(claim) or _safe_text(title)
    if statement_type == "market_signal":
        return _truncate(base, 140)
    return _truncate(base, 180)


def _compute_credibility_score(
    *,
    source_tier: str,
    statement_type: str,
    evidence_basis: str,
    cross_source_count: int,
    freshness_score: float,
    uncertainty_flags: list[str],
    official_level: int = 1,
) -> float:
    _TIER_BASE = {
        "official": 0.93,
        "multi_source": 0.86,
        "primary_media": 0.8,
        "secondary_media": 0.68,
        "derived": 0.72,
        "ai_search": 0.56,
    }
    base = _TIER_BASE.get(source_tier, 0.45)
    if source_tier not in _TIER_BASE and "unrecognized_source_tier" not in uncertainty_flags:
        uncertainty_flags = [*uncertainty_flags, "unrecognized_source_tier"]
    if evidence_basis == "official_release":
        base += 0.04
    if evidence_basis == "multi_source_cluster":
        base += 0.05
    if evidence_basis == "quantitative_computation":
        base += 0.15
    base += min(0.12, max(0, cross_source_count - 1) * 0.04)
    base += max(0, official_level - 1) * 0.03
    if statement_type == "rumor":
        base -= 0.25
    if "ai_summary_only" in uncertainty_flags:
        base -= 0.05
    if "interpretation_bias" in uncertainty_flags:
        base -= 0.04
    if "stale_signal" in uncertainty_flags:
        base -= 0.05
    base = base * (0.9 + freshness_score * 0.1)
    return round(_clamp(base, 0.2, 0.98), 4)


def _finalize_evidence_schema(
    card: dict[str, Any],
    *,
    source_names: list[str] | None = None,
) -> dict[str, Any]:
    payload = card.get("payload") if isinstance(card.get("payload"), dict) else {}
    source_names = [value for value in [_safe_text(item) for item in (source_names or payload.get("source_names") or [])] if value]
    category = _safe_text(card.get("category"))
    title = _safe_text(card.get("title"))
    claim = _safe_text(card.get("claim"))
    why_it_matters = _safe_text(card.get("why_it_matters"))
    event_type = _safe_text(card.get("event_type") or payload.get("event_type"))
    direction = _safe_text(card.get("direction"))
    cross_source_count = max(
        len(source_names),
        int(payload.get("source_count") or 0),
        1 if source_names or card.get("source_message_ids") else 0,
    )
    source_tier = _infer_source_tier(category=category, payload=payload, source_names=source_names)
    statement_type = _infer_statement_type(
        category=category,
        event_type=event_type,
        source_tier=source_tier,
        title=title,
        claim=claim,
        interpretation=why_it_matters,
    )
    freshness_anchor = (
        payload.get("published_at")
        or payload.get("latest_seen_at")
        or payload.get("fetched_at")
        or payload.get("ctime")
        or card.get("created_at")
    )
    freshness_score = round(_freshness_score_from_datetime(freshness_anchor), 4)
    evidence_basis = _derive_evidence_basis(
        category=category,
        statement_type=statement_type,
        source_tier=source_tier,
        cross_source_count=cross_source_count,
    )
    uncertainty_flags = _derive_uncertainty_flags(
        category=category,
        statement_type=statement_type,
        source_tier=source_tier,
        evidence_basis=evidence_basis,
        freshness_score=freshness_score,
        cross_source_count=cross_source_count,
        source_names=source_names,
        payload=payload,
    )
    official_level = _normalize_cls_official_level(payload.get("official_level"), default=1)
    credibility_score = _compute_credibility_score(
        source_tier=source_tier,
        statement_type=statement_type,
        evidence_basis=evidence_basis,
        cross_source_count=cross_source_count,
        freshness_score=freshness_score,
        uncertainty_flags=uncertainty_flags,
        official_level=official_level,
    )
    core_fact = _derive_core_fact(title, claim, statement_type)
    market_interpretation = _truncate(why_it_matters or claim, 180)
    sentiment_snapshot = _derive_sentiment_snapshot(event_type=event_type, direction=direction)
    fact_points = _extract_fact_points(title=title, claim=claim, core_fact=core_fact)
    interpretation_points = _extract_interpretation_points(
        claim=claim,
        why_it_matters=why_it_matters,
        market_interpretation=market_interpretation,
    )
    sentiment_points = _extract_sentiment_points(
        statement_type=statement_type,
        event_type=event_type,
        direction=direction,
        sentiment_snapshot=sentiment_snapshot,
        claim=claim,
        why_it_matters=why_it_matters,
    )
    rumor_flags = _derive_rumor_flags(
        statement_type=statement_type,
        uncertainty_flags=uncertainty_flags,
        title=title,
        claim=claim,
    )

    payload.update(
        {
            "statement_type": statement_type,
            "source_tier": source_tier,
            "credibility_score": credibility_score,
            "freshness_score": freshness_score,
            "cross_source_count": cross_source_count,
            "evidence_basis": evidence_basis,
            "uncertainty_flags": uncertainty_flags,
            "core_fact": core_fact,
            "market_interpretation": market_interpretation,
            "sentiment_snapshot": sentiment_snapshot,
            "fact_points": fact_points,
            "interpretation_points": interpretation_points,
            "sentiment_points": sentiment_points,
            "rumor_flags": rumor_flags,
            "source_names": source_names,
            "evidence_schema_version": 2,
        }
    )
    card["payload"] = payload
    card["statement_type"] = statement_type
    card["source_tier"] = source_tier
    card["credibility_score"] = credibility_score
    card["freshness_score"] = freshness_score
    card["cross_source_count"] = cross_source_count
    card["evidence_basis"] = evidence_basis
    card["uncertainty_flags"] = uncertainty_flags
    card["core_fact"] = core_fact
    card["market_interpretation"] = market_interpretation
    card["sentiment_snapshot"] = sentiment_snapshot
    card["fact_points"] = fact_points
    card["interpretation_points"] = interpretation_points
    card["sentiment_points"] = sentiment_points
    card["rumor_flags"] = rumor_flags
    return card


def _infer_direction(text: str) -> str:
    raw = _safe_text(text)
    positive_keywords = ("宽松", "刺激", "回暖", "提振", "增长", "改善", "突破", "上调", "增持", "利好")
    negative_keywords = ("收紧", "风险", "下调", "制裁", "冲突", "调查", "处罚", "减持", "违约", "利空")

    positive_hits = sum(1 for keyword in positive_keywords if keyword in raw)
    negative_hits = sum(1 for keyword in negative_keywords if keyword in raw)

    if positive_hits and not negative_hits:
        return "bullish"
    if negative_hits and not positive_hits:
        return "bearish"
    if positive_hits and negative_hits:
        return "mixed"
    return "watch"


def _normalize_category_root(value: Any) -> str:
    raw = _safe_text(value)
    return raw.split(":", 1)[0] if raw else "uncategorized"


def _extract_event_terms(*texts: Any, limit: int = 8) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()
    for text in texts:
        raw = _safe_text(text)
        if not raw:
            continue
        for match in _TOKEN_RE.finditer(raw.lower()):
            token = match.group(0).strip().strip("-_/")
            if not token:
                continue
            if token in _EN_STOPWORDS or token in _ZH_STOPWORDS:
                continue
            if len(token) <= 1:
                continue
            if token not in seen:
                seen.add(token)
                terms.append(token)
            if len(terms) >= limit:
                return terms
    return terms


def _keyword_hit_counts(text: str, mapping: dict[str, tuple[str, ...]]) -> dict[str, int]:
    raw = _safe_text(text).lower()
    if not raw:
        return {}
    hits: dict[str, int] = {}
    for label, keywords in mapping.items():
        count = sum(1 for keyword in keywords if keyword and keyword.lower() in raw)
        if count:
            hits[label] = count
    return hits


def infer_semantic_tags(
    *,
    title: Any = None,
    summary: Any = None,
    content: Any = None,
    query_text: Any = None,
    category: Any = None,
    direction: Any = None,
) -> dict[str, Any]:
    category_root = _normalize_category_root(category)
    text = " ".join(
        part for part in [_safe_text(title), _safe_text(summary), _safe_text(content), _safe_text(query_text), category_root] if part
    )
    event_hits = _keyword_hit_counts(text, _EVENT_TYPE_KEYWORDS)
    if event_hits:
        event_type = sorted(event_hits.items(), key=lambda item: (item[1], item[0]), reverse=True)[0][0]
    else:
        event_type = _CATEGORY_DEFAULT_EVENT_TYPES.get(category_root, "macro")

    asset_hits = _keyword_hit_counts(text, _ASSET_SCOPE_KEYWORDS)
    asset_scope = [
        label
        for label, _ in sorted(asset_hits.items(), key=lambda item: (item[1], item[0]), reverse=True)
    ][:4]
    if not asset_scope:
        asset_scope = list(_EVENT_TYPE_DEFAULT_ASSET_SCOPE.get(event_type, ["etf"]))[:4]

    regime_hits = _keyword_hit_counts(text, _REGIME_TAG_KEYWORDS)
    regime_tags = [
        label
        for label, _ in sorted(regime_hits.items(), key=lambda item: (item[1], item[0]), reverse=True)
    ][:3]
    normalized_direction = _safe_text(direction).lower()
    if not regime_tags:
        if normalized_direction == "bearish":
            if event_type in {"liquidity", "rates", "credit", "geopolitics"}:
                regime_tags.append("risk_off")
            elif event_type in {"inflation", "commodity"}:
                regime_tags.append("inflation_shock")
        elif normalized_direction == "bullish":
            if event_type in {"policy", "growth", "rotation", "sentiment"}:
                regime_tags.append("risk_on")
        if event_type == "policy" and normalized_direction == "bullish":
            regime_tags.append("policy_put")
    regime_tags = list(dict.fromkeys(regime_tags))[:3]

    return {
        "event_type": event_type,
        "asset_scope": asset_scope,
        "regime_tags": regime_tags,
        "keyword_hits": {
            "event_type": event_hits,
            "asset_scope": asset_hits,
            "regime_tags": regime_hits,
        },
    }


def _message_event_terms(message: dict[str, Any]) -> list[str]:
    source_type = _safe_text(message.get("source_type"))
    title = _safe_text(message.get("title"))
    summary = _safe_text(message.get("summary"))
    content = _safe_text(message.get("content"))
    query_text = _safe_text(message.get("query_text"))
    if source_type in _SUMMARY_SOURCE_TYPES:
        return _extract_event_terms(query_text, title, summary, content)
    return _extract_event_terms(title, summary, content, query_text)


def _message_event_time(message: dict[str, Any]) -> datetime:
    return _parse_datetime(message.get("published_at")) or _parse_datetime(message.get("fetched_at")) or now_bjt()


def _message_event_summary(message: dict[str, Any], limit: int = 180) -> str:
    return _truncate(_safe_text(message.get("summary")) or _safe_text(message.get("content")) or _safe_text(message.get("title")), limit)


def _bigrams(text: str) -> set[str]:
    """提取文本的 character bigram 集合，用于标题相似度计算。"""
    cleaned = re.sub(r"\s+", "", text.strip().lower())
    if len(cleaned) < 2:
        return set()
    return {cleaned[i : i + 2] for i in range(len(cleaned) - 1)}


def _bigram_jaccard(text_a: str, text_b: str) -> float:
    """两段文本的 bigram Jaccard 相似度，0-1 范围。"""
    a = _bigrams(text_a)
    b = _bigrams(text_b)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def build_event_clusters(messages: list[dict[str, Any]], *, max_clusters: int = 12) -> list[dict[str, Any]]:
    ordered = sorted(
        [message for message in (messages or []) if isinstance(message, dict)],
        key=lambda item: (
            _message_event_time(item),
            float(item.get("importance_score") or 0),
            int(item.get("id") or 0),
        ),
        reverse=True,
    )
    clusters: list[dict[str, Any]] = []

    for message in ordered:
        terms = _message_event_terms(message)
        if not terms:
            continue
        category_root = _normalize_category_root(message.get("category"))
        event_time = _message_event_time(message)
        source_name = _safe_text(message.get("source_name")) or "unknown"
        message_id = message.get("id")

        msg_title = _safe_text(message.get("title"))
        matched_cluster = None
        for cluster in clusters:
            if cluster["category_root"] != category_root:
                continue
            if abs((cluster["latest_seen_dt"] - event_time).total_seconds()) > 48 * 3600:
                continue
            overlap = len(cluster["term_set"].intersection(terms))
            cluster_message_count = len(cluster["messages"])
            # 关键词重叠 >= 2，或 bigram 标题相似度 >= 0.25
            keyword_match = overlap >= 2 or (overlap >= 1 and source_name in cluster["sources"] and cluster_message_count <= 2)
            title_match = msg_title and cluster.get("representative_title") and _bigram_jaccard(msg_title, cluster["representative_title"]) >= 0.25
            if keyword_match or title_match:
                matched_cluster = cluster
                break

        if matched_cluster is None:
            matched_cluster = {
                "category_root": category_root,
                "term_set": set(terms),
                "sample_terms": terms[:6],
                "messages": [],
                "message_ids": [],
                "message_dedup_keys": [],
                "source_names": [],
                "source_types": set(),
                "sources": set(),
                "categories": set(),
                "latest_seen_dt": event_time,
                "first_seen_dt": event_time,
                "importance_score": float(message.get("importance_score") or 0),
                "representative_title": _safe_text(message.get("title")) or _message_event_summary(message, 72),
                "representative_summary": _message_event_summary(message, 180),
            }
            clusters.append(matched_cluster)
        else:
            matched_cluster["term_set"].update(terms)
            matched_cluster["latest_seen_dt"] = max(matched_cluster["latest_seen_dt"], event_time)
            matched_cluster["first_seen_dt"] = min(matched_cluster["first_seen_dt"], event_time)
            matched_cluster["importance_score"] = max(
                matched_cluster["importance_score"],
                float(message.get("importance_score") or 0),
            )
            current_title = _safe_text(message.get("title"))
            if current_title and len(current_title) > len(_safe_text(matched_cluster["representative_title"])):
                matched_cluster["representative_title"] = current_title
            current_summary = _message_event_summary(message, 180)
            if current_summary and len(current_summary) > len(_safe_text(matched_cluster["representative_summary"])):
                matched_cluster["representative_summary"] = current_summary

        matched_cluster["messages"].append(message)
        if message_id is not None and message_id not in matched_cluster["message_ids"]:
            matched_cluster["message_ids"].append(message_id)
        dedup_key = _safe_text(message.get("dedup_key"))
        if dedup_key and dedup_key not in matched_cluster["message_dedup_keys"]:
            matched_cluster["message_dedup_keys"].append(dedup_key)
        matched_cluster["sources"].add(source_name)
        matched_cluster["source_names"].append(source_name)
        matched_cluster["source_types"].add(_safe_text(message.get("source_type")) or "unknown")
        matched_cluster["categories"].add(_safe_text(message.get("category")) or category_root)

    serialized: list[dict[str, Any]] = []
    for cluster in clusters:
        messages_in_cluster = cluster["messages"]
        if not messages_in_cluster:
            continue
        direction = _infer_direction(
            " ".join(
                filter(
                    None,
                    [
                        _safe_text(cluster["representative_title"]),
                        _safe_text(cluster["representative_summary"]),
                    ],
                )
            )
        )
        semantic_tags = infer_semantic_tags(
            title=cluster["representative_title"],
            summary=cluster["representative_summary"],
            content=" ".join(cluster["sample_terms"][:6]),
            category=cluster["category_root"],
            direction=direction,
        )
        serialized.append(
            {
                "cluster_key": _hash_parts(
                    cluster["category_root"],
                    cluster["first_seen_dt"].date().isoformat(),
                    *cluster["sample_terms"][:4],
                ),
                "category": cluster["category_root"],
                "title": cluster["representative_title"] or "未命名事件簇",
                "summary": cluster["representative_summary"] or "暂无事件摘要",
                "direction": direction,
                "event_type": semantic_tags["event_type"],
                "asset_scope": semantic_tags["asset_scope"],
                "regime_tags": semantic_tags["regime_tags"],
                "keyword_hits": semantic_tags["keyword_hits"],
                "message_count": len(messages_in_cluster),
                "source_count": len(cluster["sources"]),
                "sources": sorted(cluster["sources"]),
                "source_types": sorted(cluster["source_types"]),
                "categories": sorted(cluster["categories"]),
                "message_ids": cluster["message_ids"][:24],
                "message_dedup_keys": cluster["message_dedup_keys"][:24],
                "sample_terms": cluster["sample_terms"][:6],
                "importance_score": round(float(cluster["importance_score"] or 0), 4),
                "latest_seen_at": cluster["latest_seen_dt"].isoformat(),
                "first_seen_at": cluster["first_seen_dt"].isoformat(),
                "is_multi_source": len(cluster["sources"]) > 1,
            }
        )

    serialized.sort(
        key=lambda item: (
            int(item.get("source_count") or 0),
            int(item.get("message_count") or 0),
            float(item.get("importance_score") or 0),
            item.get("latest_seen_at") or "",
        ),
        reverse=True,
    )
    return serialized[:max_clusters]


def _annotate_card_semantics(card: dict[str, Any]) -> dict[str, Any]:
    payload = card.get("payload") if isinstance(card.get("payload"), dict) else {}
    semantic_tags = infer_semantic_tags(
        title=card.get("title"),
        summary=card.get("claim"),
        content=card.get("why_it_matters"),
        query_text=payload.get("query") if isinstance(payload, dict) else None,
        category=card.get("category"),
        direction=card.get("direction"),
    )
    impacted_assets = [str(item) for item in (card.get("impacted_assets") or []) if _safe_text(item)]
    asset_scope = list(dict.fromkeys(semantic_tags["asset_scope"] + impacted_assets))[:6]
    enriched_payload = dict(payload)
    enriched_payload.update(
        {
            "event_type": payload.get("event_type") or semantic_tags["event_type"],
            "asset_scope": payload.get("asset_scope") or asset_scope,
            "regime_tags": payload.get("regime_tags") or semantic_tags["regime_tags"],
            "keyword_hits": payload.get("keyword_hits") or semantic_tags["keyword_hits"],
        }
    )
    card["payload"] = enriched_payload
    card["event_type"] = enriched_payload.get("event_type")
    card["asset_scope"] = enriched_payload.get("asset_scope") or []
    card["regime_tags"] = enriched_payload.get("regime_tags") or []
    return _finalize_evidence_schema(card)


def _now_utc_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _normalize_tavily_messages(
    bundle_map: dict[str, dict[str, Any]],
    *,
    role_prefix: str,
    category_prefix: str | None = None,
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for bucket, bundle in (bundle_map or {}).items():
        if not isinstance(bundle, dict):
            continue
        provider = _safe_text(bundle.get("provider")) or "tavily"
        query = _safe_text(bundle.get("query")) or bucket
        answer = _safe_text(bundle.get("answer"))
        results = bundle.get("results") or []
        freshness = _safe_text(bundle.get("freshness")) or "week"
        fetched_at = _parse_datetime(bundle.get("fetched_at")) or now_bjt()
        category = f"{category_prefix}:{bucket}" if category_prefix else bucket
        role = f"{role_prefix}:{bucket}"
        if provider == "firecrawl":
            answer_source_type = "firecrawl_search_summary"
            result_source_type = "firecrawl_search_result"
        else:
            answer_source_type = "tavily_answer"
            result_source_type = "tavily_result"

        if answer:
            summary_message = {
                "role": role,
                "source_type": answer_source_type,
                "source_name": provider,
                "category": category,
                "query_text": query,
                "title": f"{bucket} 情报摘要",
                "content": answer,
                "summary": _truncate(answer, 320),
                "url": None,
                "external_id": f"answer:{bucket}:{_hash_parts(query, answer)}",
                "published_at": None,
                "fetched_at": fetched_at,
                "importance_score": None,
                "metadata": {
                    "freshness": freshness,
                    "bucket": bucket,
                    "result_count": len(results),
                    "provider": provider,
                },
                "payload": bundle,
            }
            summary_message["dedup_key"] = build_message_dedup_key(summary_message)
            messages.append(summary_message)

        for item in results:
            if not isinstance(item, dict):
                continue
            content = _safe_text(item.get("content") or item.get("snippet") or answer)
            title = _safe_text(item.get("title")) or query
            raw_message = {
                "role": role,
                "source_type": result_source_type,
                "source_name": provider,
                "category": category,
                "query_text": query,
                "title": title,
                "content": content,
                "summary": _truncate(content, 320),
                "url": _safe_text(item.get("url")) or None,
                "external_id": _safe_text(item.get("url")) or _safe_text(item.get("title")) or None,
                "published_at": _parse_datetime(item.get("published_date")),
                "fetched_at": fetched_at,
                "importance_score": _float_or_none(item.get("score")),
                "metadata": {
                    "freshness": freshness,
                    "bucket": bucket,
                    "published_date": item.get("published_date"),
                    "provider": provider,
                    "source_kind": item.get("source_kind"),
                },
                "payload": item,
            }
            raw_message["dedup_key"] = build_message_dedup_key(raw_message)
            messages.append(raw_message)
    return messages


def _normalize_cls_messages(telegraphs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for item in telegraphs or []:
        if not isinstance(item, dict):
            continue
        title = _safe_text(item.get("title")) or _truncate(item.get("content"), 60)
        content = _safe_text(item.get("content"))
        message = {
            "role": "telegraph",
            "source_type": "cls_telegraph",
            "source_name": "cls",
            "category": "telegraph",
            "query_text": None,
            "title": title,
            "content": content,
            "summary": _truncate(content or title, 320),
            "url": None,
            "external_id": _safe_text(item.get("ctime")) or title,
            "published_at": _parse_datetime(item.get("published_at") or item.get("ctime")),
            "fetched_at": now_bjt(),
            "importance_score": _float_or_none(item.get("total_score")),
            "metadata": {
                "official_level": item.get("official_level"),
                "subjects": item.get("subjects") or [],
                "time": item.get("time"),
            },
            "payload": item,
        }
        message["dedup_key"] = build_message_dedup_key(message)
        messages.append(message)
    return messages


def build_intelligence_messages(data: dict[str, Any]) -> list[dict[str, Any]]:
    messages = []
    messages.extend(_normalize_tavily_messages(data.get("macro_bundle") or {}, role_prefix="macro_query"))
    messages.extend(
        _normalize_tavily_messages(
            data.get("sector_news_bundle_cache") or {},
            role_prefix="sector_news",
            category_prefix="sector_news",
        )
    )
    messages.extend(_normalize_cls_messages(data.get("telegraphs") or []))

    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for message in messages:
        dedup_key = message.get("dedup_key")
        if not dedup_key or dedup_key in seen:
            continue
        seen.add(dedup_key)
        deduped.append(message)
    return deduped


def build_rss_message(
    *,
    source_name: str,
    title: str,
    content: str,
    url: str | None,
    external_id: str | None,
    category: str | None,
    published_at: Any,
    metadata: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    message = {
        "role": f"rss:{source_name}",
        "source_type": "rss_feed",
        "source_name": source_name,
        "category": category or "rss",
        "query_text": None,
        "title": _safe_text(title),
        "content": _safe_text(content),
        "summary": _truncate(content or title, 320),
        "url": _safe_text(url) or None,
        "external_id": _safe_text(external_id) or _safe_text(url) or _safe_text(title),
        "published_at": _parse_datetime(published_at),
        "fetched_at": now_bjt(),
        "importance_score": None,
        "metadata": metadata or {},
        "payload": payload or {},
    }
    message["dedup_key"] = build_message_dedup_key(message)
    return message


def _message_keys_for(messages: list[dict[str, Any]], role: str) -> list[str]:
    return [message["dedup_key"] for message in messages if message.get("role") == role]


def upsert_intelligence_messages(
    db: Session,
    messages: list[dict[str, Any]],
    *,
    commit: bool = True,
) -> dict[str, Any]:
    dedup_to_id: dict[str, int] = {}
    inserted_count = 0
    touched_count = 0

    for message in messages:
        dedup_key = message.get("dedup_key")
        if not dedup_key:
            continue
        row = db.query(IntelligenceMessage).filter(IntelligenceMessage.dedup_key == dedup_key).first()
        fetched_at = _parse_datetime(message.get("fetched_at")) or now_bjt()
        published_at = _parse_datetime(message.get("published_at"))

        if row is None:
            row = IntelligenceMessage(
                source_type=message.get("source_type"),
                source_name=message.get("source_name"),
                category=message.get("category"),
                query_text=message.get("query_text"),
                title=message.get("title"),
                content=message.get("content"),
                summary=message.get("summary"),
                url=message.get("url"),
                external_id=message.get("external_id"),
                published_at=published_at,
                fetched_at=fetched_at,
                importance_score=message.get("importance_score"),
                dedup_key=dedup_key,
                metadata_json=_json_text(message.get("metadata")),
                payload_json=_json_text(message.get("payload")),
            )
            db.add(row)
            db.flush()
            inserted_count += 1
        else:
            current_fetched_at = row.fetched_at or datetime.min
            if fetched_at and fetched_at > current_fetched_at:
                row.fetched_at = fetched_at
            if row.published_at is None and published_at is not None:
                row.published_at = published_at
            if (row.importance_score or 0) < (message.get("importance_score") or 0):
                row.importance_score = message.get("importance_score")
            if not row.summary and message.get("summary"):
                row.summary = message.get("summary")
            if not row.content and message.get("content"):
                row.content = message.get("content")
            if not row.metadata_json and message.get("metadata") is not None:
                row.metadata_json = _json_text(message.get("metadata"))
            if message.get("payload") is not None:
                row.payload_json = _json_text(message.get("payload"))
            touched_count += 1

        dedup_to_id[dedup_key] = row.id

    if commit:
        db.commit()

    return {
        "dedup_to_id": dedup_to_id,
        "inserted_count": inserted_count,
        "touched_count": touched_count,
        "message_count": len(messages),
    }


def build_evidence_cards(
    *,
    objective: str,
    plan: dict[str, Any] | None,
    data: dict[str, Any],
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    focus_markets = [str(item) for item in (plan or {}).get("focus_markets", [])]
    macro_bundle = data.get("macro_bundle") or {}
    event_clusters = build_event_clusters(messages, max_clusters=10)

    for bucket, bundle in macro_bundle.items():
        if not isinstance(bundle, dict):
            continue
        answer = _safe_text(bundle.get("answer"))
        if len(answer) < 20:
            continue
        cards.append({
            "category": "macro_query",
            "title": f"{bucket} 情报提要",
            "claim": _truncate(answer, 320),
            "direction": _infer_direction(answer),
            "strength": min(1.0, 0.35 + 0.08 * len(bundle.get("results") or [])),
            "confidence": min(0.95, 0.45 + 0.1 * min(len(bundle.get("results") or []), 4)),
            "importance_score": _float_or_none(len(bundle.get("results") or [])),
            "why_it_matters": f"查询主题: {_safe_text(bundle.get('query'))}",
            "impacted_assets": focus_markets,
            "invalidation_hint": "若后续权威数据或官方表态与该检索结论冲突，需要回看原始证据。",
            "source_message_keys": _message_keys_for(messages, f"macro_query:{bucket}"),
            "payload": {
                **bundle,
                "source_type": "tavily_answer" if _safe_text(bundle.get("provider")) != "firecrawl" else "firecrawl_search_summary",
                "source_name": _safe_text(bundle.get("provider")) or "tavily",
            },
        })

    high_value_telegraphs = [item for item in (data.get("telegraphs") or []) if (item.get("total_score") or 0) > 0][:5]
    for item in high_value_telegraphs:
        content = _safe_text(item.get("content"))
        title = _safe_text(item.get("title")) or _truncate(content, 60)
        official_level = _normalize_cls_official_level(item.get("official_level"))
        cards.append({
            "category": "telegraph",
            "title": title,
            "claim": _truncate(content or title, 280),
            "direction": _infer_direction(f"{title} {content}"),
            "strength": min(1.0, 0.4 + 0.03 * float(item.get("total_score") or 0)),
            "confidence": min(0.95, 0.5 + 0.1 * max(0, official_level - 1)),
            "importance_score": _float_or_none(item.get("total_score")),
            "why_it_matters": "财联社快讯更接近实时交易线索，可作为风险预警和情绪拐点观察项。",
            "impacted_assets": item.get("subjects") or [],
            "invalidation_hint": "若后续正式公告或二级市场反应与快讯不一致，需要降低其权重。",
            "source_message_keys": _message_keys_for(messages, "telegraph"),
            "payload": {
                **item,
                "source_type": "cls_telegraph",
                "source_name": "cls",
            },
        })

    for chain in data.get("alert_chains") or []:
        positive = [str(item) for item in chain.get("positive") or []]
        negative = [str(item) for item in chain.get("negative") or []]
        direction = "mixed"
        if positive and not negative:
            direction = "bullish"
        elif negative and not positive:
            direction = "bearish"
        cards.append({
            "category": "chain_alert",
            "title": f"{chain.get('source', '未知指标')} 异动链条",
            "claim": _safe_text(chain.get("logic")) or "跨市场链条提示当前存在异动传导。",
            "direction": direction,
            "strength": min(1.0, 0.4 + min(abs(float(chain.get("change") or 0.0)), 3.0) / 5.0),
            "confidence": 0.72,
            "importance_score": abs(float(chain.get("change") or 0.0)),
            "why_it_matters": (
                f"正向映射: {', '.join(positive) if positive else '无'}；"
                f"负向映射: {', '.join(negative) if negative else '无'}"
            ),
            "impacted_assets": positive + negative,
            "invalidation_hint": "若源头指标快速回吐或相关 ETF 未出现跟随反应，该链条需要降级处理。",
            "source_message_keys": [],
            "payload": {
                **chain,
                "source_type": "derived_signal",
                "source_name": "chain_linkage",
            },
        })

    sector_news_cache = data.get("sector_news_cache") or {}
    for sector_name, meta in data.get("top_movers") or []:
        if not isinstance(meta, dict):
            continue
        change = float(meta.get("change") or 0.0)
        if abs(change) <= 1.0:
            continue
        sector_news = _safe_text(sector_news_cache.get(sector_name))
        cards.append({
            "category": "sector_mover",
            "title": f"{sector_name} 板块异动",
            "claim": f"美股先导 {meta.get('us', 'N/A')} 单日变动 {change:+.2f}%，对应 A/H 映射值得跟踪。",
            "direction": "bullish" if change > 0 else "bearish",
            "strength": min(1.0, 0.35 + min(abs(change), 4.0) / 6.0),
            "confidence": 0.66,
            "importance_score": abs(change),
            "why_it_matters": _truncate(sector_news, 220) if sector_news else "板块对应的海外先导资产出现显著波动。",
            "impacted_assets": [sector_name],
            "invalidation_hint": "若次日 A/H 市场没有出现跟随，说明联动关系可能失效。",
            "source_message_keys": _message_keys_for(messages, f"sector_news:{sector_name}"),
            "payload": {
                "sector_name": sector_name,
                "meta": meta,
                "news": sector_news,
                "source_type": "tavily_answer",
                "source_name": "tavily",
            },
        })

    core_driver_meanings = {
        "DX-Y.NYB": "美元指数走强通常会收紧全球流动性，对新兴市场和高估值资产不友好。",
        "USDCNH=X": "离岸人民币波动会影响中资资产风险偏好和南北向情绪。",
        "^TNX": "10 年美债收益率变化会改变高估值资产的折现锚。",
        "^VIX": "VIX 直接反映风险厌恶程度。",
        "SPY": "标普 500 是全球风险资产的核心温度计。",
        "QQQ": "纳指 100 更代表成长风格风险偏好。",
        "GLD": "黄金反映避险与实际利率定价。",
        "USO": "原油体现通胀和地缘压力。",
    }
    drivers = data.get("drivers") or {}
    for symbol, meaning in core_driver_meanings.items():
        driver = drivers.get(symbol) or {}
        change = float(driver.get("change") or 0.0)
        if abs(change) < 0.8:
            continue
        cards.append({
            "category": "market_driver",
            "title": f"{symbol} 风险信号",
            "claim": f"{symbol} 最新变动 {change:+.2f}%，价格 {driver.get('price', 0)}。",
            "direction": "watch",
            "strength": min(1.0, 0.3 + min(abs(change), 4.0) / 6.0),
            "confidence": 0.7,
            "importance_score": abs(change),
            "why_it_matters": meaning,
            "impacted_assets": focus_markets,
            "invalidation_hint": "若该指标次日回归原区间，说明这次波动更像短线噪音。",
            "source_message_keys": [],
            "payload": {
                **driver,
                "source_type": "price_action",
                "source_name": symbol,
            },
        })

    for cluster in event_clusters:
        if int(cluster.get("message_count") or 0) < 2 and not cluster.get("is_multi_source"):
            continue
        sources_text = ", ".join(cluster.get("sources") or []) or "未知来源"
        cards.append({
            "category": "event_cluster",
            "title": f"{cluster.get('title')}",
            "claim": (
                f"该事件在 archive 中形成 {cluster.get('message_count', 0)} 条消息、"
                f"{cluster.get('source_count', 0)} 个来源的重复/交叉验证。"
            ),
            "direction": cluster.get("direction") or "watch",
            "strength": min(1.0, 0.35 + min(int(cluster.get("message_count") or 0), 6) * 0.08),
            "confidence": min(0.95, 0.45 + min(int(cluster.get("source_count") or 0), 4) * 0.1),
            "importance_score": cluster.get("importance_score"),
            "why_it_matters": f"来源: {sources_text}；关键词: {', '.join(cluster.get('sample_terms') or []) or '无'}",
            "impacted_assets": focus_markets,
            "invalidation_hint": "若后续只有单一来源继续报道、且跨市场价格未跟随，该事件簇权重应下降。",
            "source_message_keys": cluster.get("message_dedup_keys") or [],
            "payload": {
                **cluster,
                "source_type": "event_cluster",
                "source_name": "archive_cluster",
            },
        })

    # 量化信号卡
    for signal in (data.get("quant_signals") or []):
        if signal.get("direction") in ("neutral", ""):
            continue
        cards.append({
            "category": "quantitative_signal",
            "title": signal.get("title", ""),
            "claim": signal.get("claim", ""),
            "direction": signal.get("direction", "watch"),
            "strength": signal.get("strength", 0.6),
            "confidence": signal.get("confidence", 0.88),
            "importance_score": signal.get("importance_score", 7),
            "why_it_matters": signal.get("why_it_matters", ""),
            "impacted_assets": signal.get("impacted_assets") or focus_markets,
            "invalidation_hint": signal.get("invalidation_hint", ""),
            "source_message_keys": [],
            "payload": {
                "source_type": "quantitative_computation",
                "source_name": f"quant:{signal.get('signal_id', 'unknown')}",
                "source_tier": signal.get("source_tier", "derived"),
                "metrics": signal.get("metrics", {}),
                "signal_id": signal.get("signal_id", ""),
            },
        })

    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for card in cards:
        dedup_key = _hash_parts(card.get("category"), card.get("title"), card.get("claim"))
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        deduped.append(_annotate_card_semantics(card))
    return deduped


def archive_hunter_intelligence(
    db: Session,
    *,
    run_id: int,
    objective: str,
    plan: dict[str, Any] | None,
    data: dict[str, Any],
) -> dict[str, Any]:
    messages = build_intelligence_messages(data)
    evidence_cards = build_evidence_cards(objective=objective, plan=plan, data=data, messages=messages)

    upsert_result = upsert_intelligence_messages(db, messages, commit=False)
    dedup_to_id = dict(upsert_result["dedup_to_id"])
    link_count = 0
    new_evidence = 0
    for message in messages:
        dedup_key = message["dedup_key"]
        row_id = dedup_to_id.get(dedup_key)
        if row_id is None:
            continue
        existing_link = (
            db.query(GlobalHunterRunMessageLink)
            .filter(
                GlobalHunterRunMessageLink.run_id == run_id,
                GlobalHunterRunMessageLink.message_id == row_id,
                GlobalHunterRunMessageLink.role == message.get("role"),
            )
            .first()
        )
        if existing_link is None:
            db.add(
                GlobalHunterRunMessageLink(
                    run_id=run_id,
                    message_id=row_id,
                    role=message.get("role"),
                )
            )
            link_count += 1

    for card in evidence_cards:
        dedup_key = build_evidence_dedup_key(run_id, card)
        existing = (
            db.query(GlobalHunterEvidenceCard)
            .filter(GlobalHunterEvidenceCard.dedup_key == dedup_key)
            .first()
        )
        if existing is not None:
            continue
        source_ids = [
            dedup_to_id[key]
            for key in card.get("source_message_keys") or []
            if key in dedup_to_id
        ]
        db.add(
            GlobalHunterEvidenceCard(
                run_id=run_id,
                category=card.get("category"),
                title=card.get("title"),
                claim=card.get("claim"),
                direction=card.get("direction"),
                strength=card.get("strength"),
                confidence=card.get("confidence"),
                importance_score=card.get("importance_score"),
                why_it_matters=card.get("why_it_matters"),
                impacted_assets_json=_json_text(card.get("impacted_assets") or []),
                invalidation_hint=card.get("invalidation_hint"),
                source_message_ids_json=_json_text(source_ids),
                dedup_key=dedup_key,
                payload_json=_json_text(card.get("payload")),
            )
        )
        new_evidence += 1

    db.commit()
    return {
        "message_count": len(messages),
        "new_message_count": upsert_result["inserted_count"],
        "touched_message_count": upsert_result["touched_count"],
        "linked_message_count": link_count,
        "evidence_count": len(evidence_cards),
        "new_evidence_count": new_evidence,
        "top_categories": sorted({str(card.get("category")) for card in evidence_cards}),
    }


def cleanup_old_intelligence_messages(db: Session, *, retention_days: int = 14) -> dict[str, int]:
    cutoff = _now_utc_naive() - timedelta(days=max(1, int(retention_days)))
    rows = (
        db.query(IntelligenceMessage)
        .outerjoin(
            GlobalHunterRunMessageLink,
            GlobalHunterRunMessageLink.message_id == IntelligenceMessage.id,
        )
        .filter(IntelligenceMessage.fetched_at < cutoff)
        .filter(GlobalHunterRunMessageLink.id.is_(None))
        .all()
    )
    deleted = len(rows)
    for row in rows:
        db.delete(row)
    db.commit()
    return {"deleted_messages": deleted}


def query_intelligence_messages(
    db: Session,
    *,
    lookback_hours: int = 24,
    categories: list[str] | None = None,
    source_types: list[str] | None = None,
    source_names: list[str] | None = None,
    query_text: str | None = None,
    keyword: str | None = None,
    limit: int = 50,
) -> list[IntelligenceMessage]:
    cutoff = _now_utc_naive() - timedelta(hours=max(1, int(lookback_hours)))
    stmt = db.query(IntelligenceMessage).filter(IntelligenceMessage.fetched_at >= cutoff)

    if categories:
        stmt = stmt.filter(IntelligenceMessage.category.in_(categories))
    if source_types:
        stmt = stmt.filter(IntelligenceMessage.source_type.in_(source_types))
    if source_names:
        stmt = stmt.filter(IntelligenceMessage.source_name.in_(source_names))
    if query_text:
        stmt = stmt.filter(IntelligenceMessage.query_text == query_text)
    if keyword:
        pattern = f"%{keyword}%"
        stmt = stmt.filter(
            (IntelligenceMessage.title.ilike(pattern))
            | (IntelligenceMessage.content.ilike(pattern))
            | (IntelligenceMessage.summary.ilike(pattern))
        )

    return (
        stmt.order_by(
            desc(IntelligenceMessage.importance_score),
            desc(IntelligenceMessage.fetched_at),
            desc(IntelligenceMessage.id),
        )
        .limit(max(1, int(limit)))
        .all()
    )


def serialize_message(message: IntelligenceMessage, *, role: str | None = None) -> dict[str, Any]:
    return {
        "id": message.id,
        "role": role,
        "source_type": message.source_type,
        "source_name": message.source_name,
        "category": message.category,
        "query_text": message.query_text,
        "title": message.title,
        "summary": message.summary,
        "content": message.content,
        "url": message.url,
        "published_at": message.published_at.isoformat() if message.published_at else None,
        "fetched_at": message.fetched_at.isoformat() if message.fetched_at else None,
        "importance_score": message.importance_score,
        "metadata": json.loads(message.metadata_json) if message.metadata_json else {},
        "payload": json.loads(message.payload_json) if message.payload_json else {},
    }


def query_recent_tavily_bundle(
    db: Session,
    *,
    category: str,
    query_text: str,
    lookback_hours: int = 12,
    limit_results: int = 5,
) -> dict[str, Any] | None:
    answer_row = (
        db.query(IntelligenceMessage)
        .filter(IntelligenceMessage.source_name == "tavily")
        .filter(IntelligenceMessage.category == category)
        .filter(IntelligenceMessage.query_text == query_text)
        .filter(IntelligenceMessage.source_type == "tavily_answer")
        .filter(IntelligenceMessage.fetched_at >= (_now_utc_naive() - timedelta(hours=max(1, int(lookback_hours)))))
        .order_by(desc(IntelligenceMessage.fetched_at), desc(IntelligenceMessage.id))
        .first()
    )
    result_rows = query_intelligence_messages(
        db,
        lookback_hours=lookback_hours,
        categories=[category],
        source_types=["tavily_result"],
        source_names=["tavily"],
        query_text=query_text,
        limit=limit_results,
    )

    if answer_row is None and not result_rows:
        return None

    freshness = "week"
    fetched_at = None
    answer = ""
    if answer_row is not None:
        metadata = json.loads(answer_row.metadata_json) if answer_row.metadata_json else {}
        freshness = str(metadata.get("freshness") or freshness)
        fetched_at = answer_row.fetched_at.isoformat() if answer_row.fetched_at else None
        answer = answer_row.content or answer_row.summary or ""
    elif result_rows:
        fetched_at = result_rows[0].fetched_at.isoformat() if result_rows[0].fetched_at else None

    return {
        "query": query_text,
        "freshness": freshness,
        "answer": answer,
        "results": [
            {
                "title": row.title or "",
                "url": row.url or "",
                "content": row.content or row.summary or "",
                "score": row.importance_score,
                "published_date": row.published_at.isoformat() if row.published_at else None,
            }
            for row in result_rows
        ],
        "fetched_at": fetched_at or now_bjt().isoformat(),
        "from_archive": True,
    }


def query_recent_cls_telegraphs(
    db: Session,
    *,
    lookback_minutes: int = 20,
    limit: int = 30,
) -> list[dict[str, Any]]:
    minute_cutoff = _now_utc_naive() - timedelta(minutes=max(1, int(lookback_minutes)))
    rows = query_intelligence_messages(
        db,
        lookback_hours=max(1, int((max(1, int(lookback_minutes)) + 59) / 60)),
        categories=["telegraph"],
        source_types=["cls_telegraph"],
        source_names=["cls"],
        limit=limit,
    )
    normalized: list[dict[str, Any]] = []
    for row in rows:
        if row.fetched_at and row.fetched_at < minute_cutoff:
            continue
        metadata = json.loads(row.metadata_json) if row.metadata_json else {}
        payload = json.loads(row.payload_json) if row.payload_json else {}
        normalized.append(
            {
                "title": row.title or payload.get("title") or "",
                "content": row.content or payload.get("content") or "",
                "time": metadata.get("time") or payload.get("time") or "",
                "ctime": payload.get("ctime"),
                "published_at": row.published_at.isoformat() if row.published_at else payload.get("published_at"),
                "official_level": _normalize_cls_official_level(
                    metadata.get("official_level") or payload.get("official_level") or 1
                ),
                "total_score": row.importance_score if row.importance_score is not None else payload.get("total_score", 0),
                "subjects": metadata.get("subjects") or payload.get("subjects") or [],
                "from_archive": True,
            }
        )
    return normalized


def load_hunter_archive(
    db: Session,
    *,
    run_id: int,
    limit_messages: int = 200,
    include_messages: bool = True,
    include_event_clusters: bool = True,
    feedback_horizon_days: int | None = None,
) -> dict[str, Any]:
    message_count = (
        db.query(GlobalHunterRunMessageLink)
        .filter(GlobalHunterRunMessageLink.run_id == run_id)
        .count()
    )
    evidence_rows = (
        db.query(GlobalHunterEvidenceCard)
        .filter(GlobalHunterEvidenceCard.run_id == run_id)
        .order_by(GlobalHunterEvidenceCard.created_at.desc(), GlobalHunterEvidenceCard.id.desc())
        .all()
    )

    evidence_cards = [
        {
            "id": row.id,
            "category": row.category,
            "title": row.title,
            "claim": row.claim,
            "direction": row.direction,
            "strength": row.strength,
            "confidence": row.confidence,
            "importance_score": row.importance_score,
            "why_it_matters": row.why_it_matters,
            "impacted_assets": json.loads(row.impacted_assets_json) if row.impacted_assets_json else [],
            "invalidation_hint": row.invalidation_hint,
            "source_message_ids": json.loads(row.source_message_ids_json) if row.source_message_ids_json else [],
            "payload": json.loads(row.payload_json) if row.payload_json else {},
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in evidence_rows
    ]
    for index, card in enumerate(evidence_cards):
        evidence_cards[index] = _annotate_card_semantics(card)

    message_payload: list[dict[str, Any]] = []
    cluster_source_payload: list[dict[str, Any]] = []
    if include_messages or include_event_clusters:
        links = (
            db.query(GlobalHunterRunMessageLink, IntelligenceMessage)
            .join(IntelligenceMessage, IntelligenceMessage.id == GlobalHunterRunMessageLink.message_id)
            .filter(GlobalHunterRunMessageLink.run_id == run_id)
            .order_by(IntelligenceMessage.fetched_at.desc(), IntelligenceMessage.id.desc())
            .limit(limit_messages)
            .all()
        )
        for link, message in links:
            serialized = {
                "id": message.id,
                "role": link.role,
                "source_type": message.source_type,
                "source_name": message.source_name,
                "category": message.category,
                "query_text": message.query_text,
                "title": message.title,
                "summary": message.summary,
                "content": message.content,
                "url": message.url,
                "published_at": message.published_at.isoformat() if message.published_at else None,
                "fetched_at": message.fetched_at.isoformat() if message.fetched_at else None,
                "importance_score": message.importance_score,
                "metadata": json.loads(message.metadata_json) if message.metadata_json else {},
            }
            cluster_source_payload.append(serialized)
            if include_messages:
                message_payload.append(serialized)

    event_clusters = build_event_clusters(cluster_source_payload, max_clusters=10) if include_event_clusters else []

    source_message_ids: set[int] = set()
    for card in evidence_cards:
        for item in card.get("source_message_ids") or []:
            try:
                source_message_ids.add(int(item))
            except Exception:
                continue

    source_name_by_message_id: dict[int, str] = {}
    if source_message_ids:
        source_rows = (
            db.query(IntelligenceMessage.id, IntelligenceMessage.source_name)
            .filter(IntelligenceMessage.id.in_(sorted(source_message_ids)))
            .all()
        )
        source_name_by_message_id = {int(message_id): _safe_text(source_name) for message_id, source_name in source_rows}

    feedback_horizons = [feedback_horizon_days] if feedback_horizon_days else None
    learning_feedback = build_hunter_learning_feedback(db, lookback_days=180, min_samples=2, max_items=6, horizons=feedback_horizons)
    for card in evidence_cards:
        source_names = list(
            dict.fromkeys(
                source_name_by_message_id.get(int(message_id))
                for message_id in (card.get("source_message_ids") or [])
                if source_name_by_message_id.get(int(message_id))
            )
        )
        rank_meta = summarize_learning_rank(
            learning_feedback,
            category=card.get("category"),
            event_type=card.get("event_type"),
            sources=source_names,
        )
        card.update(rank_meta)
        card["source_names"] = source_names
        _finalize_evidence_schema(card, source_names=source_names)

    for cluster in event_clusters:
        cluster.update(
            summarize_learning_rank(
                learning_feedback,
                category=cluster.get("category"),
                event_type=cluster.get("event_type"),
                sources=cluster.get("sources") or [],
            )
        )

    return {
        "summary": {
            "message_count": message_count,
            "evidence_count": len(evidence_cards),
            "event_cluster_count": len(event_clusters),
            "multi_source_event_count": sum(1 for item in event_clusters if item.get("is_multi_source")),
        },
        "messages": message_payload,
        "evidence_cards": evidence_cards,
        "event_clusters": event_clusters,
        "learning_feedback": learning_feedback,
    }
