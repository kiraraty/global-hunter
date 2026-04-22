from typing import Annotated, TypedDict, List, Dict
from langgraph.graph.message import add_messages

class InvestDebateState(TypedDict):
    bull_history: str
    bear_history: str
    history: str
    current_response: str
    judge_decision: str
    count: int

class RiskDebateState(TypedDict):
    aggressive_history: str
    conservative_history: str
    neutral_history: str
    history: str
    latest_speaker: str
    current_aggressive_response: str
    current_conservative_response: str
    current_neutral_response: str
    judge_decision: str
    count: int

class StockAgentState(TypedDict):
    messages: Annotated[List, add_messages]
    symbol: str
    trade_date: str
    
    # --- 全球联动上下文 ---
    us_market_report: str         # 昨晚美股大盘表现
    linkage_leads: List[Dict]     # 识别出的领涨映射机会
    current_sector: str           # 当前分析的行业板块
    
    # --- 各 Analyst 报告 ---
    market_report: str
    sentiment_report: str
    news_report: str
    fundamentals_report: str
    
    # --- 辩论与决策 ---
    investment_debate_state: InvestDebateState
    investment_plan: str
    trader_investment_plan: str
    risk_debate_state: RiskDebateState
    final_trade_decision: str

