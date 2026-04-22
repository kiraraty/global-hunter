"""Picker Agent 状态定义"""
import operator
from typing import TypedDict, Optional, Dict, Any, List, Annotated


class PickerState(TypedDict, total=False):
    # 输入
    sectors: List[str]                              # 要筛选的板块 key 列表
    top_n: int                                      # 最终选几只

    # 并行采集输出
    macro_data: Optional[Dict[str, Any]]            # MacroService 输出
    sector_rankings: Optional[List[Dict[str, Any]]] # 11 板块 ETF 排名
    market_news: Optional[List[Dict[str, Any]]]     # 市场新闻
    screener_results: Dict[str, Any]                # {sector_key: screener_output}
    data_sources: Annotated[Dict, operator.or_]     # 数据源状态追踪

    # LLM 输出
    picks: Optional[List[Dict[str, Any]]]           # 精选股票列表
    macro_summary: Optional[str]                    # 宏观环境总结
    sector_rationale: Optional[str]                 # 板块配置理由
    risk_factors: Optional[List[str]]               # 风险提示
    reasoning: Optional[str]                        # 完整推理过程
    llm_model: Optional[str]
    llm_prompt: Optional[str]
    llm_response: Optional[str]
    error: Optional[str]
