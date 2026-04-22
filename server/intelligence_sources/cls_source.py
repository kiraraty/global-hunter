"""CLS telegraph source adapter."""
from __future__ import annotations

import logging

from agent.services.cls_service import CLSService
from server.intelligence_archive import build_message_dedup_key, query_recent_cls_telegraphs
from server.intelligence_sources.base import IntelligenceSourceAdapter, SourceContext, SourceFetchResult, utc_now_naive

logger = logging.getLogger(__name__)


class CLSIntelligenceSource(IntelligenceSourceAdapter):
    key = "cls"
    label = "财联社电报"

    def collect(self, db, context: SourceContext) -> SourceFetchResult:
        cached = query_recent_cls_telegraphs(
            db,
            lookback_minutes=max(1, min(context.interval_seconds // 60, 20)),
            limit=context.cls_limit,
        )
        if cached:
            logger.debug("[IntelCollector] skip CLS fetch due to recent archive hit count=%s", len(cached))
            return SourceFetchResult(
                source_key=self.key,
                stats={"cached_hit_count": len(cached), "skipped": "recent_archive_hit"},
            )

        telegraphs = CLSService().fetch_telegraphs(context.cls_limit) or []
        messages: list[dict] = []
        fetched_at = utc_now_naive()

        for item in telegraphs:
            title = str(item.get("title") or "").strip()
            content = str(item.get("content") or "").strip()
            message = {
                "role": "telegraph",
                "source_type": "cls_telegraph",
                "source_name": "cls",
                "category": "telegraph",
                "query_text": None,
                "title": title,
                "content": content,
                "summary": content[:320] if content else title,
                "url": None,
                "external_id": str(item.get("ctime") or title),
                "published_at": item.get("published_at") or item.get("ctime"),
                "fetched_at": fetched_at,
                "importance_score": item.get("total_score"),
                "metadata": {
                    "official_level": item.get("official_level"),
                    "subjects": item.get("subjects") or [],
                    "time": item.get("time"),
                    "source_tier": "market_telegraph",
                    "region": "cn",
                },
                "payload": item,
            }
            message["dedup_key"] = build_message_dedup_key(message)
            messages.append(message)

        return SourceFetchResult(
            source_key=self.key,
            messages=messages,
            stats={"fetched_count": len(telegraphs)},
        )
