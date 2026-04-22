"""Shared thesis spec normalization and fallback derivation for Global Hunter."""
from __future__ import annotations

import json
import re
from typing import Any

from server.models import GlobalHunterRun

_SENTENCE_SPLIT_RE = re.compile(r"[。；;!?！？\n]+")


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


def _safe_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _truncate(text: Any, limit: int = 220) -> str:
    raw = _safe_text(text)
    if len(raw) <= limit:
        return raw
    return raw[: limit - 3] + "..."


def _dedupe_strings(values: list[Any], *, limit: int = 6) -> list[str]:
    rows: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _safe_text(value)
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        rows.append(text)
        if len(rows) >= limit:
            break
    return rows


def _first_sentence(text: Any) -> str:
    raw = _safe_text(text)
    if not raw:
        return ""
    for part in _SENTENCE_SPLIT_RE.split(raw):
        part = part.strip(" ,，:：")
        if part:
            return _truncate(part, 180)
    return _truncate(raw, 180)


def _extract_watch_items(items: list[Any]) -> list[str]:
    rows: list[str] = []
    for item in items:
        if isinstance(item, dict):
            label = _safe_text(item.get("item") or item.get("signal"))
            why = _safe_text(item.get("why") or item.get("meaning"))
            threshold = _safe_text(item.get("threshold"))
            if label and why:
                rows.append(f"{label}: {why}")
            elif label and threshold:
                rows.append(f"{label}: {threshold}")
            elif label:
                rows.append(label)
        else:
            rows.append(_safe_text(item))
    return _dedupe_strings(rows, limit=8)


def _extract_risk_triggers(items: list[Any]) -> list[str]:
    rows: list[str] = []
    for item in items:
        if isinstance(item, dict):
            signal = _safe_text(item.get("signal") or item.get("item"))
            meaning = _safe_text(item.get("meaning") or item.get("why"))
            threshold = _safe_text(item.get("threshold"))
            if signal and meaning:
                rows.append(f"{signal}: {meaning}")
            elif signal and threshold:
                rows.append(f"{signal}: {threshold}")
            elif signal:
                rows.append(signal)
        else:
            rows.append(_safe_text(item))
    return _dedupe_strings(rows, limit=8)


def _extract_target_assets(items: list[Any], focus_markets: list[Any]) -> list[str]:
    rows: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            rows.append(_safe_text(item))
            continue
        symbol = _safe_text(item.get("symbol"))
        name = _safe_text(item.get("name"))
        market = _safe_text(item.get("market"))
        if symbol and symbol != "N/A" and name and name != "未命名":
            rows.append(f"{symbol} {name}")
        elif symbol and symbol != "N/A":
            rows.append(symbol)
        elif name:
            rows.append(name)
        if market and market != "未标注":
            rows.append(market)
    rows.extend(_safe_text(item) for item in focus_markets)
    return _dedupe_strings(rows, limit=6)


def _fallback_expected_path(action: str, regime: str, summary: str) -> str:
    action_key = _safe_text(action).lower()
    regime_key = _safe_text(regime).lower()
    if action_key == "buy":
        return "基准路径偏向风险资产维持相对强势，等待更多确认信号后再扩大进攻仓位。"
    if action_key == "sell":
        return "基准路径偏向防御和降波动，若风险信号继续扩散则进一步收缩风险敞口。"
    if regime_key in {"risk_off", "liquidity_crunch", "inflation_shock"}:
        return "基准路径偏向防御主导，风险资产反弹更适合作为观察而非追高。"
    if regime_key in {"risk_on", "policy_put"}:
        return "基准路径偏向风险偏好修复，但需要跟踪利率和政策是否继续配合。"
    if summary:
        return _truncate(summary, 160)
    return "基准路径仍需等待更多跨市场信号确认。"


def normalize_thesis_spec(
    raw_thesis_spec: dict[str, Any] | None,
    *,
    summary: Any = None,
    reasoning: Any = None,
    regime: Any = None,
    action: Any = None,
    tradable: list[Any] | None = None,
    watch_items: list[Any] | None = None,
    risk_triggers: list[Any] | None = None,
    planner: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = raw_thesis_spec if isinstance(raw_thesis_spec, dict) else {}
    planner = planner if isinstance(planner, dict) else {}
    tradable = tradable or []
    watch_items = watch_items or []
    risk_triggers = risk_triggers or []

    watch_rows = _extract_watch_items(watch_items)
    trigger_rows = _extract_risk_triggers(risk_triggers)
    target_assets = _extract_target_assets(tradable, planner.get("focus_markets") or [])

    core_thesis = (
        _safe_text(payload.get("core_thesis"))
        or _safe_text(summary)
        or _first_sentence(reasoning)
        or "当前结论仍以观察为主，需要更多证据确认。"
    )
    thesis_type = _safe_text(payload.get("thesis_type")) or _safe_text(regime) or "macro"
    expected_path = (
        _safe_text(payload.get("expected_path"))
        or _fallback_expected_path(_safe_text(action), thesis_type, core_thesis)
    )
    key_drivers = _dedupe_strings(
        _safe_list(payload.get("key_drivers")) + watch_rows[:4],
        limit=6,
    )
    invalidations = _dedupe_strings(
        _safe_list(payload.get("invalidations")) + trigger_rows[:4],
        limit=6,
    )
    monitor_signals = _dedupe_strings(
        _safe_list(payload.get("monitor_signals")) + watch_rows + trigger_rows,
        limit=8,
    )
    time_window = _safe_text(payload.get("time_window")) or _safe_text(planner.get("horizon")) or ""
    targets = _dedupe_strings(_safe_list(payload.get("target_assets")) + target_assets, limit=6)

    if not key_drivers and planner.get("watch_dimensions"):
        key_drivers = _dedupe_strings(planner.get("watch_dimensions") or [], limit=6)
    invalidations_source = "llm"
    if not invalidations:
        fallback_invalidations = [
            "关键监控信号与当前判断方向相反",
            "核心驱动资产未形成跨市场跟随",
        ]
        invalidations = _dedupe_strings(fallback_invalidations, limit=4)
        invalidations_source = "fallback"

    return {
        "core_thesis": _truncate(core_thesis, 320),
        "thesis_type": thesis_type or "macro",
        "expected_path": _truncate(expected_path, 220),
        "key_drivers": key_drivers,
        "invalidations": invalidations,
        "invalidations_source": invalidations_source,
        "time_window": time_window,
        "target_assets": targets,
        "monitor_signals": monitor_signals,
    }


def thesis_spec_for_run(run: GlobalHunterRun) -> dict[str, Any]:
    planner = _safe_json_loads(getattr(run, "planner_json", None), {})
    tradable = _safe_json_loads(getattr(run, "tradable_json", None), [])
    watch_items = _safe_json_loads(getattr(run, "watch_items_json", None), [])
    risk_triggers = _safe_json_loads(getattr(run, "risk_triggers_json", None), [])
    stored = _safe_json_loads(getattr(run, "thesis_spec_json", None), {})
    return normalize_thesis_spec(
        stored,
        summary=getattr(run, "llm_summary", None),
        reasoning=getattr(run, "llm_reasoning", None),
        regime=getattr(run, "llm_regime", None),
        action=getattr(run, "llm_action", None),
        tradable=tradable,
        watch_items=watch_items,
        risk_triggers=risk_triggers,
        planner=planner,
    )
