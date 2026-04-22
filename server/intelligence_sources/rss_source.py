"""RSS and Atom source adapter."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from typing import Any
from xml.etree import ElementTree

import requests

from server.intelligence_archive import build_rss_message
from server.intelligence_sources.base import IntelligenceSourceAdapter, SourceContext, SourceFetchResult, env_bool, parse_iso_like

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RSSFeedDefinition:
    name: str
    url: str
    category: str = "rss"
    source_tier: str = "secondary_media"
    region: str = "global"
    language: str = "en"
    tags: tuple[str, ...] = ()
    enabled: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


DEFAULT_RSS_FEEDS: tuple[RSSFeedDefinition, ...] = (
    RSSFeedDefinition(
        name="cnbc",
        url="https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664",
        category="macro_media",
        source_tier="secondary_media",
        region="global",
        language="en",
        tags=("macro", "equity", "media"),
    ),
    RSSFeedDefinition(
        name="fed_press",
        url="https://www.federalreserve.gov/feeds/press_all.xml",
        category="policy_official",
        source_tier="primary_official",
        region="us",
        language="en",
        tags=("fed", "policy", "official"),
    ),
    RSSFeedDefinition(
        name="fed_speeches",
        url="https://www.federalreserve.gov/feeds/speeches.xml",
        category="policy_official",
        source_tier="primary_official",
        region="us",
        language="en",
        tags=("fed", "speech", "official"),
    ),
    RSSFeedDefinition(
        name="bls_latest",
        url="https://www.bls.gov/feed/bls_latest.rss",
        category="data_official",
        source_tier="primary_official",
        region="us",
        language="en",
        tags=("macro", "data", "bls", "official"),
    ),
    RSSFeedDefinition(
        name="ecb_press",
        url="https://www.ecb.europa.eu/rss/press.html",
        category="policy_official",
        source_tier="primary_official",
        region="eu",
        language="en",
        tags=("ecb", "policy", "official"),
    ),
    RSSFeedDefinition(
        name="ecb_statpress",
        url="https://www.ecb.europa.eu/rss/statpress.html",
        category="data_official",
        source_tier="primary_official",
        region="eu",
        language="en",
        tags=("ecb", "data", "official"),
    ),
    RSSFeedDefinition(
        name="coindesk",
        url="https://www.coindesk.com/arc/outboundfeeds/rss/",
        category="crypto_media",
        source_tier="secondary_media",
        region="global",
        language="en",
        tags=("crypto", "media"),
    ),
)


def _coerce_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() not in {"0", "false", "no", "off"}


def _parse_rss_datetime(value: str | None) -> Any:
    text = (value or "").strip()
    if not text:
        return None
    parsed = parse_iso_like(text)
    if parsed is not None:
        return parsed
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is not None:
            return dt.astimezone().replace(tzinfo=None)
        return dt
    except Exception:
        return None


def _find_text(node: ElementTree.Element, paths: list[str]) -> str:
    for path in paths:
        found = node.findtext(path)
        if found:
            return found.strip()
    return ""


def _normalize_feed_item(item: dict[str, Any]) -> RSSFeedDefinition | None:
    if not isinstance(item, dict):
        return None
    url = str(item.get("url") or "").strip()
    name = str(item.get("name") or "").strip()
    if not url or not name:
        return None

    tags = item.get("tags") or ()
    if isinstance(tags, str):
        tags = [part.strip() for part in tags.split(",") if part.strip()]

    metadata = item.get("metadata") or {}
    if not isinstance(metadata, dict):
        metadata = {}

    return RSSFeedDefinition(
        name=name,
        url=url,
        category=str(item.get("category") or "rss").strip(),
        source_tier=str(item.get("source_tier") or "secondary_media").strip(),
        region=str(item.get("region") or "global").strip(),
        language=str(item.get("language") or "en").strip(),
        tags=tuple(str(tag).strip() for tag in tags if str(tag).strip()),
        enabled=_coerce_bool(item.get("enabled"), True),
        metadata=metadata,
    )


def _parse_feed_json(raw: str, *, label: str) -> list[RSSFeedDefinition]:
    try:
        data = json.loads(raw)
    except Exception as exc:
        logger.warning("Failed to parse %s: %s", label, exc)
        return []

    feeds: list[RSSFeedDefinition] = []
    for item in data if isinstance(data, list) else []:
        normalized = _normalize_feed_item(item)
        if normalized is not None:
            feeds.append(normalized)
    return feeds


def _dedupe_feeds(feeds: list[RSSFeedDefinition]) -> list[RSSFeedDefinition]:
    deduped: list[RSSFeedDefinition] = []
    seen: set[tuple[str, str]] = set()
    for feed in feeds:
        if not feed.enabled:
            continue
        key = (feed.name, feed.url)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(feed)
    return deduped


def load_rss_feeds() -> list[RSSFeedDefinition]:
    include_defaults = env_bool("INTEL_RSS_INCLUDE_DEFAULTS", True)
    base_feeds = list(DEFAULT_RSS_FEEDS) if include_defaults else []

    override_raw = os.getenv("INTEL_RSS_FEEDS_JSON", "").strip()
    if override_raw:
        override_feeds = _parse_feed_json(override_raw, label="INTEL_RSS_FEEDS_JSON")
        if override_feeds:
            base_feeds = override_feeds
        else:
            logger.warning("INTEL_RSS_FEEDS_JSON is set but produced no valid feeds, falling back to defaults")

    extra_raw = os.getenv("INTEL_RSS_EXTRA_FEEDS_JSON", "").strip()
    if extra_raw:
        base_feeds.extend(_parse_feed_json(extra_raw, label="INTEL_RSS_EXTRA_FEEDS_JSON"))

    return _dedupe_feeds(base_feeds)


def _build_feed_metadata(feed: RSSFeedDefinition, feed_type: str) -> dict[str, Any]:
    metadata = {
        "feed_type": feed_type,
        "feed_url": feed.url,
        "source_tier": feed.source_tier,
        "region": feed.region,
        "language": feed.language,
        "tags": list(feed.tags),
    }
    metadata.update(feed.metadata)
    return metadata


def parse_rss_items(xml_text: str, *, feed: RSSFeedDefinition) -> list[dict[str, Any]]:
    root = ElementTree.fromstring(xml_text)
    items: list[dict[str, Any]] = []

    rss_items = root.findall(".//item")
    if rss_items:
        for item in rss_items:
            title = _find_text(item, ["title"])
            content = _find_text(item, ["description", "{http://purl.org/rss/1.0/modules/content/}encoded"])
            url = _find_text(item, ["link"])
            external_id = _find_text(item, ["guid", "link", "title"])
            published_at = _parse_rss_datetime(_find_text(item, ["pubDate"]))
            items.append(
                build_rss_message(
                    source_name=feed.name,
                    title=title,
                    content=content,
                    url=url,
                    external_id=external_id,
                    category=feed.category,
                    published_at=published_at,
                    metadata=_build_feed_metadata(feed, "rss"),
                    payload={
                        "title": title,
                        "content": content,
                        "url": url,
                        "external_id": external_id,
                        "feed_url": feed.url,
                    },
                )
            )
        return items

    ns = {"atom": "http://www.w3.org/2005/Atom"}
    atom_entries = root.findall(".//atom:entry", ns)
    for entry in atom_entries:
        title = _find_text(entry, ["{http://www.w3.org/2005/Atom}title"])
        content = _find_text(
            entry,
            [
                "{http://www.w3.org/2005/Atom}summary",
                "{http://www.w3.org/2005/Atom}content",
            ],
        )
        link = ""
        for link_node in entry.findall("{http://www.w3.org/2005/Atom}link"):
            href = (link_node.attrib.get("href") or "").strip()
            if href:
                link = href
                break
        external_id = _find_text(entry, ["{http://www.w3.org/2005/Atom}id"]) or link or title
        published_at = _parse_rss_datetime(
            _find_text(entry, ["{http://www.w3.org/2005/Atom}updated", "{http://www.w3.org/2005/Atom}published"])
        )
        items.append(
            build_rss_message(
                source_name=feed.name,
                title=title,
                content=content,
                url=link,
                external_id=external_id,
                category=feed.category,
                published_at=published_at,
                metadata=_build_feed_metadata(feed, "atom"),
                payload={
                    "title": title,
                    "content": content,
                    "url": link,
                    "external_id": external_id,
                    "feed_url": feed.url,
                },
            )
        )
    return items


class RSSIntelligenceSource(IntelligenceSourceAdapter):
    key = "rss"
    label = "RSS / Atom"

    def __init__(self, *, enabled: bool = True):
        super().__init__(enabled=enabled)
        self.feeds = load_rss_feeds()
        self.user_agent = os.getenv("INTEL_SOURCE_RSS_USER_AGENT", "global-etf-hunter/1.0 rss-collector")

    def describe(self) -> dict[str, Any]:
        data = super().describe()
        data.update(
            {
                "feed_count": len(self.feeds),
                "feeds": [feed.name for feed in self.feeds],
            }
        )
        return data

    def collect(self, db, context: SourceContext) -> SourceFetchResult:
        messages: list[dict[str, Any]] = []
        for feed in self.feeds:
            try:
                response = requests.get(
                    feed.url,
                    headers={"User-Agent": self.user_agent},
                    timeout=context.rss_timeout_seconds,
                )
                if response.status_code != 200:
                    logger.warning("[IntelCollector] RSS fetch failed source=%s status=%s", feed.name, response.status_code)
                    continue
                messages.extend(parse_rss_items(response.text, feed=feed))
            except Exception as exc:
                logger.warning("[IntelCollector] RSS fetch failed source=%s error=%s", feed.name, exc)
        return SourceFetchResult(
            source_key=self.key,
            messages=messages,
            stats={"feed_count": len(self.feeds), "feeds": [feed.name for feed in self.feeds]},
        )
