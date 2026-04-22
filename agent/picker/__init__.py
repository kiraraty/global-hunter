"""Stock Picker Agent — LLM 驱动的智能选股

用法:
    from agent.picker import run_picker
    result = run_picker(sectors=["tech", "semiconductor"], top_n=10)
"""
import logging
from typing import List, Optional, Dict, Any, Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from agent.picker.graph import (
    create_picker_graph,
    collect_macro_node, collect_sectors_node, collect_screener_node, pick_stocks_node,
)
from agent.services.screener_service import SECTOR_PRESETS

logger = logging.getLogger("stock-agent")


def run_picker(
    sectors: Optional[List[str]] = None,
    top_n: int = 10,
) -> Dict[str, Any]:
    """执行智能选股，返回完整结果"""
    if sectors:
        sectors = [s for s in sectors if s in SECTOR_PRESETS]
    if not sectors:
        sectors = list(SECTOR_PRESETS.keys())

    logger.info(f"[Picker] Starting: sectors={sectors}, top_n={top_n}")

    graph = create_picker_graph()
    initial_state = {
        "sectors": sectors,
        "top_n": top_n,
        "screener_results": {},
        "data_sources": {},
    }

    result = graph.invoke(initial_state)

    logger.info(f"[Picker] Done: {len(result.get('picks', []))} picks")
    return result


def run_picker_streaming(
    sectors: Optional[List[str]] = None,
    top_n: int = 10,
    callback: Optional[Callable] = None,
) -> Dict[str, Any]:
    """执行智能选股，通过 callback 报告每步进度

    callback(step, status, msg=None, detail=None)
    """
    if sectors:
        sectors = [s for s in sectors if s in SECTOR_PRESETS]
    if not sectors:
        sectors = list(SECTOR_PRESETS.keys())

    cb = callback or (lambda *a, **kw: None)
    state = {
        "sectors": sectors,
        "top_n": top_n,
        "screener_results": {},
        "data_sources": {},
    }

    # 3 parallel collection nodes
    cb("collect_macro", "running")
    cb("collect_sectors", "running")
    cb("collect_screener", "running")

    def _run_macro():
        r = collect_macro_node(state)
        macro = r.get("macro_data", {})
        bias = macro.get("macro_bias", "neutral")
        summary = macro.get("macro_summary", "")
        msg = f"{bias}" + (f" - {summary[:60]}" if summary else "")
        cb("collect_macro", "done", msg=msg)
        return r

    def _run_sectors():
        r = collect_sectors_node(state)
        rankings = r.get("sector_rankings", [])
        msg = f"{len(rankings)} 个板块排名"
        if rankings:
            top = rankings[0]
            msg += f" | Top: {top.get('sector', '?')} ({top.get('change_1m', 0):+.1f}%)"
        cb("collect_sectors", "done", msg=msg)
        return r

    def _run_screener():
        r = collect_screener_node(state)
        results = r.get("screener_results", {})
        total = sum(
            d.get("total_passed", 0)
            for d in results.values()
            if isinstance(d, dict) and "total_passed" in d
        )
        msg = f"{len(results)} 板块筛选完成, {total} 只候选"
        cb("collect_screener", "done", msg=msg)
        return r

    with ThreadPoolExecutor(max_workers=3) as executor:
        f_macro = executor.submit(_run_macro)
        f_sectors = executor.submit(_run_sectors)
        f_screener = executor.submit(_run_screener)

        for f in as_completed([f_macro, f_sectors, f_screener]):
            result = f.result(timeout=120)
            state.update(result)

    # LLM pick
    cb("pick_stocks", "running")
    try:
        llm_result = pick_stocks_node(state)
        state.update(llm_result)
        picks = llm_result.get("picks", [])
        msg = f"{len(picks)} 只精选" if picks else "选股完成"
        cb("pick_stocks", "done", msg=msg)
    except Exception as e:
        cb("pick_stocks", "error", msg=str(e))
        state["error"] = str(e)
        state["picks"] = []

    return state
