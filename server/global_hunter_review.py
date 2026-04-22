"""History comparison and post-hoc evaluation helpers for Global Hunter."""
from __future__ import annotations

import json
import logging
import math
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from typing import Any

import yfinance as yf

_logger = logging.getLogger(__name__)
from sqlalchemy import desc
from sqlalchemy.orm import Session

from server.global_hunter_thesis import thesis_spec_for_run
from server.intelligence_archive import load_hunter_archive
from server.models import GlobalHunterRun, GlobalHunterRunEvaluation

_GROWTH_PROXIES = ["SPY", "QQQ", "VWO", "KWEB"]
_DEFENSE_PROXIES = ["GLD", "XLV", "XLP", "VYM"]

# A/H 股 ETF symbol 映射：yfinance 需要特定后缀格式
_SYMBOL_ALIASES: dict[str, str] = {
    # 沪市 ETF
    "510300.SH": "510300.SS", "510500.SH": "510500.SS", "510050.SH": "510050.SS",
    "510880.SH": "510880.SS", "513100.SH": "513100.SS", "513500.SH": "513500.SS",
    "512010.SH": "512010.SS", "512100.SH": "512100.SS", "512690.SH": "512690.SS",
    "518880.SH": "518880.SS", "511010.SH": "511010.SS", "511260.SH": "511260.SS",
    "516160.SH": "516160.SS", "515790.SH": "515790.SS", "515030.SH": "515030.SS",
    # 深市 ETF
    "159915.SZ": "159915.SZ", "159919.SZ": "159919.SZ", "159901.SZ": "159901.SZ",
    "159922.SZ": "159922.SZ", "159949.SZ": "159949.SZ",
    # 港股 ETF
    "2800.HK": "2800.HK", "3115.HK": "3115.HK", "2828.HK": "2828.HK",
    "3033.HK": "3033.HK", "3067.HK": "3067.HK", "2801.HK": "2801.HK",
}


def _normalize_symbol(symbol: str) -> str:
    """统一 symbol 格式：大写化 + 交易所后缀映射。"""
    s = symbol.strip().upper()
    if s in _SYMBOL_ALIASES:
        return _SYMBOL_ALIASES[s]
    # 自动补后缀：纯 6 位数字 → 尝试 .SS / .SZ
    if len(s) == 6 and s.isdigit():
        if s.startswith(("60", "51", "56", "58", "50")):
            return f"{s}.SS"
        if s.startswith(("00", "30", "15", "16")):
            return f"{s}.SZ"
    return s


def _safe_json_loads(value: str | None, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except Exception:
        return default


def _json_text(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _float_or_none(value: Any) -> float | None:
    try:
        number = float(value)
    except Exception:
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _mean(values: list[float | None]) -> float | None:
    numbers = [float(v) for v in values if v is not None]
    if not numbers:
        return None
    return round(sum(numbers) / len(numbers), 4)


def _plan_for(run: GlobalHunterRun) -> dict[str, Any]:
    return _safe_json_loads(run.planner_json, {})


def _run_signature(run: GlobalHunterRun) -> dict[str, Any]:
    plan = _plan_for(run)
    return {
        "id": run.id,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "objective": run.user_objective,
        "action": run.llm_action,
        "confidence": run.llm_confidence,
        "summary": run.llm_summary,
        "risk_level": run.llm_risk_level,
        "regime": run.llm_regime,
        "analysis_mode": plan.get("analysis_mode"),
        "focus_markets": plan.get("focus_markets") or [],
        "watch_dimensions": plan.get("watch_dimensions") or [],
        "horizon": plan.get("horizon"),
    }


def _similarity_score(target: dict[str, Any], candidate: dict[str, Any]) -> tuple[float, list[str]]:
    score = 0.0
    reasons: list[str] = []
    if target.get("analysis_mode") and target.get("analysis_mode") == candidate.get("analysis_mode"):
        score += 3.0
        reasons.append("同分析模式")
    if target.get("action") and target.get("action") == candidate.get("action"):
        score += 2.0
        reasons.append("同动作")
    if target.get("regime") and target.get("regime") == candidate.get("regime"):
        score += 2.0
        reasons.append("同 regime")

    focus_overlap = set(target.get("focus_markets") or []).intersection(candidate.get("focus_markets") or [])
    if focus_overlap:
        score += 1.2 * len(focus_overlap)
        reasons.append(f"市场重合 {len(focus_overlap)}")

    watch_overlap = set(target.get("watch_dimensions") or []).intersection(candidate.get("watch_dimensions") or [])
    if watch_overlap:
        score += 0.8 * len(watch_overlap)
        reasons.append(f"维度重合 {len(watch_overlap)}")

    return score, reasons


def build_hunter_history_comparison(
    db: Session,
    *,
    run_id: int,
    recent_limit: int = 6,
    similar_limit: int = 5,
    distribution_lookback: int = 20,
) -> dict[str, Any]:
    target_run = db.query(GlobalHunterRun).filter(GlobalHunterRun.id == run_id).first()
    if target_run is None:
        return {}

    target = _run_signature(target_run)
    previous_runs = (
        db.query(GlobalHunterRun)
        .filter(GlobalHunterRun.status == "completed")
        .filter(GlobalHunterRun.id != run_id)
        .filter(GlobalHunterRun.created_at <= (target_run.created_at or datetime.utcnow()))
        .order_by(desc(GlobalHunterRun.created_at), desc(GlobalHunterRun.id))
        .limit(max(recent_limit * 3, distribution_lookback, 30))
        .all()
    )

    previous_signatures = [_run_signature(run) for run in previous_runs]
    recent_runs = previous_signatures[:recent_limit]

    scored = []
    for candidate in previous_signatures:
        score, reasons = _similarity_score(target, candidate)
        if score <= 0:
            continue
        scored.append({**candidate, "similarity_score": round(score, 2), "similarity_reasons": reasons})
    scored.sort(key=lambda item: (item["similarity_score"], item.get("confidence") or 0, item.get("created_at") or ""), reverse=True)
    similar_runs = scored[:similar_limit]

    sampled = previous_signatures[:distribution_lookback]
    action_counter = Counter(_safe_text(item.get("action")) or "unknown" for item in sampled)
    regime_counter = Counter(_safe_text(item.get("regime")) or "unknown" for item in sampled)

    summary_parts: list[str] = []
    if sampled:
        summary_parts.append(
            f"近 {len(sampled)} 次完成 run 中，动作分布为 "
            + " / ".join(f"{k}:{v}" for k, v in action_counter.items())
        )
        summary_parts.append(
            "regime 分布为 " + " / ".join(f"{k}:{v}" for k, v in regime_counter.items())
        )
    if similar_runs:
        top = similar_runs[0]
        summary_parts.append(
            f"最相似历史 run 为 #{top['id']}，相似原因：{'、'.join(top['similarity_reasons'])}"
        )

    return {
        "target": target,
        "recent_runs": recent_runs,
        "similar_runs": similar_runs,
        "distribution": {
            "sample_size": len(sampled),
            "actions": dict(action_counter),
            "regimes": dict(regime_counter),
        },
        "summary": "；".join(summary_parts) if summary_parts else "暂无足够历史样本",
    }


def _bucket_items(run: GlobalHunterRun, field_name: str) -> list[dict[str, Any]]:
    raw = _safe_json_loads(getattr(run, field_name) or "", [])
    return raw if isinstance(raw, list) else []


def _extract_bucket_symbols(run: GlobalHunterRun) -> dict[str, list[dict[str, Any]]]:
    return {
        "tradable": _bucket_items(run, "tradable_json"),
        "caution": _bucket_items(run, "caution_json"),
        "avoid": _bucket_items(run, "avoid_json"),
    }


def _fetch_symbol_forward_return(symbol: str, start_dt: datetime, horizon_days: int, *, _max_retries: int = 2) -> dict[str, Any]:
    normalized = _normalize_symbol(symbol)
    last_error = ""
    for attempt in range(_max_retries + 1):
        try:
            ticker = yf.Ticker(normalized)
            history = ticker.history(
                start=(start_dt.date() - timedelta(days=3)).isoformat(),
                end=(start_dt.date() + timedelta(days=max(7, int(horizon_days) + 7))).isoformat(),
                interval="1d",
                auto_adjust=True,
            )
            history = history.dropna(subset=["Close"])
            if history.empty:
                return {"symbol": symbol, "normalized_symbol": normalized, "status": "no_data"}

            rows = history.reset_index()
            rows["date"] = rows["Date"].dt.tz_localize(None) if getattr(rows["Date"].dt, "tz", None) is not None else rows["Date"]
            run_date = datetime.combine(start_dt.date(), datetime.min.time())
            target_date = run_date + timedelta(days=max(1, int(horizon_days)))

            start_rows = rows[rows["date"] >= run_date]
            if start_rows.empty:
                return {"symbol": symbol, "normalized_symbol": normalized, "status": "pending_window"}
            start_row = start_rows.iloc[0]

            end_rows = rows[rows["date"] <= target_date]
            end_rows = end_rows[end_rows["date"] >= start_row["date"]]
            if end_rows.empty:
                return {"symbol": symbol, "normalized_symbol": normalized, "status": "pending_window"}
            end_row = end_rows.iloc[-1]

            start_close = _float_or_none(start_row["Close"])
            end_close = _float_or_none(end_row["Close"])
            if start_close is None or end_close is None or start_close == 0:
                return {"symbol": symbol, "normalized_symbol": normalized, "status": "invalid_price"}

            return_pct = round((end_close / start_close - 1.0) * 100.0, 4)
            return {
                "symbol": symbol,
                "normalized_symbol": normalized,
                "status": "ok",
                "start_date": start_row["date"].date().isoformat(),
                "end_date": end_row["date"].date().isoformat(),
                "start_close": round(start_close, 4),
                "end_close": round(end_close, 4),
                "return_pct": return_pct,
            }
        except Exception as exc:
            last_error = _safe_text(exc)
            if attempt < _max_retries:
                _logger.warning("yfinance retry %d/%d for %s: %s", attempt + 1, _max_retries, normalized, last_error)
                time.sleep(1.0 * (attempt + 1))
    return {
        "symbol": symbol,
        "normalized_symbol": normalized,
        "status": "error",
        "error": last_error,
    }


def _evaluate_bucket(items: list[dict[str, Any]], start_dt: datetime, horizon_days: int, max_symbols: int = 6) -> list[dict[str, Any]]:
    # 先去重 + 截断，再并发取数
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, str):
            item = {"symbol": item}
        if not isinstance(item, dict):
            continue
        symbol = _safe_text(item.get("symbol"))
        if not symbol:
            continue
        normalized = _normalize_symbol(symbol)
        if normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(item)
        if len(deduped) >= max_symbols:
            break

    if not deduped:
        return []

    def _fetch(item: dict[str, Any]) -> dict[str, Any]:
        result = _fetch_symbol_forward_return(item.get("symbol", ""), start_dt, horizon_days)
        result["name"] = item.get("name")
        result["market"] = item.get("market")
        return result

    with ThreadPoolExecutor(max_workers=min(4, len(deduped))) as pool:
        results = list(pool.map(_fetch, deduped))
    return results


def _evaluate_proxy_bucket(symbols: list[str], start_dt: datetime, horizon_days: int) -> list[dict[str, Any]]:
    with ThreadPoolExecutor(max_workers=min(4, len(symbols))) as pool:
        futures = {pool.submit(_fetch_symbol_forward_return, s, start_dt, horizon_days): s for s in symbols}
        results = []
        for future in as_completed(futures):
            results.append(future.result())
    return results


def _alignment_for_action(action: str, tradable_mean: float | None, regime_proxy_diff: float | None) -> str:
    action = _safe_text(action).lower()

    # 如果两个关键数据源都缺失，明确标记为数据不足
    if tradable_mean is None and regime_proxy_diff is None:
        return "insufficient_data"

    if action == "buy":
        if (tradable_mean is not None and tradable_mean > 1.0) or (regime_proxy_diff is not None and regime_proxy_diff > 0.5):
            return "aligned"
        if tradable_mean is not None and tradable_mean > -1.0:
            return "mixed"
        if tradable_mean is None:
            return "insufficient_data"
        return "contradicted"
    if action == "sell":
        if (regime_proxy_diff is not None and regime_proxy_diff < -0.5) or (tradable_mean is not None and tradable_mean < -1.0):
            return "aligned"
        if tradable_mean is not None and tradable_mean < 1.0:
            return "mixed"
        if tradable_mean is None:
            return "insufficient_data"
        return "contradicted"

    tradable_value = tradable_mean or 0.0
    proxy_value = regime_proxy_diff or 0.0
    if abs(tradable_value) <= 2.0 and abs(proxy_value) <= 2.0:
        return "aligned"
    if abs(tradable_value) <= 4.0 and abs(proxy_value) <= 4.0:
        return "mixed"
    return "contradicted"


def _alignment_for_regime(regime: str, regime_proxy_diff: float | None) -> str:
    key = _safe_text(regime).lower()
    value = regime_proxy_diff
    if value is None:
        return "pending"
    if key in {"risk_on", "policy_put"}:
        if value > 0.5:
            return "aligned"
        if value > -0.5:
            return "mixed"
        return "contradicted"
    if key in {"risk_off", "liquidity_crunch", "inflation_shock"}:
        if value < -0.5:
            return "aligned"
        if value < 0.5:
            return "mixed"
        return "contradicted"
    if abs(value) <= 1.5:
        return "aligned"
    if abs(value) <= 3.0:
        return "mixed"
    return "contradicted"


def _score_label(label: str) -> float:
    return {"aligned": 1.0, "mixed": 0.5, "contradicted": 0.0, "insufficient_data": 0.25, "pending": 0.25}.get(label, 0.25)


def _safe_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _thesis_spec_for(run: GlobalHunterRun) -> dict[str, Any]:
    return thesis_spec_for_run(run)


def _top_counter(counter: Counter, limit: int = 3) -> list[dict[str, Any]]:
    rows = []
    for name, count in counter.most_common(limit):
        rows.append({"name": name, "count": count})
    return rows


def _critic_verdict(action_alignment: str, regime_alignment: str) -> str:
    if action_alignment == "insufficient_data" or regime_alignment in {"pending", "insufficient_data"}:
        has_any_signal = action_alignment not in {"insufficient_data", "pending"} or regime_alignment not in {"insufficient_data", "pending"}
        if not has_any_signal:
            return "insufficient_data"
        # 有部分信号但不完整，标记为 mixed 并在 payload 里体现
        effective_action = action_alignment if action_alignment not in {"insufficient_data", "pending"} else "mixed"
        effective_regime = regime_alignment if regime_alignment not in {"insufficient_data", "pending"} else "mixed"
        if effective_action == "contradicted" or effective_regime == "contradicted":
            return "contradicted"
        if effective_action == "aligned" and effective_regime in {"aligned", "mixed"}:
            return "aligned"
        return "mixed"
    if action_alignment == "aligned" and regime_alignment == "aligned":
        return "aligned"
    if action_alignment == "contradicted" or regime_alignment == "contradicted":
        return "contradicted"
    return "mixed"


def _build_critic_payload(
    db: Session,
    *,
    run: GlobalHunterRun,
    horizon_days: int,
    action_alignment: str,
    regime_alignment: str,
    validation_score: float,
    selection_edge: float | None,
    regime_proxy_diff: float | None,
    tradable_mean: float | None,
    avoid_mean: float | None,
    growth_mean: float | None,
    defense_mean: float | None,
) -> dict[str, Any]:
    thesis_spec = _thesis_spec_for(run)
    archive_snapshot = load_hunter_archive(
        db,
        run_id=run.id,
        include_messages=False,
        include_event_clusters=False,
        feedback_horizon_days=horizon_days,
    )
    evidence_cards = archive_snapshot.get("evidence_cards") or []

    source_tier_counter: Counter[str] = Counter()
    statement_type_counter: Counter[str] = Counter()
    event_type_counter: Counter[str] = Counter()
    category_counter: Counter[str] = Counter()
    uncertainty_counter: Counter[str] = Counter()
    rumor_flag_counter: Counter[str] = Counter()
    low_credibility_titles: list[str] = []
    fact_point_total = 0
    interpretation_point_total = 0
    sentiment_point_total = 0

    for card in evidence_cards:
        payload = card.get("payload") if isinstance(card.get("payload"), dict) else {}
        source_tier = _safe_text(card.get("source_tier") or payload.get("source_tier")) or "unknown"
        statement_type = _safe_text(card.get("statement_type") or payload.get("statement_type")) or "unknown"
        event_type = _safe_text(card.get("event_type") or payload.get("event_type")) or "unknown"
        category = _safe_text(card.get("category")) or "unknown"
        source_tier_counter[source_tier] += 1
        statement_type_counter[statement_type] += 1
        event_type_counter[event_type] += 1
        category_counter[category] += 1
        for flag in _safe_list(card.get("uncertainty_flags") or payload.get("uncertainty_flags")):
            normalized_flag = _safe_text(flag)
            if normalized_flag:
                uncertainty_counter[normalized_flag] += 1
        for flag in _safe_list(card.get("rumor_flags") or payload.get("rumor_flags")):
            normalized_flag = _safe_text(flag)
            if normalized_flag:
                rumor_flag_counter[normalized_flag] += 1
        fact_point_total += len(_safe_list(card.get("fact_points") or payload.get("fact_points")))
        interpretation_point_total += len(_safe_list(card.get("interpretation_points") or payload.get("interpretation_points")))
        sentiment_point_total += len(_safe_list(card.get("sentiment_points") or payload.get("sentiment_points")))
        credibility_score = _float_or_none(card.get("credibility_score") or payload.get("credibility_score"))
        if credibility_score is not None and credibility_score < 0.6 and card.get("title"):
            low_credibility_titles.append(str(card.get("title")))

    broken_links: list[str] = []
    if selection_edge is not None and selection_edge < 0:
        broken_links.append("推荐资产没有跑赢回避资产，selection edge 为负。")
    if (_safe_text(run.llm_action).lower() == "buy") and tradable_mean is not None and tradable_mean < 0:
        broken_links.append("偏多结论对应的 tradable 组合在验证窗口内实际下跌。")
    if (_safe_text(run.llm_action).lower() == "sell") and tradable_mean is not None and tradable_mean > 0:
        broken_links.append("偏空结论对应的 tradable 组合在验证窗口内反而上涨。")
    regime_key = _safe_text(run.llm_regime).lower()
    if regime_proxy_diff is not None:
        if regime_key in {"risk_on", "policy_put"} and regime_proxy_diff < 0:
            broken_links.append("预期 risk-on，但增长代理没有跑赢防御代理。")
        if regime_key in {"risk_off", "liquidity_crunch", "inflation_shock"} and regime_proxy_diff > 0:
            broken_links.append("预期 risk-off，但增长代理反而跑赢防御代理。")

    weak_patterns: list[str] = []
    evidence_count = len(evidence_cards)
    ai_ratio = source_tier_counter.get("ai_search", 0) / evidence_count if evidence_count else 0
    interpretation_ratio = statement_type_counter.get("interpretation", 0) / evidence_count if evidence_count else 0
    single_source_flags = uncertainty_counter.get("single_source_cluster", 0)
    ai_summary_flags = uncertainty_counter.get("ai_summary_only", 0)
    fact_density = fact_point_total / evidence_count if evidence_count else 0
    interpretation_density = interpretation_point_total / evidence_count if evidence_count else 0
    sentiment_density = sentiment_point_total / evidence_count if evidence_count else 0

    # 证据量过少，thesis 基础薄弱
    if evidence_count < 3:
        weak_patterns.append(f"证据卡仅 {evidence_count} 张，thesis 的信息基础严重不足。")
    # 单边偏差：bearish 类证据为零
    bearish_count = sum(1 for c in evidence_cards if _safe_text(c.get("direction")) == "bearish")
    bullish_count = sum(1 for c in evidence_cards if _safe_text(c.get("direction")) == "bullish")
    if evidence_count >= 3 and bullish_count > 0 and bearish_count == 0:
        weak_patterns.append("所有证据方向均为偏多，缺少反面论据，存在确认偏差风险。")
    if evidence_count >= 3 and bearish_count > 0 and bullish_count == 0:
        weak_patterns.append("所有证据方向均为偏空，缺少正面论据，存在确认偏差风险。")
    # 信息源单一：超过 60% 来自同一 category
    if evidence_count >= 3:
        top_category_count = category_counter.most_common(1)[0][1] if category_counter else 0
        if top_category_count / evidence_count >= 0.6:
            top_cat = category_counter.most_common(1)[0][0]
            weak_patterns.append(f"超过 60% 证据来自同一类别「{top_cat}」，信息来源渠道单一。")

    if ai_ratio >= 0.35:
        weak_patterns.append("证据里 AI 检索摘要占比偏高，容易把整理结果当原始事实。")
    if interpretation_ratio >= 0.45:
        weak_patterns.append("证据里「解读型」材料占比较高，说明事实层和观点层还不够分离。")
    if fact_density < 1.0:
        weak_patterns.append("平均每张证据卡的事实点不足，说明可裁决的原始信息仍然偏薄。")
    if interpretation_density > max(1.4, fact_density + 0.3):
        weak_patterns.append("解读点明显多于事实点，当前结论仍有「观点先行」的风险。")
    if sentiment_density < 0.35 and statement_type_counter.get("sentiment", 0) > 0:
        weak_patterns.append("已经识别到情绪类证据，但情绪分层还不够细，容易漏掉仓位温度变化。")
    if single_source_flags >= max(2, evidence_count // 4):
        weak_patterns.append("单源事件簇占比较高，交叉验证不够。")
    if ai_summary_flags >= max(2, evidence_count // 4):
        weak_patterns.append("AI 摘要型证据较多，建议补更多原始链接或官方源。")
    if not weak_patterns:
        weak_patterns.append("当前没有发现特别突出的结构性弱点，但仍应继续补官方源和多源交叉。")

    replay_notes = [
        f"{horizon_days} 天后，tradable 均值 {tradable_mean if tradable_mean is not None else 'N/A'}%，avoid 均值 {avoid_mean if avoid_mean is not None else 'N/A'}%。",
        f"增长代理 {growth_mean if growth_mean is not None else 'N/A'}%，防御代理 {defense_mean if defense_mean is not None else 'N/A'}%，增长-防御差 {regime_proxy_diff if regime_proxy_diff is not None else 'N/A'}%。",
    ]
    if thesis_spec.get("core_thesis"):
        replay_notes.insert(0, f"原始 thesis：{thesis_spec.get('core_thesis')}")
    if thesis_spec.get("invalidations"):
        replay_notes.append("原始证伪条件：" + " / ".join(str(item) for item in _safe_list(thesis_spec.get("invalidations"))[:3]))

    verdict = _critic_verdict(action_alignment, regime_alignment)
    return {
        "thesis_assessment": {
            "core_thesis": thesis_spec.get("core_thesis") or run.llm_summary or "",
            "thesis_type": thesis_spec.get("thesis_type") or run.llm_regime or "macro",
            "time_window": thesis_spec.get("time_window") or f"{horizon_days}d",
            "verdict": verdict,
            "broken_links": broken_links,
            "monitor_signals": _safe_list(thesis_spec.get("monitor_signals")),
            "invalidations": _safe_list(thesis_spec.get("invalidations")),
        },
        "replay": {
            "target_assets": _safe_list(thesis_spec.get("target_assets")),
            "key_drivers": _safe_list(thesis_spec.get("key_drivers")),
            "expected_path": thesis_spec.get("expected_path") or "",
            "notes": replay_notes,
        },
        "critic": {
            "validation_score": validation_score,
            "weak_patterns": weak_patterns,
            "fact_point_total": fact_point_total,
            "interpretation_point_total": interpretation_point_total,
            "sentiment_point_total": sentiment_point_total,
            "source_tier_breakdown": _top_counter(source_tier_counter, limit=6),
            "statement_type_breakdown": _top_counter(statement_type_counter, limit=6),
            "event_type_breakdown": _top_counter(event_type_counter, limit=6),
            "category_breakdown": _top_counter(category_counter, limit=6),
            "uncertainty_breakdown": _top_counter(uncertainty_counter, limit=8),
            "rumor_flag_breakdown": _top_counter(rumor_flag_counter, limit=6),
            "low_credibility_examples": low_credibility_titles[:5],
            "data_completeness": {
                "tradable_return": tradable_mean is not None,
                "avoid_return": avoid_mean is not None,
                "growth_proxy": growth_mean is not None,
                "defense_proxy": defense_mean is not None,
                "regime_proxy_diff": regime_proxy_diff is not None,
                "action_alignment_source": action_alignment,
                "regime_alignment_source": regime_alignment,
            },
        },
    }


def serialize_hunter_evaluation(row: GlobalHunterRunEvaluation) -> dict[str, Any]:
    return {
        "id": row.id,
        "run_id": row.run_id,
        "eval_horizon_days": row.eval_horizon_days,
        "status": row.status,
        "evaluated_at": row.evaluated_at.isoformat() if row.evaluated_at else None,
        "action_alignment": row.action_alignment,
        "regime_alignment": row.regime_alignment,
        "validation_score": row.validation_score,
        "selection_edge_pct": row.selection_edge_pct,
        "growth_vs_defense_pct": row.growth_vs_defense_pct,
        "tradable_mean_return_pct": row.tradable_mean_return_pct,
        "caution_mean_return_pct": row.caution_mean_return_pct,
        "avoid_mean_return_pct": row.avoid_mean_return_pct,
        "summary": row.summary,
        "symbol_returns": _safe_json_loads(row.symbol_returns_json, {}),
        "benchmark_returns": _safe_json_loads(row.benchmark_returns_json, {}),
        "payload": _safe_json_loads(row.payload_json, {}),
        "error_message": row.error_message,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def list_hunter_evaluations(db: Session, *, run_id: int) -> list[dict[str, Any]]:
    rows = (
        db.query(GlobalHunterRunEvaluation)
        .filter(GlobalHunterRunEvaluation.run_id == run_id)
        .order_by(desc(GlobalHunterRunEvaluation.eval_horizon_days), desc(GlobalHunterRunEvaluation.id))
        .all()
    )
    return [serialize_hunter_evaluation(row) for row in rows]


def evaluate_hunter_run(
    db: Session,
    *,
    run_id: int,
    horizon_days: int = 7,
    force: bool = False,
) -> dict[str, Any]:
    run = db.query(GlobalHunterRun).filter(GlobalHunterRun.id == run_id).first()
    if run is None:
        raise ValueError("Run not found")

    horizon_days = max(1, int(horizon_days))
    existing = (
        db.query(GlobalHunterRunEvaluation)
        .filter(
            GlobalHunterRunEvaluation.run_id == run_id,
            GlobalHunterRunEvaluation.eval_horizon_days == horizon_days,
        )
        .order_by(desc(GlobalHunterRunEvaluation.id))
        .first()
    )
    if existing is not None and existing.status == "completed" and not force:
        return serialize_hunter_evaluation(existing)

    created_at = run.created_at or datetime.utcnow()
    mature_time = created_at + timedelta(days=horizon_days)
    if datetime.now() < mature_time and not force:
        row = existing or GlobalHunterRunEvaluation(run_id=run_id, eval_horizon_days=horizon_days)
        row.status = "pending_window"
        row.summary = f"验证窗口未成熟，需要等到 {mature_time.date().isoformat()} 之后。"
        row.error_message = None
        if existing is None:
            db.add(row)
        db.commit()
        db.refresh(row)
        return serialize_hunter_evaluation(row)

    buckets = _extract_bucket_symbols(run)
    tradable_returns = _evaluate_bucket(buckets["tradable"], created_at, horizon_days)
    caution_returns = _evaluate_bucket(buckets["caution"], created_at, horizon_days)
    avoid_returns = _evaluate_bucket(buckets["avoid"], created_at, horizon_days)

    growth_returns = _evaluate_proxy_bucket(_GROWTH_PROXIES, created_at, horizon_days)
    defense_returns = _evaluate_proxy_bucket(_DEFENSE_PROXIES, created_at, horizon_days)

    tradable_mean = _mean([item.get("return_pct") for item in tradable_returns if item.get("status") == "ok"])
    caution_mean = _mean([item.get("return_pct") for item in caution_returns if item.get("status") == "ok"])
    avoid_mean = _mean([item.get("return_pct") for item in avoid_returns if item.get("status") == "ok"])
    growth_mean = _mean([item.get("return_pct") for item in growth_returns if item.get("status") == "ok"])
    defense_mean = _mean([item.get("return_pct") for item in defense_returns if item.get("status") == "ok"])

    selection_edge = round((tradable_mean or 0.0) - (avoid_mean or 0.0), 4) if (tradable_mean is not None or avoid_mean is not None) else None
    regime_proxy_diff = round((growth_mean or 0.0) - (defense_mean or 0.0), 4) if (growth_mean is not None or defense_mean is not None) else None

    action_alignment = _alignment_for_action(run.llm_action or "hold", tradable_mean, regime_proxy_diff)
    regime_alignment = _alignment_for_regime(run.llm_regime or "mixed", regime_proxy_diff)
    validation_score = round((_score_label(action_alignment) * 0.5 + _score_label(regime_alignment) * 0.5) * 100.0, 2)

    summary_parts = [
        f"{horizon_days} 天后，tradable 均值 {tradable_mean if tradable_mean is not None else 'N/A'}%",
        f"avoid 均值 {avoid_mean if avoid_mean is not None else 'N/A'}%",
    ]
    if selection_edge is not None:
        summary_parts.append(f"选股/选 ETF spread {selection_edge:+.2f}%")
    if regime_proxy_diff is not None:
        summary_parts.append(f"增长-防御代理差 {regime_proxy_diff:+.2f}%")
    summary_parts.append(f"动作验证 {action_alignment}")
    summary_parts.append(f"regime 验证 {regime_alignment}")
    critic_payload = _build_critic_payload(
        db,
        run=run,
        horizon_days=horizon_days,
        action_alignment=action_alignment,
        regime_alignment=regime_alignment,
        validation_score=validation_score,
        selection_edge=selection_edge,
        regime_proxy_diff=regime_proxy_diff,
        tradable_mean=tradable_mean,
        avoid_mean=avoid_mean,
        growth_mean=growth_mean,
        defense_mean=defense_mean,
    )
    thesis_assessment = critic_payload.get("thesis_assessment") or {}
    critic = critic_payload.get("critic") or {}
    if thesis_assessment.get("broken_links"):
        summary_parts.append(f"断链 {len(thesis_assessment.get('broken_links') or [])} 处")
    weak_patterns = critic.get("weak_patterns") or []
    if weak_patterns:
        summary_parts.append(f"critic: {weak_patterns[0]}")

    row = existing or GlobalHunterRunEvaluation(run_id=run_id, eval_horizon_days=horizon_days)
    row.status = "completed"
    row.evaluated_at = datetime.now()
    row.action_alignment = action_alignment
    row.regime_alignment = regime_alignment
    row.validation_score = validation_score
    row.selection_edge_pct = selection_edge
    row.growth_vs_defense_pct = regime_proxy_diff
    row.tradable_mean_return_pct = tradable_mean
    row.caution_mean_return_pct = caution_mean
    row.avoid_mean_return_pct = avoid_mean
    row.summary = "；".join(summary_parts)
    row.symbol_returns_json = _json_text(
        {
            "tradable": tradable_returns,
            "caution": caution_returns,
            "avoid": avoid_returns,
        }
    )
    row.benchmark_returns_json = _json_text(
        {
            "growth": growth_returns,
            "defense": defense_returns,
        }
    )
    row.payload_json = _json_text(
        {
            "growth_mean_return_pct": growth_mean,
            "defense_mean_return_pct": defense_mean,
            "run_action": run.llm_action,
            "run_regime": run.llm_regime,
            "thesis_spec": _thesis_spec_for(run),
            **critic_payload,
        }
    )
    row.error_message = None
    if existing is None:
        db.add(row)
    db.commit()
    db.refresh(row)
    return serialize_hunter_evaluation(row)
