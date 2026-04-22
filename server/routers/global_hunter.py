import asyncio
import json
import logging
import os
import time
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from sqlalchemy import desc
from sqlalchemy.orm import Session

from agent.nodes.surgical_node import surgical_screener_node
from agent.services.intelligence_archive_tools import build_archive_research_brief
from server.database import get_db, SessionLocal
from server.global_hunter_review import (
    build_hunter_history_comparison,
    evaluate_hunter_run,
    list_hunter_evaluations,
    serialize_hunter_evaluation,
)
from server.intelligence_archive import (
    archive_hunter_intelligence,
    load_hunter_archive,
    query_intelligence_messages,
    serialize_message,
)
from server.global_hunter_thesis import normalize_thesis_spec, thesis_spec_for_run
from server.models import GlobalHunterRun, GlobalHunterRunEvaluation

router = APIRouter(prefix="/api/global-hunter", tags=["global-hunter"])
logger = logging.getLogger(__name__)


def get_llm():
    return ChatOpenAI(
        model=os.getenv("LLM_MODEL", "gpt-5.4"),
        api_key=os.getenv("LLM_API_KEY"),
        base_url=(os.getenv("LLM_API_BASE") or None),
        temperature=0.3,
        max_retries=2,
        request_timeout=180.0,
    )


def _stage_log(stage: str, message: str):
    line = f"[GlobalHunter][{stage}] {message}"
    logger.info(line)
    print(line, flush=True)


PLANNER_PROMPT = """你是一个顶级全球宏观与ETF轮动研究总监。用户目标是：{user_objective}

请把这个目标转成一套最合适的研究计划。你的输出必须是 JSON，包含：
1. "analysis_mode": 只能是 "macro_outlook" / "etf_rotation" / "risk_alert" / "cross_market_linkage"
2. "horizon": 研究周期，例如 "1-3天" / "2-6周" / "1-3个月"
3. "focus_markets": 重点市场数组，例如 ["美股","A股","港股","商品","外汇","利率"]
4. "watch_dimensions": 重点维度数组，例如 ["流动性","成长风格","黄金避险","中美政策"]
5. "search_queries": 一个字典，包含 5-7 个搜索词，覆盖宏观、政策、地缘、情绪、板块催化、预警源
6. "bull_guidance": 给战略多头分析师的指令
7. "bear_guidance": 给战略空头分析师的指令
8. "judge_guidance": 给裁判的指令
{critic_feedback_block}
输出示例：
{{
  "analysis_mode": "macro_outlook",
  "horizon": "1-3个月",
  "focus_markets": ["美股","A股","港股","商品"],
  "watch_dimensions": ["美元","美债利率","中国政策","科技风格"],
  "search_queries": {{
    "liquidity": "...",
    "china_policy": "...",
    "fed": "...",
    "sentiment": "...",
    "geopolitical": "..."
  }},
  "bull_guidance": "重点关注...",
  "bear_guidance": "重点关注...",
  "judge_guidance": "重点关注..."
}}"""


def _build_judge_bias_hint(db: Session) -> str:
    """统计历史 buy/sell 的 aligned 率，如果偏差 > 15% 生成 debiasing 提示。"""
    from server.models import GlobalHunterRunEvaluation
    rows = (
        db.query(GlobalHunterRunEvaluation)
        .filter(GlobalHunterRunEvaluation.status == "completed")
        .order_by(GlobalHunterRunEvaluation.id.desc())
        .limit(50)
        .all()
    )
    if len(rows) < 6:
        return ""

    buy_total = buy_aligned = sell_total = sell_aligned = 0
    for row in rows:
        payload = _safe_loads(row.payload_json, {})
        action = str(payload.get("run_action") or "").lower()
        alignment = str(row.action_alignment or "")
        if action == "buy":
            buy_total += 1
            if alignment == "aligned":
                buy_aligned += 1
        elif action == "sell":
            sell_total += 1
            if alignment == "aligned":
                sell_aligned += 1

    if buy_total < 3 and sell_total < 3:
        return ""
    buy_rate = buy_aligned / buy_total if buy_total else 0.5
    sell_rate = sell_aligned / sell_total if sell_total else 0.5
    skew = buy_rate - sell_rate
    if abs(skew) < 0.15:
        return ""
    if skew > 0:
        return (
            f"\n[历史校准] 过去 {buy_total + sell_total} 次判断中，"
            f"看多 aligned 率 {buy_rate:.0%} 而看空仅 {sell_rate:.0%}，"
            "存在 bullish bias。请更严格审视多头论据，给予空头更多权重。\n"
        )
    return (
        f"\n[历史校准] 过去 {buy_total + sell_total} 次判断中，"
        f"看空 aligned 率 {sell_rate:.0%} 而看多仅 {buy_rate:.0%}，"
        "存在 bearish bias。请更严格审视空头论据，给予多头更多权重。\n"
    )


def _build_critic_feedback_for_planner(db: Session) -> str:
    """从最近一次 completed evaluation 提取 critic 反馈，注入 planner prompt。"""
    from server.models import GlobalHunterRunEvaluation
    recent = (
        db.query(GlobalHunterRunEvaluation)
        .filter(GlobalHunterRunEvaluation.status == "completed")
        .order_by(desc(GlobalHunterRunEvaluation.id))
        .first()
    )
    if recent is None:
        return ""
    payload = _safe_loads(recent.payload_json, {})
    critic = payload.get("critic") or {}
    thesis = payload.get("thesis_assessment") or {}
    weak_patterns = critic.get("weak_patterns") or []
    broken_links = thesis.get("broken_links") or []
    verdict = thesis.get("verdict") or "unknown"
    tier_breakdown = critic.get("source_tier_breakdown") or []
    data_completeness = critic.get("data_completeness") or {}

    lines = [
        "",
        "## 上轮复盘反馈（请据此调整本轮研究计划）",
        f"上轮 verdict: {verdict}",
    ]
    if weak_patterns:
        lines.append("发现的结构性弱点：")
        for wp in weak_patterns[:4]:
            lines.append(f"  - {wp}")
    if broken_links:
        lines.append("断链（thesis 与事后验证矛盾）：")
        for bl in broken_links[:3]:
            lines.append(f"  - {bl}")
    if tier_breakdown:
        tier_str = ", ".join(f"{item['name']}={item['count']}" for item in tier_breakdown[:5] if isinstance(item, dict))
        lines.append(f"来源层级分布: {tier_str}")
    missing = [k for k, v in data_completeness.items() if v is False]
    if missing:
        lines.append(f"数据缺失项: {', '.join(missing)}")
    lines.append("")
    lines.append("请根据上述反馈针对性优化：如果 AI 摘要占比高，增加官方源和一级媒体搜索词；")
    lines.append("如果单源占比高，增加交叉验证维度；如果证据不足，扩大搜索范围。")
    return "\n".join(lines)


def _extract_llm_text(response) -> str:
    """从 LLM 响应中提取文本。兼容智谱 Coding Plan 的 reasoning_content 模式。"""
    if isinstance(response, str):
        return response
    text = getattr(response, "content", None) or ""
    if not text.strip():
        # 智谱推理模型把内容放在 reasoning_content 或 additional_kwargs 里
        reasoning = getattr(response, "reasoning_content", None)
        if reasoning:
            text = reasoning
        else:
            kwargs = getattr(response, "additional_kwargs", {}) or {}
            text = kwargs.get("reasoning_content", "") or kwargs.get("refusal", "") or ""
    return text.strip()


def parse_llm_json(content: str):
    content = (content or "").strip()
    if content.startswith("```json"):
        content = content[7:]
    if content.endswith("```"):
        content = content[:-3]
    return json.loads(content.strip())


def _safe_loads(value: str | None, default):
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


def _safe_json_loads(value: str | None, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except Exception:
        return default


def _get_run(db: Session, run_id: int) -> GlobalHunterRun | None:
    return db.query(GlobalHunterRun).filter(GlobalHunterRun.id == run_id).first()


def _create_hunter_run(db: Session, objective: str) -> int | None:
    try:
        run = GlobalHunterRun(
            user_objective=objective,
            status="running",
            steps_json=_json_text([]),
            flow_meta_json=_json_text({}),
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return run.id
    except Exception as exc:
        logger.error("Failed to create hunter run: %s", exc)
        db.rollback()
        return None


def _update_hunter_run(db: Session, run_id: int, **fields) -> GlobalHunterRun | None:
    run = _get_run(db, run_id)
    if not run:
        return None
    for key, value in fields.items():
        setattr(run, key, value)
    db.commit()
    db.refresh(run)
    return run


def _normalize_step_records(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        normalized.append({
            "step": step.get("step"),
            "status": step.get("status"),
            "summary": step.get("summary"),
            "detail": step.get("detail"),
            "startedAt": step.get("startedAt"),
            "completedAt": step.get("completedAt"),
            "receivedAt": step.get("receivedAt"),
            "elapsedMs": step.get("elapsedMs"),
        })
    return normalized


def _upsert_step_record(steps: list[dict[str, Any]], step_name: str, **updates) -> list[dict[str, Any]]:
    next_steps = [dict(step) for step in steps]
    idx = next((i for i, step in enumerate(next_steps) if step.get("step") == step_name), None)
    if idx is None:
        record = {"step": step_name}
        record.update(updates)
        next_steps.append(record)
        return _normalize_step_records(next_steps)

    next_steps[idx].update(updates)
    return _normalize_step_records(next_steps)


def _get_flow_meta(flow_meta: dict[str, Any] | None, run_id: int, started_at: int) -> dict[str, Any]:
    meta = dict(flow_meta or {})
    meta.setdefault("startedAt", started_at)
    meta.setdefault("lastUpdateAt", started_at)
    meta.setdefault("completedAt", None)
    meta.setdefault("currentStep", "planner")
    meta["runId"] = run_id
    return meta


def _normalize_plan(plan: dict[str, Any], objective: str) -> dict[str, Any]:
    mode = str(plan.get("analysis_mode", "macro_outlook"))
    if mode not in {"macro_outlook", "etf_rotation", "risk_alert", "cross_market_linkage"}:
        mode = "macro_outlook"
    search_queries = plan.get("search_queries") or {}
    if not isinstance(search_queries, dict) or not search_queries:
        search_queries = {
            "fed": "Latest Fed policy signals and rate path",
            "macro": "US CPI NFP growth outlook latest",
            "china": "中国最新货币财政政策 资本市场支持",
            "geopolitical": "latest geopolitical risks market impact",
            "sentiment": "global risk sentiment hedge fund retail positioning",
        }
    focus_markets = plan.get("focus_markets") or ["美股", "A股", "港股"]
    if not isinstance(focus_markets, list):
        focus_markets = [str(focus_markets)]
    watch_dimensions = plan.get("watch_dimensions") or ["流动性", "风险偏好", "政策"]
    if not isinstance(watch_dimensions, list):
        watch_dimensions = [str(watch_dimensions)]
    return {
        "analysis_mode": mode,
        "horizon": str(plan.get("horizon") or "2-6周"),
        "focus_markets": [str(item) for item in focus_markets],
        "watch_dimensions": [str(item) for item in watch_dimensions],
        "search_queries": search_queries,
        "bull_guidance": str(plan.get("bull_guidance") or f"围绕目标“{objective}”寻找最强的顺风变量与轮动机会。"),
        "bear_guidance": str(plan.get("bear_guidance") or f"围绕目标“{objective}”寻找最关键的风险链条与证伪点。"),
        "judge_guidance": str(plan.get("judge_guidance") or "优先判断宏观 regime、跨市场一致性、ETF可执行性与预警信号。"),
    }


def _normalize_final_result(llm_result: dict[str, Any]) -> dict[str, Any]:
    action = str(llm_result.get("overall_action", "hold")).lower()
    if action not in {"buy", "hold", "sell"}:
        action = "hold"
    risk_level = str(llm_result.get("risk_level", "medium")).lower()
    if risk_level not in {"low", "medium", "high"}:
        risk_level = "medium"
    confidence = llm_result.get("confidence", 0.5)
    try:
        confidence = max(0.0, min(1.0, float(confidence)))
    except Exception:
        confidence = 0.5

    def _list(name):
        value = llm_result.get(name) or []
        return value if isinstance(value, list) else []

    def _normalize_bucket(items):
        normalized = []
        for item in items:
            if isinstance(item, dict):
                normalized.append({
                    "symbol": str(item.get("symbol") or item.get("ticker") or "N/A"),
                    "name": str(item.get("name") or item.get("theme") or "未命名"),
                    "market": str(item.get("market") or "未标注"),
                    "reason": str(item.get("reason") or item.get("why") or ""),
                })
            else:
                normalized.append({
                    "symbol": "N/A",
                    "name": str(item),
                    "market": "未标注",
                    "reason": "",
                })
        return normalized

    def _normalize_watch(items, kind):
        normalized = []
        for item in items:
            if isinstance(item, dict):
                normalized.append(item)
            elif kind == "watch":
                normalized.append({"item": str(item), "why": ""})
            else:
                normalized.append({"signal": str(item), "threshold": "", "meaning": ""})
        return normalized

    normalized_tradable = _normalize_bucket(_list("tradable"))
    normalized_watch_items = _normalize_watch(_list("watch_items"), "watch")
    normalized_risk_triggers = _normalize_watch(_list("risk_triggers"), "trigger")
    thesis_spec = normalize_thesis_spec(
        llm_result.get("thesis_spec") or {},
        summary=llm_result.get("summary"),
        reasoning=llm_result.get("reasoning"),
        regime=llm_result.get("regime"),
        action=action,
        tradable=normalized_tradable,
        watch_items=normalized_watch_items,
        risk_triggers=normalized_risk_triggers,
        planner={},
    )

    return {
        "overall_action": action,
        "confidence": confidence,
        "risk_level": risk_level,
        "regime": str(llm_result.get("regime") or "mixed"),
        "summary": str(llm_result.get("summary") or ""),
        "reasoning": llm_result.get("reasoning") or "",
        "tradable": normalized_tradable,
        "caution": _normalize_bucket(_list("caution")),
        "avoid": _normalize_bucket(_list("avoid")),
        "bull_arguments": _list("bull_arguments"),
        "bear_arguments": _list("bear_arguments"),
        "watch_items": normalized_watch_items,
        "risk_triggers": normalized_risk_triggers,
        "thesis_spec": thesis_spec,
    }


def _format_archive_summary_for_prompt(summary: dict[str, Any] | None) -> str:
    if not summary:
        return "暂无归档摘要。"

    lines = [
        f"- 关联情报消息: {int(summary.get('message_count') or 0)} 条",
        f"- 证据卡: {int(summary.get('evidence_count') or 0)} 张",
    ]
    if summary.get("new_message_count") is not None:
        lines.append(f"- 本次新增情报: {int(summary.get('new_message_count') or 0)} 条")
    if summary.get("touched_message_count") is not None:
        lines.append(f"- 命中既有归档: {int(summary.get('touched_message_count') or 0)} 条")
    if summary.get("new_evidence_count") is not None:
        lines.append(f"- 本次新增证据: {int(summary.get('new_evidence_count') or 0)} 张")
    if summary.get("top_categories"):
        lines.append(f"- 覆盖类别: {', '.join(str(item) for item in summary.get('top_categories') or [])}")
    return "\n".join(lines)


def _format_evidence_cards_for_prompt(cards: list[dict[str, Any]] | None, *, limit: int = 8) -> str:
    if not cards:
        return "暂无关键证据卡。"

    def _sort_key(card: dict[str, Any]) -> tuple[float, float, float, float, float]:
        # 没有反馈历史的卡用 0.5 而不是 1.0，避免未验证证据排在已验证之前
        feedback = card.get("feedback_rank_score")
        feedback_score = float(feedback) if feedback is not None else 0.5
        return (
            feedback_score,
            float(card.get("credibility_score") or 0.0),
            float(card.get("freshness_score") or 0.0),
            float(card.get("importance_score") or 0.0),
            float(card.get("strength") or 0.0),
        )

    category_labels = {
        "macro_query": "宏观检索",
        "telegraph": "快讯线索",
        "chain_alert": "链式预警",
        "sector_mover": "板块异动",
        "market_driver": "市场驱动",
        "event_cluster": "事件聚类",
        "quantitative_signal": "量化信号",
    }
    direction_labels = {
        "bullish": "偏多",
        "bearish": "偏空",
        "mixed": "多空交叉",
        "watch": "观察",
    }

    # 限制 ai_search 类卡占比不超过 40%，优先保留 official/primary_media
    sorted_cards = sorted(cards, key=_sort_key, reverse=True)
    max_ai_count = max(1, int(limit * 0.4))
    ai_count = 0
    filtered_cards: list[dict[str, Any]] = []
    for card in sorted_cards:
        tier = str(card.get("source_tier") or card.get("payload", {}).get("source_tier") or "")
        if tier == "ai_search":
            if ai_count >= max_ai_count:
                continue
            ai_count += 1
        filtered_cards.append(card)
        if len(filtered_cards) >= max(1, int(limit)):
            break

    lines: list[str] = []
    for idx, card in enumerate(filtered_cards, start=1):
        impacted_assets = [str(item) for item in card.get("impacted_assets") or []]
        lines.append(
            "\n".join(
                [
                    f"{idx}. [{category_labels.get(str(card.get('category')), str(card.get('category') or '未分类'))}] {card.get('title') or '未命名证据'}",
                    f"主张: {card.get('claim') or '无'}",
                    (
                        f"方向: {direction_labels.get(str(card.get('direction')), str(card.get('direction') or '观察'))}"
                        f" | 强度: {float(card.get('strength') or 0.0):.2f}"
                        f" | 置信度: {float(card.get('confidence') or 0.0):.2f}"
                    ),
                    (
                        f"历史权重: {card.get('feedback_rank_label') or '中性权重'}"
                        f" | 综合: x{float(card.get('feedback_rank_score') or 1.0):.2f}"
                        f" | {card.get('feedback_summary') or '暂无学习反馈'}"
                    ),
                    (
                        f"证据结构: 类型 {card.get('statement_type') or 'unknown'}"
                        f" | 来源层级 {card.get('source_tier') or 'unknown'}"
                        f" | 可信度 {float(card.get('credibility_score') or 0.0):.2f}"
                        f" | 新鲜度 {float(card.get('freshness_score') or 0.0):.2f}"
                        f" | 交叉来源 {int(card.get('cross_source_count') or 0)}"
                    ),
                    f"证据基础: {card.get('evidence_basis') or 'unknown'}",
                    f"核心事实: {card.get('core_fact') or card.get('claim') or '无'}",
                    (
                        "事实点: "
                        + (" / ".join(str(item) for item in (card.get("fact_points") or [])) or "无")
                    ),
                    f"市场解读: {card.get('market_interpretation') or card.get('why_it_matters') or '无'}",
                    (
                        "解读点: "
                        + (" / ".join(str(item) for item in (card.get("interpretation_points") or [])) or "无")
                    ),
                    (
                        "情绪点: "
                        + (" / ".join(str(item) for item in (card.get("sentiment_points") or [])) or "无")
                    ),
                    (
                        "不确定性: "
                        + (", ".join(str(item) for item in (card.get("uncertainty_flags") or [])) or "无")
                    ),
                    (
                        "传闻标记: "
                        + (" / ".join(str(item) for item in (card.get("rumor_flags") or [])) or "无")
                    ),
                    f"为什么重要: {card.get('why_it_matters') or '无'}",
                    f"关注资产: {', '.join(impacted_assets) if impacted_assets else '无'}",
                    f"证伪条件: {card.get('invalidation_hint') or '无'}",
                    *(
                        [f"量化指标: {', '.join(f'{k}={v}' for k, v in (card.get('payload') or {}).get('metrics', {}).items() if v is not None)}"]
                        if card.get("category") == "quantitative_signal" and (card.get("payload") or {}).get("metrics")
                        else []
                    ),
                ]
            )
        )
    return "\n\n".join(lines)


def _format_archive_toolkit_for_prompt(brief: dict[str, Any] | None) -> str:
    if not brief:
        return "暂无 Archive Toolkit 检索结果。"
    return str(brief.get("prompt_text") or "暂无 Archive Toolkit 检索结果。")


def save_hunter_run(
    db: Session,
    objective: str,
    plan: dict,
    data: dict,
    llm_result: dict,
    model_name: str,
    run_id: int | None = None,
    steps: list[dict[str, Any]] | None = None,
    flow_meta: dict[str, Any] | None = None,
    status: str = "completed",
    error_message: str | None = None,
):
    try:
        payload = dict(
            user_objective=objective,
            status=status,
            planner_json=_json_text(plan),
            steps_json=_json_text(_normalize_step_records(steps or [])),
            flow_meta_json=_json_text(flow_meta or {}),
            market_report=data["market_report"],
            hk_etfs_json=_json_text(data.get("hk_etfs", [])),
            cn_etfs_json=_json_text(data.get("cn_etfs", [])),
            drivers_json=_json_text(data.get("drivers", {})),
            macro_json=_json_text(data.get("macro", {})),
            telegraphs_json=_json_text(data.get("telegraphs", [])),
            alert_chains_json=_json_text(data.get("alert_chains", [])),
            llm_action=llm_result.get("overall_action", "hold"),
            llm_confidence=llm_result.get("confidence", 0.5),
            llm_risk_level=llm_result.get("risk_level", "medium"),
            llm_summary=llm_result.get("summary", ""),
            llm_reasoning=_json_text(llm_result.get("reasoning")) if isinstance(llm_result.get("reasoning"), (dict, list)) else str(llm_result.get("reasoning", "")),
            llm_regime=llm_result.get("regime", "mixed"),
            watch_items_json=_json_text(llm_result.get("watch_items", [])),
            risk_triggers_json=_json_text(llm_result.get("risk_triggers", [])),
            thesis_spec_json=_json_text(llm_result.get("thesis_spec", {})),
            tradable_json=_json_text(llm_result.get("tradable", [])),
            caution_json=_json_text(llm_result.get("caution", [])),
            avoid_json=_json_text(llm_result.get("avoid", [])),
            bull_case_json=_json_text(llm_result.get("bull_arguments", [])),
            bear_case_json=_json_text(llm_result.get("bear_arguments", [])),
            model_name=model_name,
            error_message=error_message,
        )

        if run_id is None:
            run = GlobalHunterRun(**payload)
            db.add(run)
            db.commit()
            db.refresh(run)
            return run.id

        run = _get_run(db, run_id)
        if not run:
            return None
        for key, value in payload.items():
            setattr(run, key, value)
        db.commit()
        db.refresh(run)
        return run.id
    except Exception as e:
        logger.error("Failed to save hunter run: %s", e)
        db.rollback()
        return None


def _format_payload(run_id: int | None, objective: str, plan: dict, data: dict, llm_result: dict, *, status: str = "completed", steps: list[dict[str, Any]] | None = None, flow_meta: dict[str, Any] | None = None, error_message: str | None = None):
    return {
        "id": run_id,
        "objective": objective,
        "status": status,
        "plan": plan,
        "llm_view": {
            "action": llm_result.get("overall_action", "hold"),
            "confidence": llm_result.get("confidence", 0.5),
            "risk_level": llm_result.get("risk_level", "medium"),
            "narrative": llm_result.get("summary", ""),
            "reasoning": llm_result.get("reasoning", ""),
            "regime": llm_result.get("regime", "mixed"),
            "thesis_spec": llm_result.get("thesis_spec", {}),
        },
        "market_report": data["market_report"],
        "drivers": data.get("drivers", {}),
        "macro": data.get("macro", {}),
        "telegraphs": data.get("telegraphs", []),
        "alert_chains": data.get("alert_chains", []),
        "archive_summary": data.get("archive_summary", {}),
        "hk_etfs": data["hk_etfs"],
        "cn_etfs": data["cn_etfs"],
        "tradable": llm_result.get("tradable", []),
        "caution": llm_result.get("caution", []),
        "avoid": llm_result.get("avoid", []),
        "watch_items": llm_result.get("watch_items", []),
        "risk_triggers": llm_result.get("risk_triggers", []),
        "bull_case": {"arguments": [{"dimension": "战略多头", "point": arg} for arg in llm_result.get("bull_arguments", [])]},
        "bear_case": {"arguments": [{"dimension": "战略空头", "point": arg} for arg in llm_result.get("bear_arguments", [])]},
        "current_sector": "全球宏观 + ETF联动",
        "steps": steps or [],
        "flow_meta": flow_meta or {},
        "error_message": error_message,
    }


def _load_run_steps(run: GlobalHunterRun | None) -> list[dict[str, Any]]:
    return _safe_json_loads(run.steps_json if run else None, [])


def _load_flow_meta(run: GlobalHunterRun | None) -> dict[str, Any]:
    return _safe_json_loads(run.flow_meta_json if run else None, {})


async def _run_pipeline_background(run_id: int, objective: str):
    db = SessionLocal()
    started_at = int(time.time() * 1000)
    steps: list[dict[str, Any]] = []
    flow_meta = _get_flow_meta({}, run_id, started_at)

    try:
        llm = get_llm()
        _stage_log("start", f"run_id={run_id} objective={objective}")
        _update_hunter_run(
            db,
            run_id,
            status="running",
            steps_json=_json_text(steps),
            flow_meta_json=_json_text(flow_meta),
        )

        critic_feedback_block = _build_critic_feedback_for_planner(db)
        planner_chain = ChatPromptTemplate.from_template(PLANNER_PROMPT) | llm
        _stage_log("planner", "requesting research plan" + (" (with critic feedback)" if critic_feedback_block else ""))
        plan_resp = await planner_chain.ainvoke({"user_objective": objective, "critic_feedback_block": critic_feedback_block})
        plan = _normalize_plan(parse_llm_json(_extract_llm_text(plan_resp)), objective)
        plan_summary = f"模式 {plan['analysis_mode']} · 周期 {plan['horizon']}"
        steps = _upsert_step_record(
            steps,
            "planner",
            status="done",
            summary=plan_summary,
            detail=plan,
            startedAt=started_at,
            completedAt=int(time.time() * 1000),
            receivedAt=int(time.time() * 1000),
        )
        flow_meta.update({"lastUpdateAt": int(time.time() * 1000), "currentStep": "intel"})
        _update_hunter_run(
            db,
            run_id,
            planner_json=_json_text(plan),
            steps_json=_json_text(steps),
            flow_meta_json=_json_text(flow_meta),
            status="running",
        )
        _stage_log("planner", f"done {plan_summary}")

        steps = _upsert_step_record(
            steps,
            "intel",
            status="running",
            summary="正在动态收集全球情报、ETF映射和预警源...",
            startedAt=started_at,
            receivedAt=int(time.time() * 1000),
        )
        flow_meta.update({"lastUpdateAt": int(time.time() * 1000), "currentStep": "intel"})
        _update_hunter_run(
            db,
            run_id,
            steps_json=_json_text(steps),
            flow_meta_json=_json_text(flow_meta),
            status="running",
        )

        _stage_log("intel", f"collecting macro data with {len(plan['search_queries'])} search queries")
        data = surgical_screener_node({}, custom_queries=plan["search_queries"])
        archive_summary = archive_hunter_intelligence(
            db,
            run_id=run_id,
            objective=objective,
            plan=plan,
            data=data,
        )
        archive_snapshot = load_hunter_archive(
            db,
            run_id=run_id,
            include_messages=False,
        )
        data["archive_summary"] = archive_summary
        archive_summary_text = _format_archive_summary_for_prompt(archive_summary)
        evidence_cards_text = _format_evidence_cards_for_prompt(archive_snapshot.get("evidence_cards") or [])
        archive_toolkit_brief = build_archive_research_brief(
            db,
            objective=objective,
            plan=plan,
            lookback_hours=max(24, int(os.getenv("INTEL_ARCHIVE_TOOL_LOOKBACK_HOURS", "120"))),
        )
        archive_toolkit_text = _format_archive_toolkit_for_prompt(archive_toolkit_brief)
        total_etfs = len(data.get("all_etfs", []))
        alert_count = len(data.get("alert_chains", []))
        intel_detail = {
            "drivers": data.get("drivers", {}),
            "macro_keys": list((data.get("macro") or {}).keys()),
            "telegraphs": len(data.get("telegraphs", [])),
            "alerts": alert_count,
            "etfs": total_etfs,
            "archive": archive_summary,
            "archive_toolkit": archive_toolkit_brief.get("summary", {}),
        }
        steps = _upsert_step_record(
            steps,
            "intel",
            status="done",
            summary=f"已收集 {total_etfs} 个ETF、{alert_count} 条连锁预警",
            detail=intel_detail,
            startedAt=steps[0].get("startedAt") if steps else started_at,
            completedAt=int(time.time() * 1000),
            receivedAt=int(time.time() * 1000),
        )
        flow_meta.update({"lastUpdateAt": int(time.time() * 1000), "currentStep": "debate"})
        _update_hunter_run(
            db,
            run_id,
            market_report=data["market_report"],
            hk_etfs_json=_json_text(data.get("hk_etfs", [])),
            cn_etfs_json=_json_text(data.get("cn_etfs", [])),
            drivers_json=_json_text(data.get("drivers", {})),
            macro_json=_json_text(data.get("macro", {})),
            telegraphs_json=_json_text(data.get("telegraphs", [])),
            alert_chains_json=_json_text(data.get("alert_chains", [])),
            steps_json=_json_text(steps),
            flow_meta_json=_json_text(flow_meta),
            status="running",
        )
        _stage_log(
            "intel",
            f"done etfs={len(data.get('all_etfs', []))} alerts={len(data.get('alert_chains', []))} telegraphs={len(data.get('telegraphs', []))}",
        )
        _stage_log("archive-tools", f"summary={archive_toolkit_brief.get('summary', {})}")

        bull_system = (
            "你是一个战略多头分析师。"
            f"研究周期：{plan['horizon']}。重点市场：{','.join(plan['focus_markets'])}。"
            f"重点维度：{','.join(plan['watch_dimensions'])}。"
            f"指令：{plan['bull_guidance']}\n\n"
            "归档摘要：\n{archive_summary}\n\n"
            "关键证据卡：\n{evidence_cards}\n\n"
            "Archive Toolkit 检索：\n{archive_toolkit}\n\n"
            "当前市场报告：\n{market_data}"
        )
        bear_system = (
            "你是一个战略空头分析师。"
            f"研究周期：{plan['horizon']}。重点市场：{','.join(plan['focus_markets'])}。"
            f"重点维度：{','.join(plan['watch_dimensions'])}。"
            f"指令：{plan['bear_guidance']}\n\n"
            "归档摘要：\n{archive_summary}\n\n"
            "关键证据卡：\n{evidence_cards}\n\n"
            "Archive Toolkit 检索：\n{archive_toolkit}\n\n"
            "当前市场报告：\n{market_data}"
        )

        bull_chain = ChatPromptTemplate.from_template(bull_system) | llm
        bear_chain = ChatPromptTemplate.from_template(bear_system) | llm
        _stage_log("debate", "running bull/bear analyses")
        bull_res, bear_res = await asyncio.gather(
            bull_chain.ainvoke(
                {
                    "market_data": data["market_report"],
                    "archive_summary": archive_summary_text,
                    "evidence_cards": evidence_cards_text,
                    "archive_toolkit": archive_toolkit_text,
                }
            ),
            bear_chain.ainvoke(
                {
                    "market_data": data["market_report"],
                    "archive_summary": archive_summary_text,
                    "evidence_cards": evidence_cards_text,
                    "archive_toolkit": archive_toolkit_text,
                }
            ),
        )
        steps = _upsert_step_record(
            steps,
            "debate",
            status="done",
            summary="多空辩论完成，进入终审裁决",
            detail={
                "bull_preview": _extract_llm_text(bull_res)[:500],
                "bear_preview": _extract_llm_text(bear_res)[:500],
            },
            startedAt=started_at,
            completedAt=int(time.time() * 1000),
            receivedAt=int(time.time() * 1000),
        )
        flow_meta.update({"lastUpdateAt": int(time.time() * 1000), "currentStep": "judge"})
        _update_hunter_run(
            db,
            run_id,
            steps_json=_json_text(steps),
            flow_meta_json=_json_text(flow_meta),
            status="running",
        )
        _stage_log("debate", "bull/bear analyses done")

        bias_hint = _build_judge_bias_hint(db)
        judge_system = f"""你是一个首席策略裁判。
研究目标：{objective}
分析模式：{plan['analysis_mode']}
周期：{plan['horizon']}
重点市场：{', '.join(plan['focus_markets'])}
重点维度：{', '.join(plan['watch_dimensions'])}
指令：{plan['judge_guidance']}
{bias_hint}

研究底稿：
【归档摘要】
{{archive_summary}}

【关键证据卡】
{{evidence_cards}}

【Archive Toolkit 检索】
{{archive_toolkit}}

【市场报告】
{{market_data}}

辩论记录：
【多头战略立论】
{{bull_analysis}}

【空头战略辩驳】
{{bear_analysis}}

请严格输出 JSON，字段必须包含：
- overall_action: buy / hold / sell
- confidence: 0-1
- risk_level: low / medium / high
- regime: 当前宏观状态，例如 risk_on / risk_off / policy_put / inflation_repricing / mixed
- summary: 一句话总结
- reasoning: 详细推理，说明宏观主线、跨市场验证、ETF执行含义、主要风险
- tradable: 可交易ETF列表，每项包含 symbol,name,market,reason
- caution: 观望ETF列表，每项包含 symbol,name,market,reason
- avoid: 回避ETF列表，每项包含 symbol,name,market,reason
- bull_arguments: 多头最核心论据数组
- bear_arguments: 空头最核心论据数组
- watch_items: 接下来最该盯的监控项数组，每项包含 item,why
- risk_triggers: 预警触发器数组，每项包含 signal,threshold,meaning
- thesis_spec: 结构化命题对象，必须包含 core_thesis, thesis_type, expected_path, key_drivers, invalidations, time_window, target_assets, monitor_signals
"""

        judge_chain = ChatPromptTemplate.from_template(judge_system) | llm
        _stage_log("judge", "running final decision")
        final_resp = await judge_chain.ainvoke(
            {
                "archive_summary": archive_summary_text,
                "evidence_cards": evidence_cards_text,
                "archive_toolkit": archive_toolkit_text,
                "market_data": data["market_report"],
                "bull_analysis": _extract_llm_text(bull_res),
                "bear_analysis": _extract_llm_text(bear_res),
            }
        )
        llm_result = _normalize_final_result(parse_llm_json(_extract_llm_text(final_resp)))
        model_name = os.getenv("LLM_MODEL", "gpt-5.4")
        steps = _upsert_step_record(
            steps,
            "judge",
            status="done",
            summary=f"{llm_result.get('regime', 'mixed')} | {llm_result.get('overall_action', 'hold').upper()} | 置信度 {int((llm_result.get('confidence', 0.5) or 0) * 100)}%",
            detail={
                "summary": llm_result.get("summary", ""),
                "reasoning": llm_result.get("reasoning", ""),
            },
            startedAt=started_at,
            completedAt=int(time.time() * 1000),
            receivedAt=int(time.time() * 1000),
        )
        flow_meta.update({"lastUpdateAt": int(time.time() * 1000), "completedAt": int(time.time() * 1000), "currentStep": "complete"})

        run_id = save_hunter_run(
            db,
            objective,
            plan,
            data,
            llm_result,
            model_name,
            run_id=run_id,
            steps=steps,
            flow_meta=flow_meta,
            status="completed",
        )
        _stage_log("save", f"saved run_id={run_id}")
        _update_hunter_run(
            db,
            run_id,
            status="completed",
            steps_json=_json_text(steps),
            flow_meta_json=_json_text(flow_meta),
        )
        return _format_payload(run_id, objective, plan, data, llm_result, steps=steps, flow_meta=flow_meta)
    except Exception as e:
        logger.error("Meta-Hunter Failed: %s", e, exc_info=True)
        try:
            run = _get_run(db, run_id)
            steps = _load_run_steps(run)
            flow_meta = _load_flow_meta(run)
            flow_meta.update({"lastUpdateAt": int(time.time() * 1000), "completedAt": int(time.time() * 1000), "currentStep": "error"})
            _update_hunter_run(
                db,
                run_id,
                status="error",
                error_message=str(e),
                steps_json=_json_text(steps),
                flow_meta_json=_json_text(flow_meta),
            )
        except Exception:
            logger.exception("Failed to persist hunter error state")
        raise
    finally:
        db.close()


def _build_payload_from_run(run: GlobalHunterRun) -> dict[str, Any]:
    plan = _safe_json_loads(run.planner_json, {})
    data = {
        "market_report": run.market_report or "",
        "drivers": _safe_json_loads(run.drivers_json, {}),
        "macro": _safe_json_loads(run.macro_json, {}),
        "telegraphs": _safe_json_loads(run.telegraphs_json, []),
        "alert_chains": _safe_json_loads(run.alert_chains_json, []),
        "hk_etfs": _safe_json_loads(run.hk_etfs_json, []),
        "cn_etfs": _safe_json_loads(run.cn_etfs_json, []),
    }
    llm_result = {
        "overall_action": run.llm_action or "hold",
        "confidence": run.llm_confidence if run.llm_confidence is not None else 0.5,
        "risk_level": run.llm_risk_level or "medium",
        "summary": run.llm_summary or "",
        "reasoning": run.llm_reasoning or "",
        "regime": run.llm_regime or "mixed",
        "tradable": _safe_json_loads(run.tradable_json, []),
        "caution": _safe_json_loads(run.caution_json, []),
        "avoid": _safe_json_loads(run.avoid_json, []),
        "watch_items": _safe_json_loads(run.watch_items_json, []),
        "risk_triggers": _safe_json_loads(run.risk_triggers_json, []),
        "thesis_spec": thesis_spec_for_run(run),
        "bull_arguments": _safe_json_loads(run.bull_case_json, []),
        "bear_arguments": _safe_json_loads(run.bear_case_json, []),
    }
    steps = _load_run_steps(run)
    flow_meta = _load_flow_meta(run)
    result = _format_payload(
        run.id,
        run.user_objective or "",
        plan,
        data,
        llm_result,
        status=run.status or "completed",
        steps=steps,
        flow_meta=flow_meta,
        error_message=run.error_message,
    )
    result["created_at"] = run.created_at.isoformat() if run.created_at else None
    return result


@router.post("/run")
async def run_global_analysis(
    objective: str = "分析未来2-6周全球风险偏好、ETF轮动和关键预警",
    db: Session = Depends(get_db),
):
    run_id = _create_hunter_run(db, objective)
    if run_id is None:
        raise HTTPException(status_code=500, detail="Failed to create hunter run")
    asyncio.create_task(_run_pipeline_background(run_id, objective))
    return {"run_id": run_id, "status": "running", "objective": objective}


@router.get("/stream")
async def run_global_analysis_stream(
    objective: str = "分析未来2-6周全球风险偏好、ETF轮动和关键预警",
    db: Session = Depends(get_db),
):
    run_id = _create_hunter_run(db, objective)
    if run_id is None:
        raise HTTPException(status_code=500, detail="Failed to create hunter run")
    asyncio.create_task(_run_pipeline_background(run_id, objective))

    async def event_generator():
        poll_db = SessionLocal()
        last_signatures: dict[str, str] = {}
        try:
            _stage_log("stream", f"objective={objective} run_id={run_id}")
            yield f"data: {json.dumps({'step': 'session', 'status': 'running', 'run_id': run_id, 'objective': objective}, ensure_ascii=False)}\n\n"
            while True:
                run = _get_run(poll_db, run_id)
                if not run:
                    yield f"data: {json.dumps({'step': 'error', 'msg': 'Run not found'}, ensure_ascii=False)}\n\n"
                    break

                steps = _load_run_steps(run)
                flow_meta = _load_flow_meta(run)

                for step in steps:
                    step_name = step.get("step")
                    if not step_name:
                        continue
                    signature = json.dumps(
                        {
                            "status": step.get("status"),
                            "summary": step.get("summary"),
                            "detail": step.get("detail"),
                            "startedAt": step.get("startedAt"),
                            "completedAt": step.get("completedAt"),
                            "receivedAt": step.get("receivedAt"),
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                        default=str,
                    )
                    if last_signatures.get(step_name) == signature and step.get("status") != "running":
                        continue
                    last_signatures[step_name] = signature
                    yield f"data: {json.dumps({'step': step_name, 'status': step.get('status'), 'summary': step.get('summary'), 'detail': step.get('detail'), 'receivedAt': step.get('receivedAt'), 'startedAt': step.get('startedAt'), 'completedAt': step.get('completedAt'), 'run_id': run_id, 'flow_meta': flow_meta}, ensure_ascii=False)}\n\n"

                if run.status == "completed":
                    result = _build_payload_from_run(run)
                    result["archive_tool_brief"] = build_archive_research_brief(
                        poll_db,
                        objective=result.get("objective") or "",
                        plan=result.get("plan") or {},
                        lookback_hours=max(24, int(os.getenv("INTEL_ARCHIVE_TOOL_LOOKBACK_HOURS", "120"))),
                    )
                    result["comparison"] = build_hunter_history_comparison(poll_db, run_id=run_id)
                    result["evaluations"] = list_hunter_evaluations(poll_db, run_id=run_id)
                    result["archive"] = load_hunter_archive(
                        poll_db,
                        run_id=run_id,
                        include_messages=False,
                    )
                    yield f"data: {json.dumps({'step': 'complete', 'result': result, 'run_id': run_id}, ensure_ascii=False)}\n\n"
                    break
                if run.status == "error":
                    yield f"data: {json.dumps({'step': 'error', 'msg': run.error_message or 'Global Hunter failed', 'run_id': run_id}, ensure_ascii=False)}\n\n"
                    break

                await asyncio.sleep(1)
        except Exception as e:
            logger.error("Stream Failed: %s", e, exc_info=True)
            yield f"data: {json.dumps({'step': 'error', 'msg': str(e), 'run_id': run_id}, ensure_ascii=False)}\n\n"
        finally:
            poll_db.close()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.get("/history")
async def get_hunter_history(limit: int = 20, db: Session = Depends(get_db)):
    runs = db.query(GlobalHunterRun).order_by(desc(GlobalHunterRun.created_at)).limit(limit).all()
    return [
        {
            "id": r.id,
            "created_at": r.created_at.isoformat(),
            "objective": r.user_objective,
            "action": r.llm_action,
            "confidence": r.llm_confidence,
            "summary": r.llm_summary,
            "risk_level": r.llm_risk_level,
            "regime": r.llm_regime,
            "status": r.status,
            "archive_summary": load_hunter_archive(db, run_id=r.id, include_messages=False)["summary"],
        }
        for r in runs
    ]


@router.get("/history/{run_id}")
async def get_hunter_run_detail(run_id: int, db: Session = Depends(get_db)):
    r = db.query(GlobalHunterRun).filter(GlobalHunterRun.id == run_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Run not found")

    tradable = _safe_loads(r.tradable_json, [])
    archive = load_hunter_archive(db, run_id=run_id)
    archive_tool_brief = build_archive_research_brief(
        db,
        objective=r.user_objective or "",
        plan=_safe_loads(r.planner_json, {}),
        lookback_hours=max(24, int(os.getenv("INTEL_ARCHIVE_TOOL_LOOKBACK_HOURS", "120"))),
    )
    comparison = build_hunter_history_comparison(db, run_id=run_id)
    evaluations = list_hunter_evaluations(db, run_id=run_id)
    return {
        "id": r.id,
        "created_at": r.created_at.isoformat(),
        "objective": r.user_objective,
        "plan": _safe_loads(r.planner_json, {}),
        "market_report": r.market_report,
        "drivers": _safe_loads(r.drivers_json, {}),
        "macro": _safe_loads(r.macro_json, {}),
        "telegraphs": _safe_loads(r.telegraphs_json, []),
        "alert_chains": _safe_loads(r.alert_chains_json, []),
        "hk_etfs": _safe_loads(r.hk_etfs_json, []),
        "cn_etfs": _safe_loads(r.cn_etfs_json, []),
        "status": r.status,
        "steps": _safe_loads(r.steps_json, []),
        "flow_meta": _safe_loads(r.flow_meta_json, {}),
        "error_message": r.error_message,
        "llm_view": {
            "action": r.llm_action,
            "confidence": r.llm_confidence,
            "risk_level": r.llm_risk_level,
            "narrative": r.llm_summary,
            "reasoning": r.llm_reasoning,
            "regime": r.llm_regime,
            "thesis_spec": thesis_spec_for_run(r),
        },
        "tradable": tradable,
        "caution": _safe_loads(r.caution_json, []),
        "avoid": _safe_loads(r.avoid_json, []),
        "watch_items": _safe_loads(r.watch_items_json, []),
        "risk_triggers": _safe_loads(r.risk_triggers_json, []),
        "bull_case": {
            "arguments": [{"dimension": "战略多头", "point": arg} for arg in _safe_loads(r.bull_case_json, [])]
        },
        "bear_case": {
            "arguments": [{"dimension": "战略空头", "point": arg} for arg in _safe_loads(r.bear_case_json, [])]
        },
        "symbol": tradable[0].get("symbol", "N/A") if tradable else "N/A",
        "current_sector": "全球宏观 + ETF联动",
        "archive_summary": archive["summary"],
        "evidence_cards": archive["evidence_cards"],
        "intelligence_messages": archive["messages"],
        "archive_tool_brief": archive_tool_brief,
        "comparison": comparison,
        "evaluations": evaluations,
    }


@router.get("/archive/search")
async def search_hunter_archive(
    keyword: str | None = Query(default=None),
    category: str | None = Query(default=None),
    source_name: str | None = Query(default=None),
    source_type: str | None = Query(default=None),
    lookback_hours: int = Query(default=72, ge=1, le=24 * 30),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    rows = query_intelligence_messages(
        db,
        lookback_hours=lookback_hours,
        categories=[category] if category else None,
        source_names=[source_name] if source_name else None,
        source_types=[source_type] if source_type else None,
        keyword=keyword,
        limit=limit,
    )
    return {
        "total": len(rows),
        "items": [serialize_message(row) for row in rows],
    }


@router.post("/history/{run_id}/evaluate")
async def run_hunter_post_hoc_evaluation(
    run_id: int,
    horizon_days: int = Query(default=7, ge=1, le=90),
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    run = db.query(GlobalHunterRun).filter(GlobalHunterRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    try:
        result = evaluate_hunter_run(
            db,
            run_id=run_id,
            horizon_days=horizon_days,
            force=force,
        )
    except Exception as exc:
        logger.error("Global Hunter evaluation failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return result


# ---------------------------------------------------------------------------
# Run Diff API
# ---------------------------------------------------------------------------

@router.get("/runs/diff")
async def get_run_diff(
    run_a: int = Query(..., description="第一个 run ID"),
    run_b: int = Query(..., description="第二个 run ID"),
    db: Session = Depends(get_db),
):
    """对比两个 run 的证据卡差异：新增、消失、方向变化。"""
    archive_a = load_hunter_archive(db, run_id=run_a, include_messages=False, include_event_clusters=False)
    archive_b = load_hunter_archive(db, run_id=run_b, include_messages=False, include_event_clusters=False)
    cards_a = {str(c.get("title") or ""): c for c in (archive_a.get("evidence_cards") or [])}
    cards_b = {str(c.get("title") or ""): c for c in (archive_b.get("evidence_cards") or [])}
    titles_a = set(cards_a.keys())
    titles_b = set(cards_b.keys())

    added = [
        {"title": t, "direction": cards_b[t].get("direction"), "category": cards_b[t].get("category"),
         "credibility_score": cards_b[t].get("credibility_score"), "source_tier": cards_b[t].get("source_tier")}
        for t in sorted(titles_b - titles_a)
    ]
    removed = [
        {"title": t, "direction": cards_a[t].get("direction"), "category": cards_a[t].get("category"),
         "credibility_score": cards_a[t].get("credibility_score"), "source_tier": cards_a[t].get("source_tier")}
        for t in sorted(titles_a - titles_b)
    ]
    changed = []
    for t in sorted(titles_a & titles_b):
        a_dir = cards_a[t].get("direction")
        b_dir = cards_b[t].get("direction")
        a_cred = cards_a[t].get("credibility_score")
        b_cred = cards_b[t].get("credibility_score")
        if a_dir != b_dir or (a_cred and b_cred and abs(float(a_cred or 0) - float(b_cred or 0)) > 0.1):
            changed.append({
                "title": t,
                "direction_before": a_dir,
                "direction_after": b_dir,
                "credibility_before": a_cred,
                "credibility_after": b_cred,
                "category": cards_b[t].get("category"),
            })

    # thesis diff
    run_a_obj = db.query(GlobalHunterRun).filter(GlobalHunterRun.id == run_a).first()
    run_b_obj = db.query(GlobalHunterRun).filter(GlobalHunterRun.id == run_b).first()
    thesis_a = thesis_spec_for_run(run_a_obj) if run_a_obj else {}
    thesis_b = thesis_spec_for_run(run_b_obj) if run_b_obj else {}

    return {
        "run_a": run_a,
        "run_b": run_b,
        "evidence_diff": {
            "added": added,
            "removed": removed,
            "changed": changed,
            "total_a": len(cards_a),
            "total_b": len(cards_b),
        },
        "thesis_diff": {
            "core_thesis_a": thesis_a.get("core_thesis", ""),
            "core_thesis_b": thesis_b.get("core_thesis", ""),
            "thesis_type_a": thesis_a.get("thesis_type", ""),
            "thesis_type_b": thesis_b.get("thesis_type", ""),
            "action_a": run_a_obj.llm_action if run_a_obj else "",
            "action_b": run_b_obj.llm_action if run_b_obj else "",
            "regime_a": run_a_obj.llm_regime if run_a_obj else "",
            "regime_b": run_b_obj.llm_regime if run_b_obj else "",
        },
    }


# ---------------------------------------------------------------------------
# Critic Timeline API
# ---------------------------------------------------------------------------

@router.get("/evaluations/timeline")
async def get_evaluations_timeline(
    limit: int = Query(default=30, ge=1, le=100),
    horizon_days: int = Query(default=0, ge=0, le=90, description="0 = all horizons"),
    db: Session = Depends(get_db),
):
    """返回评估 verdict/score 的时间线，用于趋势可视化和 bias 统计。"""
    stmt = (
        db.query(GlobalHunterRunEvaluation)
        .filter(GlobalHunterRunEvaluation.status == "completed")
        .order_by(desc(GlobalHunterRunEvaluation.evaluated_at), desc(GlobalHunterRunEvaluation.id))
    )
    if horizon_days > 0:
        stmt = stmt.filter(GlobalHunterRunEvaluation.eval_horizon_days == horizon_days)
    rows = stmt.limit(limit).all()

    timeline = []
    buy_total = buy_aligned = sell_total = sell_aligned = hold_total = 0
    verdict_counts: dict[str, int] = {}
    for row in rows:
        payload = _safe_loads(row.payload_json, {})
        thesis = (payload.get("thesis_assessment") or {})
        critic = (payload.get("critic") or {})
        action = str(payload.get("run_action") or "").lower()
        verdict = thesis.get("verdict") or "unknown"
        verdict_counts[verdict] = verdict_counts.get(verdict, 0) + 1

        if action == "buy":
            buy_total += 1
            if row.action_alignment == "aligned":
                buy_aligned += 1
        elif action == "sell":
            sell_total += 1
            if row.action_alignment == "aligned":
                sell_aligned += 1
        else:
            hold_total += 1

        timeline.append({
            "id": row.id,
            "run_id": row.run_id,
            "evaluated_at": row.evaluated_at.isoformat() if row.evaluated_at else None,
            "horizon_days": row.eval_horizon_days,
            "validation_score": row.validation_score,
            "action": action,
            "action_alignment": row.action_alignment,
            "regime_alignment": row.regime_alignment,
            "verdict": verdict,
            "tradable_mean": row.tradable_mean_return_pct,
            "selection_edge": row.selection_edge_pct,
            "weak_pattern_count": len(critic.get("weak_patterns") or []),
            "fact_point_total": critic.get("fact_point_total", 0),
        })

    return {
        "timeline": timeline,
        "stats": {
            "total": len(rows),
            "verdict_counts": verdict_counts,
            "buy_total": buy_total,
            "buy_aligned": buy_aligned,
            "buy_rate": round(buy_aligned / buy_total, 3) if buy_total else None,
            "sell_total": sell_total,
            "sell_aligned": sell_aligned,
            "sell_rate": round(sell_aligned / sell_total, 3) if sell_total else None,
            "hold_total": hold_total,
            "bias": (
                "bullish" if buy_total >= 3 and sell_total >= 3
                and (buy_aligned / buy_total) - (sell_aligned / sell_total) > 0.15
                else "bearish" if buy_total >= 3 and sell_total >= 3
                and (sell_aligned / sell_total) - (buy_aligned / buy_total) > 0.15
                else "neutral"
            ),
        },
    }


# ---------------------------------------------------------------------------
# Macro Briefing API — 宏观快报（不影响现有功能）
# ---------------------------------------------------------------------------

BRIEFING_PROMPT = """你是一位资深全球宏观策略师，请根据以下市场实时数据写一份深度宏观快报。

要求：

1. **今日主题**（2-3 句话）：用最精炼的语言概括今天全球市场的核心主题

2. **量化信号解读**：逐个解释每个有方向的量化信号意味着什么，以及它们之间是否存在矛盾或共振

3. **跨市场传导链分析**（这是最重要的部分，请深入分析）：
   请根据今天的实际数据，推导出完整的跨市场传导链条。不要只说"A涨了所以B跌"，要像策略研究报告一样展示完整的因果传导：

   **第一层 - 直接冲击**：今天波动最大的资产直接影响了什么？
   **第二层 - 通胀/利率传导**：这个冲击如何影响通胀预期、利率路径、央行政策？
   **第三层 - 汇率与资本流动**：利率和风险偏好的变化如何影响美元、人民币、日元？资本在往哪里流？
   **第四层 - 跨市场映射**：上述变化如何从美股传导到港股、从港股传导到A股？哪些板块是受益者，哪些是受害者？
   **第五层 - 情景分岔**：当前的传导链在什么条件下会加速（恶化），在什么条件下会反转（好转）？给出 2-3 个关键分岔点。

   举例格式：
   油价暴涨 → PPI上行 → CPI粘性 → 美联储降息预期降温 → 美债利率走高 → 成长股估值承压 → 纳指回调 → 恒生科技跟跌 → A股情绪传导
   分岔点：如果油价回落至$XX以下 → 通胀预期回落 → 降息预期回升 → 成长股反弹

4. **关键事件**：今天最重要的 2-3 条新闻/快讯，每条都要解释：
   - 发生了什么（事实）
   - 为什么重要（影响机制）
   - 对哪些资产有什么影响（映射）

5. **未来 1-2 周关注点**：最需要盯的 2-3 个触发器，每个要说清楚"如果X发生，那么Y会怎样"

风格要求：
- 像一个首席策略师给基金经理做早会 briefing
- 重点是"为什么"和"传导逻辑"，而不是罗列事实
- 用 → 箭头清晰展示因果链
- 可以指出矛盾信号，告诉用户"这两个信号在打架"
- 不要给出 buy/sell 建议，你的任务是帮用户建立宏观思维框架

===== 量化信号 =====
{quant_signals_text}

===== 核心驱动资产 =====
{drivers_text}

===== 跨市场联动预警 =====
{alerts_text}

===== 今日快讯 =====
{telegraphs_text}

===== 宏观情报摘要 =====
{macro_text}
"""


def _format_quant_signals_for_briefing(signals: list[dict[str, Any]]) -> str:
    if not signals:
        return "暂无量化信号数据。"
    lines = []
    for s in signals:
        tag = "[多]" if s.get("direction") == "bullish" else "[空]" if s.get("direction") == "bearish" else "[中]"
        metrics_str = ", ".join(f"{k}={v}" for k, v in (s.get("metrics") or {}).items() if v is not None)
        lines.append(f"{tag} {s.get('title', '?')}")
        lines.append(f"    {s.get('claim', '')}")
        if s.get("why_it_matters"):
            lines.append(f"    含义: {s['why_it_matters']}")
        if s.get("invalidation_hint"):
            lines.append(f"    证伪: {s['invalidation_hint']}")
        if metrics_str:
            lines.append(f"    指标: {metrics_str}")
        lines.append("")
    return "\n".join(lines)


def _format_drivers_for_briefing(drivers: dict[str, dict]) -> str:
    order = ["SPY", "QQQ", "^TNX", "DX-Y.NYB", "^VIX", "^VIX3M", "GLD", "USO", "TLT", "HYG", "IEF", "RSP",
             "USDCNH=X", "JPY=X", "KWEB", "VWO"]
    lines = []
    for sym in order:
        d = drivers.get(sym)
        if not d:
            continue
        price = d.get("price", 0)
        change = d.get("change", 0)
        arrow = "+" if change > 0 else ""
        lines.append(f"{sym}: {price} ({arrow}{change:.2f}%)")
    return " | ".join(lines) if lines else "暂无驱动数据。"


def _format_alerts_for_briefing(alerts: list[dict]) -> str:
    if not alerts:
        return "暂无联动预警。"
    lines = []
    for a in alerts:
        lines.append(f"{a.get('source', '?')} ({a.get('change', 0):+.1f}%): {a.get('logic', '')}")
        if a.get("positive"):
            lines.append(f"  利好: {', '.join(str(x) for x in a['positive'][:4])}")
        if a.get("negative"):
            lines.append(f"  利空: {', '.join(str(x) for x in a['negative'][:4])}")
    return "\n".join(lines)


def _format_telegraphs_for_briefing(telegraphs: list[dict]) -> str:
    if not telegraphs:
        return "暂无快讯。"
    items = sorted(telegraphs, key=lambda t: t.get("total_score", 0), reverse=True)[:5]
    lines = []
    for t in items:
        time_str = t.get("time", "")
        title = t.get("title") or t.get("content", "")
        lines.append(f"[{time_str}] {title[:100]}")
    return "\n".join(lines)


@router.post("/briefing")
async def run_macro_briefing(
    db: Session = Depends(get_db),
):
    """宏观快报：快速采集市场数据 + 一轮 LLM 简报，不做 buy/sell 判断。"""
    asyncio.ensure_future(_run_briefing_background(db))
    return {"status": "running", "message": "宏观快报生成中..."}


@router.get("/briefing/latest")
async def get_latest_briefing(db: Session = Depends(get_db)):
    """获取最新的宏观快报结果。"""
    import glob as glob_mod
    briefing_path = "/tmp/hunter_briefing_latest.json"
    try:
        with open(briefing_path, "r") as f:
            return json.loads(f.read())
    except Exception:
        return {"status": "not_ready", "message": "暂无快报数据，请先触发生成。"}


async def _run_briefing_background(db: Session):
    """快报 pipeline：数据采集 → 一轮 LLM 总结。"""
    import traceback as tb
    result: dict[str, Any] = {"status": "running"}
    try:
        _stage_log("briefing", "starting macro briefing")

        # 1. 数据采集（复用 surgical_screener_node，跳过 LLM planner）
        data = surgical_screener_node({})
        drivers = data.get("drivers") or {}
        quant_signals = data.get("quant_signals") or []
        alert_chains = data.get("alert_chains") or []
        telegraphs = data.get("telegraphs") or []
        macro = data.get("macro") or {}

        _stage_log("briefing", f"data collected: {len(quant_signals)} signals, {len(alert_chains)} alerts, {len(telegraphs)} telegraphs")

        # 2. 格式化 prompt
        quant_text = _format_quant_signals_for_briefing(quant_signals)
        drivers_text = _format_drivers_for_briefing(drivers)
        alerts_text = _format_alerts_for_briefing(alert_chains)
        telegraphs_text = _format_telegraphs_for_briefing(telegraphs)
        macro_parts = []
        for key, value in macro.items():
            if value and len(str(value)) > 20:
                macro_parts.append(f"[{key}] {str(value)[:300]}")
        macro_text = "\n".join(macro_parts) if macro_parts else "暂无宏观情报。"

        # 3. 一轮 LLM 调用生成简报
        llm = get_llm()
        prompt = BRIEFING_PROMPT.format(
            quant_signals_text=quant_text,
            drivers_text=drivers_text,
            alerts_text=alerts_text,
            telegraphs_text=telegraphs_text,
            macro_text=macro_text,
        )
        briefing_resp = await (ChatPromptTemplate.from_template("{input}") | llm).ainvoke({"input": prompt})
        briefing_text = _extract_llm_text(briefing_resp)

        _stage_log("briefing", f"LLM briefing done, {len(briefing_text)} chars")

        # 4. 组装结果
        driver_table = []
        for sym in ["SPY", "QQQ", "^TNX", "DX-Y.NYB", "^VIX", "^VIX3M", "GLD", "USO", "TLT", "HYG", "IEF",
                     "RSP", "USDCNH=X", "JPY=X", "KWEB", "VWO"]:
            d = drivers.get(sym)
            if d:
                driver_table.append({"symbol": sym, "price": d.get("price", 0), "change": d.get("change", 0),
                                     "trend": d.get("trend", [])})

        result = {
            "status": "completed",
            "created_at": datetime.now().isoformat(),
            "briefing_text": briefing_text,
            "quant_signals": quant_signals,
            "drivers": driver_table,
            "alert_chains": alert_chains,
            "telegraphs": telegraphs[:10],
            "macro_summary": {k: str(v)[:200] for k, v in macro.items() if v},
        }

    except Exception as exc:
        _stage_log("briefing", f"error: {exc}")
        result = {"status": "error", "error": str(exc), "traceback": tb.format_exc()[-500:]}

    # 写到临时文件供前端读取
    try:
        with open("/tmp/hunter_briefing_latest.json", "w") as f:
            f.write(json.dumps(result, ensure_ascii=False, default=str))
    except Exception:
        pass
