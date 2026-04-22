"""PickerRun 回测服务 — 计算 T+N 收益、更新 PickerRunBacktest"""
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import yfinance as yf

from server.database import SessionLocal
from server.models import PickerRun, PickerRunBacktest, PickerRunMetric, EnsembleDecisionLog

logger = logging.getLogger(__name__)

DEFAULT_BENCHMARK = "SPY"


class PickerBacktestService:
    """PickerRun 回测引擎"""

    def __init__(self):
        pass

    def evaluate_run(self, run_id: int, horizon_days: int = 5) -> None:
        """
        对指定的 PickerRun 执行回测评估。

        步骤：
        1. 读取 picks + entry_prices
        2. 读取 quant_candidates 计算纯量化基准（top-N by score）
        3. 拉取 T+horizon_days 的收盘价
        4. 计算 ensemble 收益（LLM 过滤后）vs 纯量化基准
        5. 更新 PickerRunBacktest + PickerRun 冗余字段
        """
        with SessionLocal() as session:
            run = session.query(PickerRun).filter(PickerRun.id == run_id).first()
            if not run:
                logger.warning(f"[Backtest] run {run_id} not found")
                return

            picks: List[dict] = json.loads(run.picks_json) if run.picks_json else []
            entry_prices: Dict[str, float] = (
                json.loads(run.entry_prices_json) if run.entry_prices_json else {}
            )

            if not picks:
                self._mark_failed(session, run_id, horizon_days, "no picks")
                return

            entry_date = run.created_at.date() if run.created_at else datetime.now().date()
            exit_date = entry_date + timedelta(days=horizon_days)

            # ── Ensemble 收益 ─────────────────────────────────
            ensemble_symbols = [p.get("symbol") or p.get("ticker") for p in picks]
            ensemble_prices = self._fetch_prices(ensemble_symbols, entry_date, exit_date)

            if not ensemble_prices:
                self._mark_failed(session, run_id, horizon_days, "price fetch failed")
                return

            ensemble_returns = self._compute_returns(picks, entry_prices, ensemble_prices)
            if not ensemble_returns:
                self._mark_failed(session, run_id, horizon_days, "no valid price data")
                return

            # ── 纯量化基准（Alpha 对照组）────────────────────
            quant_only_return = self._compute_quant_baseline(
                run.id, entry_date, exit_date, len(picks), session
            )

            # ── Benchmark ────────────────────────────────────
            benchmark_ticker = run.benchmark_ticker or DEFAULT_BENCHMARK
            benchmark_ret = self._fetch_benchmark_return(benchmark_ticker, entry_date, exit_date)

            # ── 汇总 ──────────────────────────────────────────
            returns = [s["return_pct"] for s in ensemble_returns]
            mean_ret = round(sum(returns) / len(returns), 4)
            wins = sum(1 for s in ensemble_returns if s["win"])
            win_rate = round(wins / len(ensemble_returns), 4)
            max_gain = round(max(returns), 2) if returns else 0.0
            max_loss = round(min(returns), 2) if returns else 0.0

            alpha = (
                round(mean_ret - quant_only_return, 4)
                if quant_only_return is not None
                else None
            )

            # ── 写入 PickerRunBacktest ──────────────────────
            now = datetime.now()
            backtest = (
                session.query(PickerRunBacktest)
                .filter(
                    PickerRunBacktest.picker_run_id == run_id,
                    PickerRunBacktest.eval_horizon_days == horizon_days,
                )
                .first()
            )

            backtest_data = dict(
                eval_status="completed",
                evaluated_at=now,
                symbol_returns_json=json.dumps(ensemble_returns, ensure_ascii=False),
                mean_return_pct=mean_ret,
                win_rate=win_rate,
                max_gain_pct=max_gain,
                max_loss_pct=max_loss,
                benchmark_ticker=benchmark_ticker,
                benchmark_return_pct=benchmark_ret,
                quant_only_mean_return=quant_only_return,
                alpha_from_llm_filter=alpha,
                error_message=None,
            )

            if backtest:
                for k, v in backtest_data.items():
                    setattr(backtest, k, v)
            else:
                backtest = PickerRunBacktest(
                    picker_run_id=run_id,
                    eval_horizon_days=horizon_days,
                    **backtest_data,
                )
                session.add(backtest)

            # ── 更新 PickerRun 冗余缓存 ─────────────────────
            run.backtest_status = "evaluated"
            run.backtest_horizon_days = horizon_days
            run.backtest_mean_return_pct = mean_ret
            run.backtest_win_rate = win_rate
            run.backtest_max_gain_pct = max_gain
            run.backtest_max_loss_pct = max_loss
            run.backtest_evaluated_at = now
            run.benchmark_ticker = benchmark_ticker
            run.benchmark_return_pct = benchmark_ret

            session.commit()
            logger.info(
                f"[Backtest] run {run_id}: mean={mean_ret}%, win={win_rate}, "
                f"alpha={alpha}%, quant_only={quant_only_return}%"
            )

    # ── 内部方法 ────────────────────────────────────────────────

    def _compute_returns(
        self,
        picks: List[dict],
        entry_prices: Dict[str, float],
        price_data: Dict[str, Dict[str, float]],
        horizon_days: int = 5,
    ) -> List[dict]:
        """计算每个标的的收益率"""
        results = []
        for pick in picks:
            symbol = pick.get("symbol") or pick.get("ticker")
            entry = entry_prices.get(symbol) or pick.get("price")
            exit_price = price_data.get(symbol, {}).get("exit")

            if not entry or not exit_price or entry == 0:
                continue

            ret_pct = round((exit_price - entry) / entry * 100, 2)
            results.append({
                "symbol": symbol,
                "entry_price": round(entry, 4),
                "exit_price": round(exit_price, 4),
                "return_pct": ret_pct,
                "holding_days": horizon_days,
                "win": ret_pct > 0,
            })
        return results

    def _compute_quant_baseline(
        self,
        run_id: int,
        entry_date,
        exit_date,
        top_n: int,
        session,
    ) -> Optional[float]:
        """
        计算纯量化基准收益。

        从 EnsembleDecisionLog 取出 quant_candidates，
        按 score 排序取 top-N，计算这些标的在 T+horizon_days 后的平均收益。
        如果没有 score 字段则返回 None（无法计算 alpha）。
        """
        ensemble = (
            session.query(EnsembleDecisionLog)
            .filter(EnsembleDecisionLog.picker_run_id == run_id)
            .first()
        )
        if not ensemble or not ensemble.quant_candidates_json:
            return None

        try:
            candidates = json.loads(ensemble.quant_candidates_json)
        except Exception:
            return None

        if not candidates:
            return None

        # 按 score 降序排列，取 top_n
        scored = [
            c for c in candidates
            if isinstance(c, dict) and c.get("score") is not None
        ]
        if not scored:
            return None

        scored.sort(key=lambda x: x["score"], reverse=True)
        top_candidates = scored[:top_n]

        symbols = [c["symbol"] for c in top_candidates]
        prices = self._fetch_prices(symbols, entry_date, exit_date)

        if not prices:
            return None

        # 取 entry price 从 price_data（已拉到的数据）
        entry_prices = {}
        for c in top_candidates:
            sym = c["symbol"]
            if sym in prices and prices[sym].get("entry"):
                entry_prices[sym] = prices[sym]["entry"]

        returns = []
        for c in top_candidates:
            sym = c["symbol"]
            entry = entry_prices.get(sym)
            exit_p = prices.get(sym, {}).get("exit")
            if entry and exit_p and entry != 0:
                returns.append((exit_p - entry) / entry * 100)

        if not returns:
            return None

        return round(sum(returns) / len(returns), 4)

    def _fetch_prices(
        self,
        symbols: List[str],
        entry_date,
        exit_date,
    ) -> Dict[str, Dict[str, float]]:
        """拉取多个标的历史价格"""
        result = {}
        for symbol in symbols:
            try:
                hist = yf.Ticker(symbol).history(
                    start=entry_date.isoformat(),
                    end=(exit_date + timedelta(days=1)).isoformat(),
                    auto_adjust=True,
                )
                if hist.empty:
                    continue
                prices = hist["Close"].tolist()
                result[symbol] = {"entry": prices[0], "exit": prices[-1]}
            except Exception as e:
                logger.warning(f"[Backtest] yfinance {symbol} failed: {e}")
        return result

    def _fetch_benchmark_return(
        self,
        ticker: str,
        entry_date,
        exit_date,
    ) -> Optional[float]:
        """计算 benchmark 在 entry→exit 区间的收益率"""
        try:
            hist = yf.Ticker(ticker).history(
                start=entry_date.isoformat(),
                end=(exit_date + timedelta(days=1)).isoformat(),
                auto_adjust=True,
            )
            if hist.empty or len(hist) < 2:
                return None
            prices = hist["Close"].tolist()
            entry = prices[0]
            exit_p = prices[-1]
            if entry == 0:
                return None
            return round((exit_p - entry) / entry * 100, 2)
        except Exception as e:
            logger.warning(f"[Backtest] benchmark {ticker} failed: {e}")
            return None

    def _mark_failed(
        self, session, run_id: int, horizon_days: int, reason: str
    ) -> None:
        backtest = (
            session.query(PickerRunBacktest)
            .filter(
                PickerRunBacktest.picker_run_id == run_id,
                PickerRunBacktest.eval_horizon_days == horizon_days,
            )
            .first()
        )
        if backtest:
            backtest.eval_status = "failed"
            backtest.error_message = reason
        run = session.query(PickerRun).filter(PickerRun.id == run_id).first()
        if run:
            run.backtest_status = "failed"
        session.commit()

    def evaluate_pending_runs(
        self, horizon_days: int = 5, limit: int = 50
    ) -> List[int]:
        """
        批量评估所有 pending 的 PickerRun（供定时任务调用）。
        Returns: 被评估的 run_id 列表
        """
        with SessionLocal() as session:
            pending = (
                session.query(PickerRun)
                .filter(PickerRun.backtest_status.in_(["pending", "failed"]))
                .order_by(PickerRun.created_at.desc())
                .limit(limit)
                .all()
            )
            ids = [r.id for r in pending]

        for run_id in ids:
            try:
                self.evaluate_run(run_id, horizon_days=horizon_days)
            except Exception as e:
                logger.error(f"[Backtest] evaluate_run {run_id} error: {e}")

        return ids
