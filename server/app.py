"""FastAPI application for stock analysis"""
import os
import logging
from sqlalchemy import inspect, text
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from server.database import engine, Base
from server.intelligence_collector import IntelligenceCollectorService
from server.global_hunter_review_service import GlobalHunterReviewService
from server.services.picker_backtest_scheduler import PickerBacktestScheduler
from server.routers import analysis, screener, batch, picker, sectors, global_hunter, evaluation
from agent.services.tavily_service import register_tavily_api_keys_callback

logger = logging.getLogger(__name__)

register_tavily_api_keys_callback(
    lambda: [
        os.getenv("TAVILY_API_KEYS", ""),
        os.getenv("TAVILY_API_KEY", ""),
    ]
)

Base.metadata.create_all(bind=engine)

# 轻量级迁移：为已有表补充新增列
def _migrate_db():
    inspector = inspect(engine)
    if "stock_analysis" in inspector.get_table_names():
        existing = {c["name"] for c in inspector.get_columns("stock_analysis")}
        if "sector_json" not in existing:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE stock_analysis ADD COLUMN sector_json TEXT"))
            logger.info("[Migration] Added sector_json column")
    if "global_hunter_run" in inspector.get_table_names():
        existing = {c["name"] for c in inspector.get_columns("global_hunter_run")}
        columns = {
            "user_objective": "TEXT",
            "planner_json": "TEXT",
            "steps_json": "TEXT",
            "flow_meta_json": "TEXT",
            "drivers_json": "TEXT",
            "macro_json": "TEXT",
            "telegraphs_json": "TEXT",
            "alert_chains_json": "TEXT",
            "llm_regime": "TEXT",
            "watch_items_json": "TEXT",
            "risk_triggers_json": "TEXT",
            "thesis_spec_json": "TEXT",
            "error_message": "TEXT",
        }
        for name, ddl in columns.items():
            if name not in existing:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE global_hunter_run ADD COLUMN {name} {ddl}"))
                logger.info("[Migration] Added global_hunter_run.%s column", name)

    # 迁移 picker_run 新增字段
    if "picker_run" in inspector.get_table_names():
        existing = {c["name"] for c in inspector.get_columns("picker_run")}
        picker_cols = {
            "entry_prices_json": "TEXT",
            "backtest_status": "TEXT DEFAULT 'pending'",
            "backtest_horizon_days": "INTEGER",
            "backtest_mean_return_pct": "FLOAT",
            "backtest_win_rate": "FLOAT",
            "backtest_max_gain_pct": "FLOAT",
            "backtest_max_loss_pct": "FLOAT",
            "backtest_evaluated_at": "TIMESTAMP",
            "benchmark_ticker": "TEXT",
            "benchmark_return_pct": "FLOAT",
        }
        for name, ddl in picker_cols.items():
            if name not in existing:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE picker_run ADD COLUMN {name} {ddl}"))
                logger.info("[Migration] Added picker_run.%s column", name)

_migrate_db()

app = FastAPI(title="Stock Analysis Agent API")
collector_service = IntelligenceCollectorService()
review_service = GlobalHunterReviewService()
backtest_scheduler = PickerBacktestScheduler()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(analysis.router)
app.include_router(screener.router)
app.include_router(batch.router)
app.include_router(picker.router)
app.include_router(sectors.router)
app.include_router(global_hunter.router)
app.include_router(evaluation.router)


@app.on_event("startup")
def _startup_archive_collector():
    collector_service.start()
    review_service.start()
    backtest_scheduler.start()


@app.on_event("shutdown")
def _shutdown_archive_collector():
    collector_service.stop()
    review_service.stop()
    backtest_scheduler.stop()
