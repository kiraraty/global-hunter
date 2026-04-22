"""ORM models for stock analysis records"""
from datetime import datetime, timezone, timedelta
from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, Text
from server.database import Base

BJT = timezone(timedelta(hours=8))


def now_bjt():
    return datetime.now(BJT).replace(tzinfo=None)


class StockAnalysis(Base):
    __tablename__ = "stock_analysis"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=now_bjt)
    symbol = Column(String(20), index=True)
    timeframe = Column(String(10))
    signal = Column(String(10))
    trend = Column(String(30))
    rsi = Column(Float)
    volatility = Column(String(10))
    volume_trend = Column(String(10))
    breakout = Column(Boolean)
    strength_score = Column(Float)
    price = Column(Float)
    change_1d = Column(Float)
    volume = Column(Float)

    # JSON 快照
    tech_summary_json = Column(Text)
    market_summary_json = Column(Text)
    news_json = Column(Text, nullable=True)
    fundamental_json = Column(Text, nullable=True)
    macro_json = Column(Text, nullable=True)
    sector_json = Column(Text, nullable=True)
    bull_case_json = Column(Text, nullable=True)
    bear_case_json = Column(Text, nullable=True)
    verdict_json = Column(Text, nullable=True)

    # LLM 输出
    llm_action = Column(String(10), nullable=True)
    llm_sentiment = Column(String(10), nullable=True)
    llm_risk_level = Column(String(10), nullable=True)
    llm_confidence = Column(Float, nullable=True)
    llm_narrative = Column(Text, nullable=True)
    llm_reasoning = Column(Text, nullable=True)
    allow_trade = Column(Boolean, nullable=True)

    # Prompt & Response
    llm_prompt = Column(Text, nullable=True)
    llm_response = Column(Text, nullable=True)
    llm_model = Column(String(50), nullable=True)
    rule_signal = Column(String(10), nullable=True)

    # 事后价格验证
    price_after_1d = Column(Float, nullable=True)
    price_after_1w = Column(Float, nullable=True)
    price_change_1d = Column(Float, nullable=True)
    price_change_1w = Column(Float, nullable=True)

    # 人工标注
    human_label = Column(String(10), nullable=True)
    human_note = Column(Text, nullable=True)


class PickerRun(Base):
    __tablename__ = "picker_run"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=now_bjt)
    sectors_json = Column(Text, nullable=True)
    top_n = Column(Integer, default=10)
    macro_json = Column(Text, nullable=True)
    sector_rankings_json = Column(Text, nullable=True)
    screener_results_json = Column(Text, nullable=True)
    picks_json = Column(Text, nullable=True)
    macro_summary = Column(Text, nullable=True)
    sector_rationale = Column(Text, nullable=True)
    risk_factors_json = Column(Text, nullable=True)
    reasoning = Column(Text, nullable=True)
    llm_prompt = Column(Text, nullable=True)
    llm_response = Column(Text, nullable=True)
    llm_model = Column(String(50), nullable=True)
    top_picks = Column(Text, nullable=True)
    total_candidates = Column(Integer, default=0)
    batch_job_id = Column(String(50), nullable=True)

    # ── 回测相关字段 ──────────────────────────────────────────
    # 每个 pick 的入场价（用于回测计算收益）
    entry_prices_json = Column(Text, nullable=True)
    # 格式: {"AAPL": 180.5, "NVDA": 875.2}

    # 回测状态
    backtest_status = Column(String(20), default="pending")  # pending/evaluated

    # 回测结果（由 PickerRunBacktest 回填）
    # 注意：这些字段是冗余缓存，完整结果在 PickerRunBacktest 表
    backtest_horizon_days = Column(Integer, nullable=True)
    backtest_mean_return_pct = Column(Float, nullable=True)
    backtest_win_rate = Column(Float, nullable=True)
    backtest_max_gain_pct = Column(Float, nullable=True)
    backtest_max_loss_pct = Column(Float, nullable=True)
    backtest_evaluated_at = Column(DateTime, nullable=True)

    # Benchmark（用于 alpha 对照）
    benchmark_ticker = Column(String(20), nullable=True)  # 如 SPY
    benchmark_return_pct = Column(Float, nullable=True)


class ScreenerRun(Base):
    __tablename__ = "screener_run"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=now_bjt)
    criteria_json = Column(Text, nullable=True)
    results_json = Column(Text, nullable=True)
    top_picks = Column(Text, nullable=True)
    total_screened = Column(Integer, default=0)
    total_passed = Column(Integer, default=0)


class GlobalHunterRun(Base):
    __tablename__ = "global_hunter_run"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=now_bjt)
    user_objective = Column(Text, nullable=True)
    
    # 原始情报
    planner_json = Column(Text, nullable=True)
    steps_json = Column(Text, nullable=True)
    flow_meta_json = Column(Text, nullable=True)
    market_report = Column(Text, nullable=True)
    hk_etfs_json = Column(Text, nullable=True)
    cn_etfs_json = Column(Text, nullable=True)
    drivers_json = Column(Text, nullable=True)
    macro_json = Column(Text, nullable=True)
    telegraphs_json = Column(Text, nullable=True)
    alert_chains_json = Column(Text, nullable=True)
    
    # LLM 结论
    llm_action = Column(String(20), nullable=True)
    llm_confidence = Column(Float, nullable=True)
    llm_risk_level = Column(String(20), nullable=True)
    llm_summary = Column(Text, nullable=True)
    llm_reasoning = Column(Text, nullable=True)
    llm_regime = Column(String(50), nullable=True)
    watch_items_json = Column(Text, nullable=True)
    risk_triggers_json = Column(Text, nullable=True)
    thesis_spec_json = Column(Text, nullable=True)
    
    # 标的分类
    tradable_json = Column(Text, nullable=True)
    caution_json = Column(Text, nullable=True)
    avoid_json = Column(Text, nullable=True)
    
    # 多空论据
    bull_case_json = Column(Text, nullable=True)
    bear_case_json = Column(Text, nullable=True)
    
    # 元数据
    model_name = Column(String(50), nullable=True)
    status = Column(String(20), default="completed")
    error_message = Column(Text, nullable=True)


class IntelligenceMessage(Base):
    __tablename__ = "intelligence_message"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=now_bjt)
    source_type = Column(String(50), index=True)
    source_name = Column(String(80), index=True)
    category = Column(String(80), index=True, nullable=True)
    query_text = Column(Text, nullable=True)
    title = Column(Text, nullable=True)
    content = Column(Text, nullable=True)
    summary = Column(Text, nullable=True)
    url = Column(Text, nullable=True)
    external_id = Column(String(255), nullable=True)
    published_at = Column(DateTime, nullable=True)
    fetched_at = Column(DateTime, default=now_bjt)
    importance_score = Column(Float, nullable=True)
    dedup_key = Column(String(64), unique=True, index=True)
    metadata_json = Column(Text, nullable=True)
    payload_json = Column(Text, nullable=True)


class GlobalHunterRunMessageLink(Base):
    __tablename__ = "global_hunter_run_message_link"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=now_bjt)
    run_id = Column(Integer, index=True)
    message_id = Column(Integer, index=True)
    role = Column(String(120), nullable=True)


class GlobalHunterEvidenceCard(Base):
    __tablename__ = "global_hunter_evidence_card"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=now_bjt)
    run_id = Column(Integer, index=True)
    category = Column(String(80), index=True)
    title = Column(Text, nullable=True)
    claim = Column(Text, nullable=True)
    direction = Column(String(20), nullable=True)
    strength = Column(Float, nullable=True)
    confidence = Column(Float, nullable=True)
    importance_score = Column(Float, nullable=True)
    why_it_matters = Column(Text, nullable=True)
    impacted_assets_json = Column(Text, nullable=True)
    invalidation_hint = Column(Text, nullable=True)
    source_message_ids_json = Column(Text, nullable=True)
    dedup_key = Column(String(64), unique=True, index=True)
    payload_json = Column(Text, nullable=True)


class GlobalHunterRunEvaluation(Base):
    __tablename__ = "global_hunter_run_evaluation"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=now_bjt)
    updated_at = Column(DateTime, default=now_bjt, onupdate=now_bjt)
    run_id = Column(Integer, index=True)
    eval_horizon_days = Column(Integer, index=True, default=7)
    status = Column(String(32), default="pending")
    evaluated_at = Column(DateTime, nullable=True)
    action_alignment = Column(String(20), nullable=True)
    regime_alignment = Column(String(20), nullable=True)
    validation_score = Column(Float, nullable=True)
    selection_edge_pct = Column(Float, nullable=True)
    growth_vs_defense_pct = Column(Float, nullable=True)
    tradable_mean_return_pct = Column(Float, nullable=True)
    caution_mean_return_pct = Column(Float, nullable=True)
    avoid_mean_return_pct = Column(Float, nullable=True)
    summary = Column(Text, nullable=True)
    symbol_returns_json = Column(Text, nullable=True)
    benchmark_returns_json = Column(Text, nullable=True)
    payload_json = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)


# ── Picker / Ensemble 评估 ──────────────────────────────────────────────────

class EnsembleDecisionLog(Base):
    """单次 Picker Run 的完整决策链路记录"""
    __tablename__ = "ensemble_decision_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=now_bjt)

    # 关联的 PickerRun
    picker_run_id = Column(Integer, index=True)

    # 量化候选池（量化模型输出的原始候选股 + 指标）
    quant_candidates_json = Column(Text, nullable=True)
    # 格式: [{"symbol": "AAPL", "momentum_5d": 2.1, "rsi": 65, "rps_20d": 78, ...}]

    # LLM 过滤
    llm_filter_prompt = Column(Text, nullable=True)
    llm_filter_response = Column(Text, nullable=True)
    llm_filter_passed_json = Column(Text, nullable=True)
    # 格式: ["AAPL", "NVDA"]
    llm_filter_rejected_json = Column(Text, nullable=True)
    # 格式: ["TSLA", "META"]

    # 宏观引擎原始值 + 判断
    macro_raw_json = Column(Text, nullable=True)
    # 格式: {"us10y": 4.52, "vix": 18.3, "dxy": 104.2, ...}
    macro_bias = Column(String(20), nullable=True)  # bullish / bearish / neutral
    macro_signals_json = Column(Text, nullable=True)
    # 格式: [{"signal": "美元走强", "direction": "bearish"}, ...]

    # Hot topics
    hot_topics_json = Column(Text, nullable=True)
    # 格式: [{"topic": "AI芯片需求爆发", "impact": "high", "related": ["NVDA", "AMD"]}, ...]

    # 最终决策
    final_picks_json = Column(Text, nullable=True)
    pick_reasoning = Column(Text, nullable=True)

    # 评估状态
    eval_status = Column(String(20), default="pending")
    eval_horizon_days = Column(Integer, default=5)


class PickerRunMetric(Base):
    """PickerRun 的量化指标展开（候选股级别指标 + 汇总得分）"""
    __tablename__ = "picker_run_metric"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=now_bjt)
    picker_run_id = Column(Integer, index=True)
    ensemble_log_id = Column(Integer, index=True, nullable=True)

    # 候选股量化指标（JSON 数组）
    candidate_metrics_json = Column(Text, nullable=True)
    # 格式: [
    #   {"symbol": "AAPL", "momentum_5d": 2.1, "momentum_10d": 3.2, "momentum_20d": 4.5,
    #    "rsi": 65, "rps_20d": 78, "rps_60d": 82, "pe_ratio": 28.5,
    #    "sector": "technology", "score": 85.2},
    #   ...
    # ]

    # 汇总市场/策略层面得分
    market_momentum_score = Column(Float, nullable=True)   # 0-100
    sector_spread_score = Column(Float, nullable=True)     # 0-100
    macro_regime_score = Column(Float, nullable=True)     # 0-100

    # 命中率统计
    quant_pass_count = Column(Integer, default=0)   # 量化模型输出的候选数
    llm_pass_count = Column(Integer, default=0)    # LLM 过滤后留下的数量
    llm_filter_hit_rate = Column(Float, nullable=True)  # llm_pass_count / quant_pass_count


class PickerRunBacktest(Base):
    """PickerRun 的回测结果"""
    __tablename__ = "picker_run_backtest"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=now_bjt)
    picker_run_id = Column(Integer, index=True)
    ensemble_log_id = Column(Integer, index=True, nullable=True)

    # 回测参数
    eval_horizon_days = Column(Integer, default=5)
    eval_status = Column(String(32), default="pending")  # pending/running/completed/failed
    evaluated_at = Column(DateTime, nullable=True)

    # 每个标的收益明细
    symbol_returns_json = Column(Text, nullable=True)
    # 格式: [
    #   {"symbol": "AAPL", "entry_price": 180.5, "exit_price": 185.2,
    #    "return_pct": 2.6, "holding_days": 5, "win": true},
    #   ...
    # ]

    # 汇总统计
    mean_return_pct = Column(Float, nullable=True)
    win_rate = Column(Float, nullable=True)
    max_gain_pct = Column(Float, nullable=True)
    max_loss_pct = Column(Float, nullable=True)

    # 对照组（纯量化 vs ensemble）
    quant_only_mean_return = Column(Float, nullable=True)
    alpha_from_llm_filter = Column(Float, nullable=True)  # ensemble_mean_return - quant_only

    # Benchmark 对照
    benchmark_ticker = Column(String(20), nullable=True)
    benchmark_return_pct = Column(Float, nullable=True)

    # 错误信息
    error_message = Column(Text, nullable=True)
