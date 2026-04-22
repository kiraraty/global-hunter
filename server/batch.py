"""Batch Analysis — 后台批量分析管理

内存级 job 状态管理 + daemon thread worker。
服务器重启后 job 丢失，可接受。
"""
import threading
import time
import uuid
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


class StockStatus:
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


@dataclass
class StockJob:
    symbol: str
    status: str = StockStatus.PENDING
    analysis_id: Optional[int] = None
    error: Optional[str] = None
    # 分析摘要，完成后回填，poll 接口直接从内存返回
    llm_action: Optional[str] = None
    llm_confidence: Optional[float] = None
    llm_risk_level: Optional[str] = None
    llm_sentiment: Optional[str] = None


@dataclass
class BatchJob:
    job_id: str
    screener_run_id: int
    symbols: List[str]
    timeframe: str = "1d"
    status: str = "running"  # running | completed | failed
    stocks: Dict[str, StockJob] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    @property
    def current_symbol(self) -> Optional[str]:
        for s in self.symbols:
            if self.stocks[s].status == StockStatus.RUNNING:
                return s
        return None

    @property
    def completed_count(self) -> int:
        return sum(1 for s in self.stocks.values() if s.status == StockStatus.DONE)

    @property
    def failed_count(self) -> int:
        return sum(1 for s in self.stocks.values() if s.status == StockStatus.FAILED)


# ── 模块级内存存储 ──────────────────────────────────────────
_jobs: Dict[str, BatchJob] = {}
_lock = threading.Lock()


def create_batch_job(screener_run_id: int, symbols: List[str], timeframe: str = "1d") -> BatchJob:
    job_id = uuid.uuid4().hex[:12]
    job = BatchJob(
        job_id=job_id,
        screener_run_id=screener_run_id,
        symbols=symbols,
        timeframe=timeframe,
        stocks={s: StockJob(symbol=s) for s in symbols},
    )
    with _lock:
        _jobs[job_id] = job
    return job


def get_batch_job(job_id: str) -> Optional[BatchJob]:
    return _jobs.get(job_id)


# ── 后台 Worker ─────────────────────────────────────────────

def _run_batch_worker(job: BatchJob):
    """逐个串行分析，daemon thread 中运行"""
    from agent.services.stock_data import run_stock_analysis
    from main import run_agent
    from server.routers.analysis import build_analysis_record
    from server.database import SessionLocal

    for symbol in job.symbols:
        stock = job.stocks[symbol]
        stock.status = StockStatus.RUNNING
        logger.info(f"[Batch {job.job_id}] Analyzing {symbol}...")

        db = SessionLocal()
        try:
            # 1. 技术分析
            analysis = run_stock_analysis(symbol, job.timeframe)
            if "error" in analysis:
                stock.status = StockStatus.FAILED
                stock.error = analysis["error"]
                logger.warning(f"[Batch {job.job_id}] {symbol} tech failed: {analysis['error']}")
                continue

            tech = analysis["tech_summary"]
            market = analysis["market_summary"]

            # 2. Agent 辩论
            agent_result = run_agent(symbol, tech, market)

            # 3. 存库（复用 build_analysis_record）
            record = build_analysis_record(symbol, job.timeframe, tech, market, agent_result)
            db.add(record)
            db.commit()
            db.refresh(record)

            # 4. 回填摘要到内存
            stock.status = StockStatus.DONE
            stock.analysis_id = record.id
            stock.llm_action = record.llm_action
            stock.llm_confidence = record.llm_confidence
            stock.llm_risk_level = record.llm_risk_level
            stock.llm_sentiment = record.llm_sentiment

            logger.info(
                f"[Batch {job.job_id}] {symbol} done -> "
                f"id={record.id} action={record.llm_action} conf={record.llm_confidence}"
            )

        except Exception as e:
            logger.error(f"[Batch {job.job_id}] {symbol} failed: {e}", exc_info=True)
            stock.status = StockStatus.FAILED
            stock.error = str(e)
            db.rollback()
        finally:
            db.close()

    job.status = "completed" if job.completed_count > 0 else "failed"
    logger.info(
        f"[Batch {job.job_id}] Finished: "
        f"{job.completed_count}/{len(job.symbols)} succeeded, "
        f"{job.failed_count} failed"
    )


def start_batch_job(job: BatchJob):
    t = threading.Thread(target=_run_batch_worker, args=(job,), daemon=True)
    t.start()
