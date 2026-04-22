"""Shared types and helpers for archive intelligence sources."""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

from sqlalchemy.orm import Session

_FALSE_VALUES = {"0", "false", "no", "off"}


def env_bool(names: str | Sequence[str], default: bool) -> bool:
    candidates = [names] if isinstance(names, str) else list(names)
    for name in candidates:
        value = os.getenv(name)
        if value is not None:
            return value.strip().lower() not in _FALSE_VALUES
    return default


def env_int(names: str | Sequence[str], default: int, *, minimum: int | None = None) -> int:
    candidates = [names] if isinstance(names, str) else list(names)
    value = None
    for name in candidates:
        raw = os.getenv(name)
        if raw is not None:
            value = raw
            break
    try:
        parsed = int(value) if value is not None else int(default)
    except Exception:
        parsed = int(default)
    if minimum is not None:
        parsed = max(minimum, parsed)
    return parsed


def parse_iso_like(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value
    text = str(value).strip()
    if not text:
        return None
    candidate = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError:
        return None


def utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


@dataclass(slots=True)
class SourceContext:
    interval_seconds: int
    cls_limit: int
    rss_timeout_seconds: int = 15


@dataclass(slots=True)
class SourceFetchResult:
    source_key: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


class IntelligenceSourceAdapter(ABC):
    key = "source"
    label = "Source"

    def __init__(self, *, enabled: bool = True):
        self.enabled = enabled

    def describe(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "enabled": self.enabled,
        }

    @abstractmethod
    def collect(self, db: Session, context: SourceContext) -> SourceFetchResult:
        raise NotImplementedError
