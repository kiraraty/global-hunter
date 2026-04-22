"""LangGraph workflow - 美股分析多 Agent 并行架构

工作流:
  START ──┬── news_agent        ──┬── decision_agent ── risk_gate ── END
          ├── fundamental_agent  ─┤
          ├── macro_agent       ──┤
          └── sector_agent      ──┘
"""
import logging
from langgraph.graph import StateGraph, START, END
from langgraph.types import RetryPolicy
from agent.state import StockAgentState
from agent.agents import (
    news_agent_node,
    fundamental_agent_node,
    macro_agent_node,
    sector_agent_node,
    decision_agent_node,
)
from agent.nodes.risk_check import risk_check_node

logger = logging.getLogger(__name__)

_COLLECTION_RETRY = RetryPolicy(max_attempts=2, initial_interval=2.0)


def create_agent_graph():
    """创建美股分析多 Agent 并行工作流"""
    workflow = StateGraph(StockAgentState)

    # 采集 Agent（4 路并行）
    workflow.add_node("news_agent", news_agent_node, retry=_COLLECTION_RETRY)
    workflow.add_node("fundamental_agent", fundamental_agent_node, retry=_COLLECTION_RETRY)
    workflow.add_node("macro_agent", macro_agent_node, retry=_COLLECTION_RETRY)
    workflow.add_node("sector_agent", sector_agent_node, retry=_COLLECTION_RETRY)

    # 决策 Agent（Bull/Bear 辩论 + Judge 裁决）
    workflow.add_node("decision_agent", decision_agent_node)

    # 风控
    workflow.add_node("risk_gate", risk_check_node)

    # Fan-out: START → 4 个采集 Agent 并行
    workflow.add_edge(START, "news_agent")
    workflow.add_edge(START, "fundamental_agent")
    workflow.add_edge(START, "macro_agent")
    workflow.add_edge(START, "sector_agent")

    # Fan-in: 4 个采集 Agent 完成后 → decision_agent
    workflow.add_edge("news_agent", "decision_agent")
    workflow.add_edge("fundamental_agent", "decision_agent")
    workflow.add_edge("macro_agent", "decision_agent")
    workflow.add_edge("sector_agent", "decision_agent")

    # 串行: decision → risk → END
    workflow.add_edge("decision_agent", "risk_gate")
    workflow.add_edge("risk_gate", END)

    return workflow.compile()
