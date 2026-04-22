"""Source registry for intelligence archive collection."""
from __future__ import annotations

import os

from server.intelligence_sources.base import env_bool
from server.intelligence_sources.cls_source import CLSIntelligenceSource
from server.intelligence_sources.firecrawl_source import FirecrawlIntelligenceSource
from server.intelligence_sources.rss_source import RSSIntelligenceSource


def build_intelligence_sources():
    sources = [
        CLSIntelligenceSource(
            enabled=env_bool(["INTEL_SOURCE_CLS_ENABLED", "INTEL_ARCHIVE_CLS_ENABLED"], True),
        ),
        RSSIntelligenceSource(
            enabled=env_bool(["INTEL_SOURCE_RSS_ENABLED", "INTEL_ARCHIVE_RSS_ENABLED"], True),
        ),
        FirecrawlIntelligenceSource(
            enabled=env_bool("INTEL_SOURCE_FIRECRAWL_ENABLED", bool((os.getenv("FIRECRAWL_API_KEY") or "").strip())),
        ),
    ]
    return [source for source in sources if source.enabled]
