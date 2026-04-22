"""Pydantic schemas for stock analysis API"""
from datetime import datetime
from typing import Optional, Dict, Any
from pydantic import BaseModel


class AnalysisRequest(BaseModel):
    symbol: str = "AAPL"
    timeframe: str = "1d"


class AnalysisResponse(BaseModel):
    id: int
    created_at: datetime
    symbol: str
    timeframe: str
    signal: str
    trend: str
    rsi: float
    volatility: str
    volume_trend: str
    breakout: bool
    strength_score: float
    price: float
    change_1d: float
    volume: float
    tech_summary: Dict[str, Any]
    market_summary: Dict[str, Any]
    llm_action: Optional[str] = None
    llm_sentiment: Optional[str] = None
    llm_risk_level: Optional[str] = None
    llm_confidence: Optional[float] = None
    llm_narrative: Optional[str] = None
    allow_trade: Optional[bool] = None

    class Config:
        from_attributes = True


class AnalysisHistoryItem(BaseModel):
    id: int
    created_at: datetime
    symbol: str
    timeframe: str
    signal: str
    trend: str
    rsi: float
    strength_score: float
    price: float
    change_1d: float
    llm_action: Optional[str] = None
    llm_sentiment: Optional[str] = None
    llm_confidence: Optional[float] = None
    llm_narrative: Optional[str] = None
    allow_trade: Optional[bool] = None
    human_label: Optional[str] = None

    class Config:
        from_attributes = True


class AnalysisDetail(BaseModel):
    id: int
    created_at: datetime
    symbol: str
    timeframe: str
    signal: str
    trend: str
    rsi: float
    volatility: str
    volume_trend: str
    breakout: bool
    strength_score: float
    price: float
    change_1d: float
    volume: float
    tech_summary: Optional[Dict[str, Any]] = None
    market_summary: Optional[Dict[str, Any]] = None
    news: Optional[Any] = None
    fundamental: Optional[Dict[str, Any]] = None
    macro: Optional[Dict[str, Any]] = None
    sector: Optional[Dict[str, Any]] = None
    bull_case: Optional[Dict[str, Any]] = None
    bear_case: Optional[Dict[str, Any]] = None
    verdict: Optional[Dict[str, Any]] = None
    llm_action: Optional[str] = None
    llm_sentiment: Optional[str] = None
    llm_risk_level: Optional[str] = None
    llm_confidence: Optional[float] = None
    llm_narrative: Optional[str] = None
    llm_reasoning: Optional[str] = None
    allow_trade: Optional[bool] = None
    llm_prompt: Optional[str] = None
    llm_response: Optional[str] = None
    llm_model: Optional[str] = None
    rule_signal: Optional[str] = None
    price_after_1d: Optional[float] = None
    price_after_1w: Optional[float] = None
    price_change_1d: Optional[float] = None
    price_change_1w: Optional[float] = None
    human_label: Optional[str] = None
    human_note: Optional[str] = None


class HumanLabelRequest(BaseModel):
    label: str
    note: Optional[str] = None
