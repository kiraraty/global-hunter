"""Picker Agent Graph — 3 并行采集 + 1 LLM 综合选股

工作流:
  START ──┬── collect_macro    ──┬── pick_stocks ── END
          ├── collect_sectors  ──┤
          └── collect_screener ──┘
"""
import os
import json
import logging
from datetime import datetime
from typing import Dict, Any, List
from concurrent.futures import ThreadPoolExecutor, as_completed

from langgraph.graph import StateGraph, START, END
from langgraph.types import RetryPolicy

from agent.picker.state import PickerState
from agent.services.macro_service import MacroService
from agent.services.sector_service import SectorService
from agent.services.news_service import StockNewsService
from agent.services.screener_service import ScreenerService, SECTOR_PRESETS
from agent.agents.decision_agent import _create_llm, _parse_llm_json

logger = logging.getLogger(__name__)

_COLLECTION_RETRY = RetryPolicy(max_attempts=2, initial_interval=2.0)


# ── 采集节点 ─────────────────────────────────────────────────

def collect_macro_node(state: PickerState) -> Dict[str, Any]:
    """采集宏观数据: SPY/QQQ/GLD/TLT/UUP + 经济日历"""
    try:
        data = MacroService().get_macro_data()
        return {"macro_data": data, "data_sources": {"macro": "ok"}}
    except Exception as e:
        logger.error(f"[Picker] collect_macro failed: {e}")
        return {"macro_data": {}, "data_sources": {"macro": str(e)}}


def collect_sectors_node(state: PickerState) -> Dict[str, Any]:
    """采集板块排名 + 市场新闻"""
    rankings = []
    news = []
    try:
        rankings = SectorService().get_all_sector_rankings()
    except Exception as e:
        logger.error(f"[Picker] sector rankings failed: {e}")
    try:
        news = StockNewsService().fetch_market_news()
    except Exception as e:
        logger.error(f"[Picker] market news failed: {e}")
    return {
        "sector_rankings": rankings,
        "market_news": news,
        "data_sources": {"sectors": "ok" if rankings else "failed"},
    }


def collect_screener_node(state: PickerState) -> Dict[str, Any]:
    """对每个目标板块跑 Screener，并行筛选"""
    sectors = state.get("sectors") or list(SECTOR_PRESETS.keys())
    screener = ScreenerService()
    results = {}

    def _screen_one(sector_key: str) -> tuple:
        try:
            return sector_key, screener.screen(sector=sector_key, top_n=10)
        except Exception as e:
            logger.warning(f"[Picker] screener {sector_key} failed: {e}")
            return sector_key, {"error": str(e)}

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(_screen_one, s): s for s in sectors}
        for future in as_completed(futures):
            key, data = future.result(timeout=120)
            results[key] = data

    return {
        "screener_results": results,
        "data_sources": {"screener": "ok"},
    }


# ── LLM 综合选股节点 ────────────────────────────────────────

_PICKER_PROMPT = """你是专业美股投资组合策略师。基于当前宏观环境、板块表现和筛选数据，从候选股中选出最佳自选股。

当前时间：{current_time}

【宏观环境】
{macro_text}

【板块排名 (近1月涨跌幅)】
{sector_rankings_text}

【市场新闻】
{market_news_text}

【各板块筛选结果】
{screener_text}

规则：
1. 从候选股中选出 {top_n} 只最值得关注的股票
2. 优先选择与宏观环境一致的板块中的股票
3. 板块内优先选 screener 评分高 + 基本面强的
4. 分散到 3-5 个板块，除非宏观强烈偏向集中
5. 每只股票说明选择理由（1-2句话）
6. 给出宏观环境总结和板块配置理由

请严格输出 JSON，不要添加其他内容：
{{
  "macro_context": "宏观环境总结（2-3句话）",
  "sector_allocation": "板块配置理由（2-3句话）",
  "picks": [
    {{
      "symbol": "股票代码",
      "sector": "所属板块",
      "price": 当前价格,
      "score": screener评分,
      "reason": "选择理由"
    }}
  ],
  "risk_factors": ["风险因素1", "风险因素2"],
  "reasoning": "完整推理过程（3-5段）"
}}"""


def pick_stocks_node(state: PickerState) -> Dict[str, Any]:
    """LLM 综合分析，输出精选股票列表"""
    top_n = state.get("top_n", 10)
    macro_data = state.get("macro_data") or {}
    sector_rankings = state.get("sector_rankings") or []
    market_news = state.get("market_news") or []
    screener_results = state.get("screener_results") or {}

    macro_text = _format_macro(macro_data)
    sector_rankings_text = _format_sector_rankings(sector_rankings)
    market_news_text = _format_market_news(market_news)
    screener_text = _format_screener_results(screener_results)

    prompt = _PICKER_PROMPT.format(
        current_time=datetime.now().strftime("%Y-%m-%d %H:%M"),
        macro_text=macro_text,
        sector_rankings_text=sector_rankings_text,
        market_news_text=market_news_text,
        screener_text=screener_text,
        top_n=top_n,
    )

    try:
        llm = _create_llm()
        response = llm.invoke(prompt)
        content = response.content.strip()
        result = _parse_llm_json(content)

        model_name = os.getenv("LLM_MODEL", "minimaxai/minimax-m2.1")

        return {
            "picks": result.get("picks", []),
            "macro_summary": result.get("macro_context", ""),
            "sector_rationale": result.get("sector_allocation", ""),
            "risk_factors": result.get("risk_factors", []),
            "reasoning": result.get("reasoning", ""),
            "llm_model": model_name,
            "llm_prompt": prompt,
            "llm_response": content,
        }
    except Exception as e:
        logger.error(f"[Picker] LLM pick_stocks failed: {e}")
        return {"error": str(e), "picks": []}


# ── 格式化函数 ───────────────────────────────────────────────

def _format_macro(macro_data: Dict[str, Any]) -> str:
    if not macro_data:
        return "无宏观数据"
    lines = []
    for key, label in [("spy", "标普500"), ("qqq", "纳斯达克"), ("gld", "黄金"), ("tlt", "美债20Y"), ("uup", "美元")]:
        q = macro_data.get(key)
        if q and q.get("price"):
            lines.append(f"{label}: {q['price']} ({q.get('change_pct', 0):+.2f}%) - {q.get('signal', '')}")
    events = macro_data.get("upcoming_events", [])
    if events:
        lines.append("\n近期经济事件:")
        for e in events[:5]:
            impact_tag = "高" if e.get("impact") == "High" else "中"
            lines.append(f"  [{impact_tag}] {e.get('event', '?')}")
    bias = macro_data.get("macro_bias", "neutral")
    summary = macro_data.get("macro_summary", "")
    if summary:
        lines.append(f"\n宏观偏向: {bias}, {summary}")
    return "\n".join(lines) if lines else "无宏观数据"


def _format_sector_rankings(rankings: List[Dict]) -> str:
    if not rankings:
        return "无板块排名数据"
    lines = []
    for i, r in enumerate(rankings, 1):
        lines.append(f"{i}. {r['sector']} ({r['etf']}): {r.get('change_1m', 0):+.1f}%")
    return "\n".join(lines)


def _format_market_news(news: List[Dict]) -> str:
    if not news:
        return "无市场新闻"
    lines = []
    for i, n in enumerate(news[:8], 1):
        lines.append(f"{i}. [{n.get('source', '')}] {n.get('title', '')}")
    return "\n".join(lines)


def _format_screener_results(results: Dict[str, Any]) -> str:
    if not results:
        return "无筛选数据"
    lines = []
    for sector_key, data in results.items():
        if "error" in data:
            lines.append(f"\n【{sector_key}】筛选失败: {data['error']}")
            continue
        stocks = data.get("results", [])
        passed = data.get("total_passed", 0)
        lines.append(f"\n【{sector_key}】通过筛选: {passed} 只，展示 top {len(stocks)}:")
        for s in stocks[:10]:
            pe_str = f"PE={s['pe_ratio']:.1f}" if s.get("pe_ratio") else "PE=N/A"
            lines.append(
                f"  {s['symbol']}: ${s.get('price', 0):.2f}, {pe_str}, "
                f"评分={s.get('score', 0):.1f}, 趋势={s.get('trend', '?')}, "
                f"RSI={s.get('rsi', 0):.0f}, 1月涨跌={s.get('change_1m', 0):+.1f}%"
            )
    return "\n".join(lines)


# ── 图编排 ───────────────────────────────────────────────────

def create_picker_graph():
    """创建 Picker Agent 工作流"""
    workflow = StateGraph(PickerState)

    workflow.add_node("collect_macro", collect_macro_node, retry=_COLLECTION_RETRY)
    workflow.add_node("collect_sectors", collect_sectors_node, retry=_COLLECTION_RETRY)
    workflow.add_node("collect_screener", collect_screener_node, retry=_COLLECTION_RETRY)
    workflow.add_node("pick_stocks", pick_stocks_node)

    # Fan-out: 3 路并行采集
    workflow.add_edge(START, "collect_macro")
    workflow.add_edge(START, "collect_sectors")
    workflow.add_edge(START, "collect_screener")

    # Fan-in: 采集完成 → LLM 综合
    workflow.add_edge("collect_macro", "pick_stocks")
    workflow.add_edge("collect_sectors", "pick_stocks")
    workflow.add_edge("collect_screener", "pick_stocks")

    workflow.add_edge("pick_stocks", END)

    return workflow.compile()
