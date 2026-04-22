"""Pluggable source adapters for intelligence archive collection."""

from server.intelligence_sources.base import IntelligenceSourceAdapter, SourceContext, SourceFetchResult
from server.intelligence_sources.cls_source import CLSIntelligenceSource
from server.intelligence_sources.firecrawl_source import FirecrawlIntelligenceSource
from server.intelligence_sources.registry import build_intelligence_sources
from server.intelligence_sources.rss_source import RSSIntelligenceSource

__all__ = [
    "CLSIntelligenceSource",
    "FirecrawlIntelligenceSource",
    "IntelligenceSourceAdapter",
    "RSSIntelligenceSource",
    "SourceContext",
    "SourceFetchResult",
    "build_intelligence_sources",
]
