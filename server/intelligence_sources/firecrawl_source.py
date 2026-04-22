"""Optional Firecrawl-backed macro search source."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from agent.services.firecrawl_service import FirecrawlService
from server.intelligence_archive import build_message_dedup_key
from server.intelligence_sources.base import IntelligenceSourceAdapter, SourceContext, SourceFetchResult, env_bool, env_int

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class FirecrawlQueryDefinition:
    key: str
    query: str
    category: str
    sources: tuple[str, ...] = ("news",)
    tbs: str | None = None
    location: str | None = None
    country: str | None = None
    region: str = "global"
    language: str = "en"
    limit: int = 3
    scrape_markdown: bool = False


DEFAULT_FIRECRAWL_QUERIES: tuple[FirecrawlQueryDefinition, ...] = (
    FirecrawlQueryDefinition(
        key="firecrawl_fed_liquidity",
        query="site:federalreserve.gov OR site:home.treasury.gov latest Fed liquidity policy funding market statement",
        category="macro_search",
        sources=("news", "web"),
        tbs="sbd:1,qdr:w",
        country="US",
        region="us",
        limit=3,
    ),
    FirecrawlQueryDefinition(
        key="firecrawl_us_macro",
        query="site:bls.gov OR site:bea.gov latest CPI PCE GDP payroll economic release",
        category="macro_search",
        sources=("news", "web"),
        tbs="sbd:1,qdr:w",
        country="US",
        region="us",
        limit=3,
    ),
    FirecrawlQueryDefinition(
        key="firecrawl_china_policy",
        query="site:pbc.gov.cn OR site:gov.cn 中国 货币 政策 财政 政策 最新 发布",
        category="china_policy_search",
        sources=("news", "web"),
        tbs="sbd:1,qdr:w",
        country="CN",
        region="cn",
        language="zh",
        limit=3,
    ),
)


def _load_query_definitions() -> list[FirecrawlQueryDefinition]:
    raw = os.getenv("INTEL_SOURCE_FIRECRAWL_QUERIES_JSON", "").strip()
    if not raw:
        return list(DEFAULT_FIRECRAWL_QUERIES)

    try:
        data = json.loads(raw)
    except Exception as exc:
        logger.warning("Failed to parse INTEL_SOURCE_FIRECRAWL_QUERIES_JSON: %s", exc)
        return list(DEFAULT_FIRECRAWL_QUERIES)

    queries: list[FirecrawlQueryDefinition] = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "").strip()
        query = str(item.get("query") or "").strip()
        category = str(item.get("category") or "firecrawl_search").strip()
        if not key or not query:
            continue
        sources = item.get("sources") or ["news"]
        if isinstance(sources, str):
            sources = [part.strip() for part in sources.replace(";", ",").split(",") if part.strip()]
        queries.append(
            FirecrawlQueryDefinition(
                key=key,
                query=query,
                category=category,
                sources=tuple(str(value).strip() for value in sources if str(value).strip()) or ("news",),
                tbs=str(item.get("tbs") or "").strip() or None,
                location=str(item.get("location") or "").strip() or None,
                country=str(item.get("country") or "").strip() or None,
                region=str(item.get("region") or "global").strip(),
                language=str(item.get("language") or "en").strip(),
                limit=max(1, int(item.get("limit") or 3)),
                scrape_markdown=str(item.get("scrape_markdown") or "").strip().lower() in {"1", "true", "yes", "on"},
            )
        )
    return queries or list(DEFAULT_FIRECRAWL_QUERIES)


class FirecrawlIntelligenceSource(IntelligenceSourceAdapter):
    key = "firecrawl"
    label = "Firecrawl Macro Search"

    def __init__(self, *, enabled: bool = True):
        super().__init__(enabled=enabled)
        self.service = FirecrawlService()
        self.queries = _load_query_definitions()
        self.timeout_ms = env_int("INTEL_SOURCE_FIRECRAWL_TIMEOUT_MS", 30000, minimum=3000)
        self.max_age_ms = env_int("INTEL_SOURCE_FIRECRAWL_MAX_AGE_MS", 172800000, minimum=0)
        self.max_content_chars = env_int("INTEL_SOURCE_FIRECRAWL_MAX_CONTENT_CHARS", 1200, minimum=120)
        self.default_scrape_markdown = env_bool("INTEL_SOURCE_FIRECRAWL_SCRAPE_MARKDOWN", False)
        self.max_queries_per_cycle = env_int("INTEL_SOURCE_FIRECRAWL_MAX_QUERIES_PER_CYCLE", len(self.queries), minimum=1)
        self.max_estimated_credits_per_cycle = env_int("INTEL_SOURCE_FIRECRAWL_MAX_ESTIMATED_CREDITS_PER_CYCLE", 12, minimum=1)
        raw_allowed_keys = (os.getenv("INTEL_SOURCE_FIRECRAWL_ALLOWED_QUERY_KEYS") or "").strip()
        self.allowed_query_keys = {
            part.strip()
            for part in raw_allowed_keys.replace(";", ",").split(",")
            if part.strip()
        }

    def describe(self) -> dict[str, Any]:
        data = super().describe()
        data.update(
            {
                "available": self.service.is_available,
                "query_count": len(self.queries),
                "queries": [item.key for item in self.queries],
                "max_queries_per_cycle": self.max_queries_per_cycle,
                "max_estimated_credits_per_cycle": self.max_estimated_credits_per_cycle,
                "allowed_query_keys": sorted(self.allowed_query_keys),
            }
        )
        return data

    def _build_message(
        self,
        *,
        query_def: FirecrawlQueryDefinition,
        item: dict[str, Any],
        fetched_at: datetime,
        rank: int,
    ) -> dict[str, Any]:
        title = str(item.get("title") or "").strip()
        description = str(item.get("description") or "").strip()
        content = str(item.get("content") or description or title).strip()
        if len(content) > self.max_content_chars:
            content = content[: self.max_content_chars - 3] + "..."
        url = str(item.get("url") or "").strip() or None
        metadata = item.get("metadata") or {}
        published_at = (
            item.get("published_at")
            or metadata.get("publishedTime")
            or metadata.get("publishedAt")
            or None
        )
        message = {
            "role": f"firecrawl:{query_def.key}",
            "source_type": "firecrawl_search_result",
            "source_name": "firecrawl",
            "category": query_def.category,
            "query_text": query_def.query,
            "title": title,
            "content": content,
            "summary": content[:320] if content else title,
            "url": url,
            "external_id": url or f"{query_def.key}:{title}",
            "published_at": published_at,
            "fetched_at": fetched_at,
            "importance_score": max(0.0, float(query_def.limit - rank + 1)),
            "metadata": {
                "query_key": query_def.key,
                "search_sources": list(query_def.sources),
                "result_rank": rank,
                "source_kind": item.get("source_kind"),
                "source_tier": "ai_search_assist",
                "region": query_def.region,
                "language": query_def.language,
                "firecrawl_metadata": metadata,
            },
            "payload": {
                "query": query_def.query,
                "item": item,
            },
        }
        message["dedup_key"] = build_message_dedup_key(message)
        return message

    def collect(self, db, context: SourceContext) -> SourceFetchResult:
        if not self.service.is_available:
            return SourceFetchResult(
                source_key=self.key,
                stats={"skipped": "missing_api_key"},
            )

        messages: list[dict[str, Any]] = []
        search_calls = 0
        estimated_credits = 0.0
        skipped_queries: dict[str, str] = {}

        for query_def in self.queries:
            if self.allowed_query_keys and query_def.key not in self.allowed_query_keys:
                skipped_queries[query_def.key] = "not_allowed"
                continue
            if search_calls >= self.max_queries_per_cycle:
                skipped_queries[query_def.key] = "max_queries_per_cycle"
                continue
            search_calls += 1
            scrape_markdown = self.default_scrape_markdown or query_def.scrape_markdown
            next_cost = self.service.estimate_search_credits(
                limit=query_def.limit,
                sources=query_def.sources,
                scrape_markdown=scrape_markdown,
            )
            if estimated_credits + next_cost > self.max_estimated_credits_per_cycle:
                skipped_queries[query_def.key] = "max_estimated_credits_per_cycle"
                continue
            bundle = self.service.search_bundle(
                query=query_def.query,
                freshness="day" if query_def.tbs and "qdr:d" in query_def.tbs else "week",
                limit=query_def.limit,
                sources=query_def.sources,
                tbs=query_def.tbs,
                location=query_def.location,
                country=query_def.country,
                timeout_ms=self.timeout_ms,
                scrape_markdown=scrape_markdown,
                max_age_ms=self.max_age_ms,
            )
            fetched_at = datetime.fromisoformat(str(bundle.get("fetched_at")))
            results = bundle.get("results") or []
            for index, item in enumerate(results, start=1):
                if not isinstance(item, dict):
                    continue
                messages.append(
                    self._build_message(
                        query_def=query_def,
                        item=item,
                        fetched_at=fetched_at,
                        rank=index,
                    )
                )

            estimated_credits += next_cost

        return SourceFetchResult(
            source_key=self.key,
            messages=messages,
            stats={
                "query_count": len(self.queries),
                "search_calls": search_calls,
                "estimated_credits": estimated_credits,
                "skipped_queries": skipped_queries,
            },
        )
