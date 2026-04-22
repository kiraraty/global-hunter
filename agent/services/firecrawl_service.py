"""Firecrawl search and scrape helpers for difficult web sources."""
from __future__ import annotations

import logging
import math
import os
from datetime import datetime
from typing import Any, Iterable

import requests

logger = logging.getLogger(__name__)


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _normalize_sources(value: Iterable[str] | str | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = value.replace(";", ",").split(",")
        return [part.strip() for part in parts if part.strip()]
    normalized: list[str] = []
    for item in value:
        text = str(item).strip()
        if text:
            normalized.append(text)
    return normalized


class FirecrawlService:
    """Thin wrapper around Firecrawl v2 search/scrape endpoints."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None):
        self.api_key = (api_key or os.getenv("FIRECRAWL_API_KEY") or "").strip()
        self.base_url = (base_url or os.getenv("FIRECRAWL_API_BASE_URL") or "https://api.firecrawl.dev/v2").rstrip("/")

    @property
    def is_available(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def estimate_search_credits(
        *,
        limit: int,
        sources: Iterable[str] | str | None = None,
        scrape_markdown: bool = False,
    ) -> int:
        normalized_sources = _normalize_sources(sources) or ["news"]
        base_cost = math.ceil(max(1, int(limit)) * max(1, len(normalized_sources)) / 10) * 2
        return int(base_cost + (max(1, int(limit)) if scrape_markdown else 0))

    @staticmethod
    def _normalize_search_item(item: dict[str, Any], *, source_kind: str) -> dict[str, Any]:
        metadata = item.get("metadata") or {}
        title = str(item.get("title") or metadata.get("title") or "").strip()
        description = str(item.get("description") or metadata.get("description") or "").strip()
        markdown = str(item.get("markdown") or "").strip()
        summary = str(item.get("summary") or "").strip()
        content = markdown or summary or description
        return {
            "title": title,
            "description": description,
            "url": str(item.get("url") or metadata.get("sourceURL") or "").strip(),
            "content": content,
            "markdown": markdown,
            "summary": summary,
            "metadata": metadata,
            "source_kind": source_kind,
            "published_at": (
                metadata.get("publishedTime")
                or metadata.get("publishedAt")
                or item.get("published_at")
                or item.get("publishedAt")
            ),
        }

    def search(
        self,
        *,
        query: str,
        limit: int = 5,
        sources: Iterable[str] | str | None = None,
        categories: list[dict[str, Any]] | None = None,
        tbs: str | None = None,
        location: str | None = None,
        country: str | None = None,
        timeout_ms: int = 30000,
        scrape_markdown: bool = False,
        max_age_ms: int = 172800000,
        only_main_content: bool = True,
        ignore_invalid_urls: bool = True,
    ) -> dict[str, Any]:
        if not self.is_available:
            return {
                "success": False,
                "query": query,
                "results": [],
                "error": "missing_api_key",
                "fetched_at": datetime.now().isoformat(),
            }

        normalized_sources = _normalize_sources(sources) or ["news"]
        payload: dict[str, Any] = {
            "query": query,
            "limit": max(1, int(limit)),
            "sources": normalized_sources,
            "timeout": max(1000, int(timeout_ms)),
            "ignoreInvalidURLs": bool(ignore_invalid_urls),
        }
        if categories:
            payload["categories"] = categories
        if tbs:
            payload["tbs"] = tbs
        if location:
            payload["location"] = location
        if country:
            payload["country"] = country
        if scrape_markdown:
            payload["scrapeOptions"] = {
                "formats": ["markdown"],
                "onlyMainContent": bool(only_main_content),
                "maxAge": max(0, int(max_age_ms)),
                "timeout": max(1000, int(timeout_ms)),
                "proxy": "auto",
            }

        try:
            response = requests.post(
                f"{self.base_url}/search",
                headers=self._headers(),
                json=payload,
                timeout=max(5, min(120, int(timeout_ms / 1000) + 5)),
            )
            response.raise_for_status()
            raw = response.json()
        except Exception as exc:
            logger.warning("Firecrawl search failed query=%s error=%s", query, exc)
            return {
                "success": False,
                "query": query,
                "results": [],
                "error": str(exc),
                "fetched_at": datetime.now().isoformat(),
            }

        data = raw.get("data") or {}
        grouped_results: dict[str, list[dict[str, Any]]] = {}
        flat_results: list[dict[str, Any]] = []
        for source_kind, items in data.items():
            normalized_items = [
                self._normalize_search_item(item, source_kind=source_kind)
                for item in items or []
                if isinstance(item, dict)
            ]
            grouped_results[source_kind] = normalized_items
            flat_results.extend(normalized_items)

        return {
            "success": bool(raw.get("success", True)),
            "query": query,
            "results": flat_results,
            "grouped_results": grouped_results,
            "sources": normalized_sources,
            "scrape_markdown": scrape_markdown,
            "fetched_at": datetime.now().isoformat(),
            "raw": raw,
        }

    def search_bundle(
        self,
        *,
        query: str,
        freshness: str = "week",
        limit: int = 5,
        sources: Iterable[str] | str | None = None,
        categories: list[dict[str, Any]] | None = None,
        tbs: str | None = None,
        location: str | None = None,
        country: str | None = None,
        timeout_ms: int = 30000,
        scrape_markdown: bool = False,
        max_age_ms: int = 172800000,
        answer_chars: int = 900,
    ) -> dict[str, Any]:
        response = self.search(
            query=query,
            limit=limit,
            sources=sources,
            categories=categories,
            tbs=tbs,
            location=location,
            country=country,
            timeout_ms=timeout_ms,
            scrape_markdown=scrape_markdown,
            max_age_ms=max_age_ms,
        )
        normalized_results: list[dict[str, Any]] = []
        for index, item in enumerate(response.get("results") or [], start=1):
            if not isinstance(item, dict):
                continue
            normalized_results.append(
                {
                    "title": _safe_text(item.get("title")),
                    "url": _safe_text(item.get("url")),
                    "content": _safe_text(item.get("content") or item.get("summary") or item.get("description")),
                    "score": round(max(0.05, 1.0 - 0.1 * (index - 1)), 3),
                    "published_date": item.get("published_at"),
                    "source_kind": item.get("source_kind"),
                    "metadata": item.get("metadata") or {},
                }
            )

        answer_parts: list[str] = []
        for item in normalized_results[:3]:
            title = _safe_text(item.get("title"))
            content = _safe_text(item.get("content"))
            if title and content:
                answer_parts.append(f"{title}: {content[:220]}")
            elif title:
                answer_parts.append(title)
            elif content:
                answer_parts.append(content[:220])

        answer = "\n".join(part for part in answer_parts if part).strip()
        if len(answer) > answer_chars:
            answer = answer[: answer_chars - 3].rstrip() + "..."

        normalized_sources = _normalize_sources(sources) or ["news"]
        return {
            "provider": "firecrawl",
            "query": query,
            "freshness": freshness,
            "answer": answer,
            "results": normalized_results,
            "fetched_at": response.get("fetched_at") or datetime.now().isoformat(),
            "success": response.get("success", False),
            "error": response.get("error"),
            "sources": normalized_sources,
            "scrape_markdown": scrape_markdown,
            "estimated_credits": self.estimate_search_credits(
                limit=limit,
                sources=normalized_sources,
                scrape_markdown=scrape_markdown,
            ),
        }

    def scrape(
        self,
        *,
        url: str,
        formats: list[Any] | None = None,
        timeout_ms: int = 30000,
        max_age_ms: int = 172800000,
        only_main_content: bool = True,
        wait_for: int | None = None,
        location: dict[str, Any] | None = None,
        actions: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if not self.is_available:
            return {
                "success": False,
                "url": url,
                "data": {},
                "error": "missing_api_key",
                "fetched_at": datetime.now().isoformat(),
            }

        payload: dict[str, Any] = {
            "url": url,
            "formats": formats or ["markdown"],
            "onlyMainContent": bool(only_main_content),
            "maxAge": max(0, int(max_age_ms)),
            "timeout": max(1000, int(timeout_ms)),
            "proxy": "auto",
        }
        if wait_for is not None:
            payload["waitFor"] = max(0, int(wait_for))
        if location:
            payload["location"] = location
        if actions:
            payload["actions"] = actions

        try:
            response = requests.post(
                f"{self.base_url}/scrape",
                headers=self._headers(),
                json=payload,
                timeout=max(5, min(120, int(timeout_ms / 1000) + 5)),
            )
            response.raise_for_status()
            raw = response.json()
        except Exception as exc:
            logger.warning("Firecrawl scrape failed url=%s error=%s", url, exc)
            return {
                "success": False,
                "url": url,
                "data": {},
                "error": str(exc),
                "fetched_at": datetime.now().isoformat(),
            }

        return {
            "success": bool(raw.get("success", True)),
            "url": url,
            "data": raw.get("data") or {},
            "raw": raw,
            "fetched_at": datetime.now().isoformat(),
        }
