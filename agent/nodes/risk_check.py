"""Risk Check Node - 风险决策（增强版）

增强:
- 波动率自适应置信度阈值
- 财报临近检查
- 仓位建议
- 多维度风险评分
"""
import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)


def risk_check_node(state: Dict[str, Any]) -> Dict[str, Any]:
    llm_view = state.get("llm_view") or {}
    if not llm_view:
        logger.warning("No LLM view available, defaulting to no trade")
        state["allow_trade"] = False
        state["risk_note"] = "无 LLM 决策数据"
        return state

    risk_level = llm_view.get("risk_level", "high")
    action = llm_view.get("action", "hold")
    confidence = llm_view.get("confidence", 0.5)
    tech = state.get("tech_summary") or {}
    rule_signal = tech.get("signal", "hold")
    volatility = tech.get("volatility", "medium")
    fundamental_view = state.get("fundamental_view") or {}

    # 波动率自适应置信度阈值
    conf_threshold = _volatility_adjusted_threshold(volatility)
    risk_notes = []

    # 1. hold 直接拒绝
    if action == "hold":
        state["allow_trade"] = False
        state["risk_note"] = "LLM 建议观望"
        logger.info("Trade rejected: LLM action=hold")
        return state

    # 2. 高风险拒绝
    if risk_level == "high":
        state["allow_trade"] = False
        state["risk_note"] = "风险等级过高"
        logger.warning("Trade rejected: HIGH risk level")
        return state

    # 3. 置信度不足（波动率自适应）
    if confidence < conf_threshold["min"]:
        state["allow_trade"] = False
        state["risk_note"] = f"置信度不足(需>{conf_threshold['min']}, 当前{confidence}, 波动率={volatility})"
        logger.info(f"Trade rejected: confidence={confidence} < {conf_threshold['min']} (volatility={volatility})")
        return state

    # 4. 规则引擎 hold + 低置信度
    if rule_signal == "hold" and confidence < conf_threshold["rule_hold"]:
        state["allow_trade"] = False
        state["risk_note"] = f"规则引擎观望且置信度不足(需>{conf_threshold['rule_hold']})"
        logger.info(f"Trade rejected: rule=hold, confidence={confidence} < {conf_threshold['rule_hold']}")
        return state

    # 5. 信号冲突
    if _signals_conflict(rule_signal, action) and confidence < conf_threshold["conflict"]:
        state["allow_trade"] = False
        state["risk_note"] = f"规则引擎({rule_signal})与LLM({action})冲突，置信度不足"
        logger.info(f"Trade rejected: rule={rule_signal} vs LLM={action}, confidence={confidence}")
        return state

    # 6. 财报临近检查
    earnings_warning = _check_earnings_proximity(fundamental_view)
    if earnings_warning:
        risk_notes.append(earnings_warning)
        # 财报前 3 天内需要更高置信度
        if confidence < 0.7:
            state["allow_trade"] = False
            state["risk_note"] = f"财报临近({earnings_warning})，置信度不足(需>0.7)"
            logger.info(f"Trade rejected: earnings proximity, confidence={confidence}")
            return state

    # 通过所有检查
    state["allow_trade"] = True

    # 仓位建议
    position_size = _suggest_position_size(confidence, volatility, risk_level, bool(earnings_warning))
    state["position_suggestion"] = position_size
    if risk_notes:
        state["risk_note"] = "；".join(risk_notes)

    logger.info(
        f"Trade allowed: action={action} rule={rule_signal} "
        f"risk={risk_level} confidence={confidence} "
        f"position={position_size['ratio']}"
    )
    return state


def _volatility_adjusted_threshold(volatility: str) -> Dict[str, float]:
    """根据波动率调整置信度阈值 — 高波动需要更高置信度"""
    if volatility == "high":
        return {"min": 0.5, "rule_hold": 0.7, "conflict": 0.8}
    elif volatility == "low":
        return {"min": 0.35, "rule_hold": 0.55, "conflict": 0.65}
    # medium
    return {"min": 0.4, "rule_hold": 0.6, "conflict": 0.7}


def _check_earnings_proximity(fundamental_view: dict) -> str:
    """检查是否临近财报日"""
    ec = fundamental_view.get("earnings_calendar", {})
    if not ec:
        return ""
    days_away = ec.get("days_away")
    if days_away is not None and 0 <= days_away <= 3:
        date = ec.get("next_date", "?")
        hour = ec.get("hour", "")
        return f"财报{days_away}天后({date} {hour})"
    return ""


def _suggest_position_size(
    confidence: float, volatility: str, risk_level: str, near_earnings: bool
) -> Dict[str, Any]:
    """根据多维度因素建议仓位比例"""
    base = 1.0

    # 置信度调整
    if confidence >= 0.8:
        base *= 1.0
    elif confidence >= 0.6:
        base *= 0.7
    else:
        base *= 0.5

    # 波动率调整
    vol_factor = {"high": 0.5, "medium": 0.8, "low": 1.0}.get(volatility, 0.8)
    base *= vol_factor

    # 风险等级调整
    risk_factor = {"low": 1.0, "medium": 0.7, "high": 0.3}.get(risk_level, 0.5)
    base *= risk_factor

    # 财报临近减仓
    if near_earnings:
        base *= 0.5

    ratio = round(max(0.1, min(1.0, base)), 2)

    if ratio >= 0.7:
        label = "标准仓位"
    elif ratio >= 0.4:
        label = "轻仓"
    else:
        label = "极轻仓"

    return {"ratio": ratio, "label": label}


def _signals_conflict(rule_signal: str, llm_action: str) -> bool:
    return (
        (rule_signal == "buy" and llm_action == "sell")
        or (rule_signal == "sell" and llm_action == "buy")
    )
