"""Analysis API router"""
import asyncio
import json
import logging
from fastapi import APIRouter, Depends, Query, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from agent.services.stock_data import run_stock_analysis
from main import run_agent, run_agent_streaming
from server.database import get_db
from server.models import StockAnalysis
from server.schemas import (
    AnalysisRequest, AnalysisResponse, AnalysisHistoryItem,
    AnalysisDetail, HumanLabelRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def build_analysis_record(symbol, timeframe, tech, market, agent_result):
    """构建 StockAnalysis ORM 对象，单股和批量共用"""
    llm_view = agent_result.get("llm_view") or {}
    news_view = agent_result.get("news_view") or {}
    fundamental_view = agent_result.get("fundamental_view") or {}
    macro_view = agent_result.get("macro_view") or {}
    sector_view = agent_result.get("sector_view") or {}
    bull_case = agent_result.get("bull_case") or {}
    bear_case = agent_result.get("bear_case") or {}
    allow_trade = agent_result.get("allow_trade", False)

    final_signal = llm_view.get("action", tech["signal"])
    if final_signal == "hold":
        final_signal = tech["signal"]

    return StockAnalysis(
        symbol=symbol,
        timeframe=timeframe,
        signal=final_signal,
        trend=tech["trend"],
        rsi=tech["rsi"],
        volatility=tech["volatility"],
        volume_trend=tech["volume_trend"],
        breakout=tech["breakout"],
        strength_score=tech["strength_score"],
        price=market["price"],
        change_1d=market["change_1d"],
        volume=market["volume"],
        tech_summary_json=json.dumps(tech, default=str),
        market_summary_json=json.dumps(market, default=str),
        news_json=json.dumps(news_view, ensure_ascii=False) if news_view else None,
        fundamental_json=json.dumps(fundamental_view, ensure_ascii=False) if fundamental_view else None,
        macro_json=json.dumps(macro_view, ensure_ascii=False, default=str) if macro_view else None,
        sector_json=json.dumps(sector_view, ensure_ascii=False) if sector_view else None,
        bull_case_json=json.dumps(bull_case, ensure_ascii=False) if bull_case else None,
        bear_case_json=json.dumps(bear_case, ensure_ascii=False) if bear_case else None,
        verdict_json=json.dumps(llm_view.get("verdict"), ensure_ascii=False) if llm_view.get("verdict") else None,
        llm_action=llm_view.get("action"),
        llm_sentiment=llm_view.get("sentiment"),
        llm_risk_level=llm_view.get("risk_level"),
        llm_confidence=llm_view.get("confidence"),
        llm_narrative=llm_view.get("narrative"),
        llm_reasoning=llm_view.get("reasoning"),
        allow_trade=allow_trade,
        llm_prompt=llm_view.get("_prompt"),
        llm_response=llm_view.get("_response"),
        llm_model=llm_view.get("_model"),
        rule_signal=tech["signal"],
    )


@router.get("/api/analysis/stream")
async def stream_analysis(
    symbol: str = Query(...),
    timeframe: str = Query("1d"),
    db: Session = Depends(get_db),
):
    """SSE 流式分析：实时推送每个步骤的进度，完成后推送完整结果"""
    symbol = symbol.upper().strip()
    queue = asyncio.Queue()
    loop = asyncio.get_event_loop()

    def send_event(step, status, msg=None, detail=None):
        evt = {"step": step, "status": status, "msg": msg}
        if detail:
            evt["detail"] = detail
        asyncio.run_coroutine_threadsafe(
            queue.put(evt),
            loop,
        )

    def _fmt(obj):
        return json.dumps(obj, ensure_ascii=False, default=str)

    async def generate():
        # 1. 技术分析
        yield f"data: {_fmt({'step': 'tech_analysis', 'status': 'running'})}\n\n"

        tech_result = await asyncio.to_thread(run_stock_analysis, symbol, timeframe)

        if "error" in tech_result:
            yield f"data: {_fmt({'step': 'error', 'status': 'error', 'msg': tech_result['error']})}\n\n"
            return

        tech = tech_result["tech_summary"]
        market = tech_result["market_summary"]

        tech_msg = f"{tech.get('signal','?').upper()} | RSI {tech.get('rsi',0):.0f} | {tech.get('trend','?')} | ${market.get('price',0):,.2f}"
        tech_full = (
            f"信号: {tech.get('signal','?').upper()}\n"
            f"趋势: {tech.get('trend','?')}\n"
            f"RSI: {tech.get('rsi',0):.1f}\n"
            f"波动率: {tech.get('volatility','?')}\n"
            f"成交量趋势: {tech.get('volume_trend','?')}\n"
            f"布林带突破: {'是' if tech.get('breakout') else '否'}\n"
            f"信号强度: {tech.get('strength_score','?')}\n"
            f"\n价格: ${market.get('price',0):,.2f}\n"
            f"日涨跌: {market.get('change_1d',0)}%\n"
            f"成交量: {market.get('volume','?')}"
        )
        yield f"data: {_fmt({'step': 'tech_analysis', 'status': 'done', 'msg': tech_msg, 'detail': tech_full})}\n\n"

        # 2. 通知 4 个采集 agent 开始
        for name in ("news_agent", "fundamental_agent", "macro_agent", "sector_agent"):
            yield f"data: {_fmt({'step': name, 'status': 'running'})}\n\n"

        # 3. Agent 流式执行
        def progress_callback(step, status, msg=None, detail=None):
            send_event(step, status, msg, detail)

        def run_in_thread():
            return run_agent_streaming(symbol, tech, market, callback=progress_callback)

        agent_task = loop.run_in_executor(None, run_in_thread)

        # 持续从 queue 读事件并推送 SSE
        while not agent_task.done():
            try:
                event = await asyncio.wait_for(queue.get(), timeout=0.3)
                yield f"data: {_fmt(event)}\n\n"
            except asyncio.TimeoutError:
                # 发送心跳保持连接
                yield ": heartbeat\n\n"

        # 排空剩余事件
        while not queue.empty():
            event = await queue.get()
            yield f"data: {_fmt(event)}\n\n"

        # 4. 获取结果、存库
        agent_result = agent_task.result()

        # ML 特征沉淀 + 预测
        ml_result = None
        try:
            from ml_feature_hook import extract_and_save
            ml_result = extract_and_save(symbol, timeframe, tech, market, agent_result)
        except Exception:
            logger.warning("[ML] feature save failed", exc_info=True)

        try:
            record = build_analysis_record(symbol, timeframe, tech, market, agent_result)
            db.add(record)
            db.commit()
            db.refresh(record)

            final = {
                "id": record.id,
                "created_at": str(record.created_at),
                "symbol": record.symbol,
                "timeframe": record.timeframe,
                "signal": record.signal,
                "trend": record.trend,
                "rsi": record.rsi,
                "volatility": record.volatility,
                "volume_trend": record.volume_trend,
                "breakout": record.breakout,
                "strength_score": record.strength_score,
                "price": record.price,
                "change_1d": record.change_1d,
                "volume": record.volume,
                "tech_summary": tech,
                "market_summary": market,
                "llm_action": record.llm_action,
                "llm_sentiment": record.llm_sentiment,
                "llm_risk_level": record.llm_risk_level,
                "llm_confidence": record.llm_confidence,
                "llm_narrative": record.llm_narrative,
                "llm_reasoning": record.llm_reasoning,
                "verdict": json.loads(record.verdict_json) if record.verdict_json else None,
                "allow_trade": record.allow_trade,
                "ml_prediction": (ml_result or {}).get("ml_prediction"),
            }
        except Exception as e:
            logger.error(f"SSE save failed: {e}")
            final = {"error": str(e)}

        yield f"data: {_fmt({'step': 'complete', 'status': 'done', 'result': final})}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/analysis")
def create_analysis(req: AnalysisRequest, db: Session = Depends(get_db)):
    # 1. 技术分析
    analysis = run_stock_analysis(req.symbol, req.timeframe)
    if "error" in analysis:
        raise HTTPException(status_code=500, detail=analysis["error"])

    tech = analysis["tech_summary"]
    market = analysis["market_summary"]

    # 2. Agent 辩论
    agent_result = run_agent(req.symbol, tech, market)

    # 3. 存库
    record = build_analysis_record(req.symbol, req.timeframe, tech, market, agent_result)
    db.add(record)
    db.commit()
    db.refresh(record)

    return AnalysisResponse(
        id=record.id,
        created_at=record.created_at,
        symbol=record.symbol,
        timeframe=record.timeframe,
        signal=record.signal,
        trend=record.trend,
        rsi=record.rsi,
        volatility=record.volatility,
        volume_trend=record.volume_trend,
        breakout=record.breakout,
        strength_score=record.strength_score,
        price=record.price,
        change_1d=record.change_1d,
        volume=record.volume,
        tech_summary=tech,
        market_summary=market,
        llm_action=record.llm_action,
        llm_sentiment=record.llm_sentiment,
        llm_risk_level=record.llm_risk_level,
        llm_confidence=record.llm_confidence,
        llm_narrative=record.llm_narrative,
        allow_trade=record.allow_trade,
    )


@router.get("/api/analysis/history")
def get_history(
    symbol: str = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    q = db.query(StockAnalysis)
    if symbol:
        q = q.filter(StockAnalysis.symbol == symbol)
    total = q.count()
    records = (
        q.order_by(StockAnalysis.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "items": [AnalysisHistoryItem.model_validate(r) for r in records],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/api/analysis/{record_id}")
def get_detail(record_id: int, db: Session = Depends(get_db)):
    record = db.query(StockAnalysis).filter(StockAnalysis.id == record_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Record not found")

    return AnalysisDetail(
        id=record.id,
        created_at=record.created_at,
        symbol=record.symbol,
        timeframe=record.timeframe,
        signal=record.signal,
        trend=record.trend,
        rsi=record.rsi,
        volatility=record.volatility,
        volume_trend=record.volume_trend,
        breakout=record.breakout,
        strength_score=record.strength_score,
        price=record.price,
        change_1d=record.change_1d,
        volume=record.volume,
        tech_summary=json.loads(record.tech_summary_json) if record.tech_summary_json else None,
        market_summary=json.loads(record.market_summary_json) if record.market_summary_json else None,
        news=json.loads(record.news_json) if record.news_json else None,
        fundamental=json.loads(record.fundamental_json) if record.fundamental_json else None,
        macro=json.loads(record.macro_json) if record.macro_json else None,
        sector=json.loads(record.sector_json) if record.sector_json else None,
        bull_case=json.loads(record.bull_case_json) if record.bull_case_json else None,
        bear_case=json.loads(record.bear_case_json) if record.bear_case_json else None,
        verdict=json.loads(record.verdict_json) if record.verdict_json else None,
        llm_action=record.llm_action,
        llm_sentiment=record.llm_sentiment,
        llm_risk_level=record.llm_risk_level,
        llm_confidence=record.llm_confidence,
        llm_narrative=record.llm_narrative,
        llm_reasoning=record.llm_reasoning,
        allow_trade=record.allow_trade,
        llm_prompt=record.llm_prompt,
        llm_response=record.llm_response,
        llm_model=record.llm_model,
        rule_signal=record.rule_signal,
        price_after_1d=record.price_after_1d,
        price_after_1w=record.price_after_1w,
        price_change_1d=record.price_change_1d,
        price_change_1w=record.price_change_1w,
        human_label=record.human_label,
        human_note=record.human_note,
    )


@router.put("/api/analysis/{record_id}/label")
def update_label(record_id: int, body: HumanLabelRequest, db: Session = Depends(get_db)):
    if body.label not in ("correct", "wrong", "neutral"):
        raise HTTPException(status_code=400, detail="label must be correct/wrong/neutral")

    record = db.query(StockAnalysis).filter(StockAnalysis.id == record_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Record not found")

    record.human_label = body.label
    record.human_note = body.note
    db.commit()
    return {"id": record_id, "human_label": record.human_label, "human_note": record.human_note}
