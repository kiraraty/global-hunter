"""Fundamental Service - 基本面数据（yfinance + Finnhub）

数据源:
- yfinance ticker.info: PE/PB/PS/PEG/marketCap/EPS/margins
- Finnhub: analyst recommendations, price target, earnings calendar, insider transactions
"""
import os
import logging
import time
import random
import requests
from curl_cffi import requests as curl_requests
import yfinance as yf
from datetime import datetime, timedelta
from typing import Dict, Any, List

logger = logging.getLogger(__name__)

# --- 全局请求限流 ---
_last_request_time = 0
_MIN_REQUEST_INTERVAL = 1.2

# --- curl_cffi Session（impersonate chrome，防风控）---
_yf_session: curl_requests.Session | None = None


def _get_yf_session() -> curl_requests.Session:
    global _yf_session
    if _yf_session is None:
        _yf_session = curl_requests.Session(impersonate="chrome")
    return _yf_session


def _rate_limit():
    global _last_request_time
    now = time.time()
    elapsed = now - _last_request_time
    if elapsed < _MIN_REQUEST_INTERVAL:
        time.sleep(_MIN_REQUEST_INTERVAL - elapsed + random.uniform(0, 0.3))
    _last_request_time = time.time()


def _retry_with_backoff(func, *args, max_retries=3, **kwargs):
    for attempt in range(max_retries):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            if attempt == max_retries - 1:
                raise
            wait = (2 ** attempt) + random.uniform(0, 1)
            logger.warning(f"yfinance request failed (attempt {attempt+1}/{max_retries}), retrying in {wait:.1f}s: {e}")
            time.sleep(wait)


class FundamentalService:
    def __init__(self):
        self.finnhub_key = os.getenv("Finnhub_API_Key") or os.getenv("FINNHUB_API_KEY", "")
        self.timeout = int(os.getenv("AGENT_TIMEOUT", "15"))

    def get_fundamentals(self, symbol: str) -> Dict[str, Any]:
        valuation = self._get_valuation(symbol)
        earnings = self._get_earnings(symbol)
        analyst = self._get_analyst_ratings(symbol)
        earnings_calendar = self._get_earnings_calendar(symbol)
        insider = self._get_insider_trading(symbol)
        signal, summary = self._analyze_fundamentals(valuation, earnings, analyst, insider)
        return {
            "valuation": valuation,
            "earnings": earnings,
            "analyst": analyst,
            "earnings_calendar": earnings_calendar,
            "insider_trading": insider,
            "fundamental_signal": signal,
            "fundamental_summary": summary,
        }

    def _get_valuation(self, symbol: str) -> Dict[str, Any]:
        try:
            _rate_limit()
            session = _get_yf_session()
            info = _retry_with_backoff(lambda: yf.Ticker(symbol, session=session).info)
            market_cap = info.get("marketCap")
            ev = info.get("enterpriseValue")
            ebitda = info.get("ebitda")
            total_revenue = info.get("totalRevenue")
            result = {
                "pe_ratio": info.get("trailingPE"),
                "forward_pe": info.get("forwardPE"),
                "pb_ratio": info.get("priceToBook"),
                "ps_ratio": info.get("priceToSalesTrailing12Months"),
                "peg_ratio": info.get("pegRatio"),
                "market_cap": market_cap,
                "enterprise_value": ev,
                "dividend_yield": info.get("dividendYield"),
                "ev_to_ebitda": round(ev / ebitda, 2) if ev and ebitda and ebitda > 0 else None,
                "ev_to_revenue": round(ev / total_revenue, 2) if ev and total_revenue and total_revenue > 0 else None,
                "free_cash_flow": info.get("freeCashflow"),
                "total_debt": info.get("totalDebt"),
                "total_cash": info.get("totalCash"),
                "debt_to_equity": info.get("debtToEquity"),
                "current_ratio": info.get("currentRatio"),
                "quick_ratio": info.get("quickRatio"),
            }
            # FCF yield
            fcf = result["free_cash_flow"]
            if fcf and market_cap and market_cap > 0:
                result["fcf_yield"] = round(fcf / market_cap * 100, 2)
            else:
                result["fcf_yield"] = None
            # Net debt
            debt = result["total_debt"]
            cash = result["total_cash"]
            if debt is not None and cash is not None:
                result["net_debt"] = debt - cash
            else:
                result["net_debt"] = None
            return result
        except Exception as e:
            logger.error(f"Valuation fetch failed for {symbol}: {e}")
            return {}

    def _get_earnings(self, symbol: str) -> Dict[str, Any]:
        try:
            _rate_limit()
            session = _get_yf_session()
            ticker = yf.Ticker(symbol, session=session)
            info = ticker.info
            result = {
                "eps_ttm": info.get("trailingEps"),
                "eps_forward": info.get("forwardEps"),
                "revenue": info.get("totalRevenue"),
                "revenue_growth": info.get("revenueGrowth"),
                "earnings_growth": info.get("earningsGrowth"),
                "gross_margin": info.get("grossMargins"),
                "operating_margin": info.get("operatingMargins"),
                "net_margin": info.get("profitMargins"),
                "roe": info.get("returnOnEquity"),
                "roa": info.get("returnOnAssets"),
            }
            # 季度 EPS 趋势
            try:
                quarterly = ticker.quarterly_earnings
                if quarterly is not None and not quarterly.empty:
                    recent_q = quarterly.head(4)
                    q_data = []
                    for idx, row in recent_q.iterrows():
                        q_data.append({
                            "quarter": str(idx),
                            "actual_eps": row.get("Reported EPS") if "Reported EPS" in row else row.get("Earnings", None),
                            "estimated_eps": row.get("Surprise(%)") if "Surprise(%)" in row else None,
                        })
                    result["quarterly_eps"] = q_data
                    # EPS 趋势: 连续增长/下降
                    eps_vals = [q.get("actual_eps") for q in q_data if q.get("actual_eps") is not None]
                    if len(eps_vals) >= 3:
                        if all(eps_vals[i] >= eps_vals[i+1] for i in range(len(eps_vals)-1)):
                            result["eps_trend"] = "declining"
                        elif all(eps_vals[i] <= eps_vals[i+1] for i in range(len(eps_vals)-1)):
                            result["eps_trend"] = "improving"
                        else:
                            result["eps_trend"] = "mixed"
            except Exception:
                pass
            return result
        except Exception as e:
            logger.error(f"Earnings fetch failed for {symbol}: {e}")
            return {}

    def _get_analyst_ratings(self, symbol: str) -> Dict[str, Any]:
        if not self.finnhub_key:
            return {}
        result = {}
        try:
            resp = requests.get(
                "https://finnhub.io/api/v1/stock/recommendation",
                params={"symbol": symbol},
                headers={"X-Finnhub-Token": self.finnhub_key},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            if data:
                latest = data[0]
                total = (latest.get("strongBuy", 0) + latest.get("buy", 0) +
                         latest.get("hold", 0) + latest.get("sell", 0) +
                         latest.get("strongSell", 0))
                buy_count = latest.get("strongBuy", 0) + latest.get("buy", 0)
                sell_count = latest.get("sell", 0) + latest.get("strongSell", 0)
                if buy_count > sell_count * 2:
                    consensus = "buy"
                elif sell_count > buy_count:
                    consensus = "sell"
                else:
                    consensus = "hold"
                result.update({
                    "strong_buy": latest.get("strongBuy", 0),
                    "buy": latest.get("buy", 0),
                    "hold": latest.get("hold", 0),
                    "sell": latest.get("sell", 0),
                    "strong_sell": latest.get("strongSell", 0),
                    "total_analysts": total,
                    "consensus": consensus,
                })
        except Exception as e:
            logger.warning(f"Finnhub recommendation failed for {symbol}: {e}")
        try:
            resp = requests.get(
                "https://finnhub.io/api/v1/stock/price-target",
                params={"symbol": symbol},
                headers={"X-Finnhub-Token": self.finnhub_key},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            if data:
                result.update({
                    "target_high": data.get("targetHigh"),
                    "target_low": data.get("targetLow"),
                    "target_mean": data.get("targetMean"),
                    "target_median": data.get("targetMedian"),
                })
        except Exception as e:
            logger.warning(f"Finnhub price target failed for {symbol}: {e}")
        return result

    def _get_earnings_calendar(self, symbol: str) -> Dict[str, Any]:
        """获取下次财报日期"""
        if not self.finnhub_key:
            return {}
        try:
            today = datetime.now().strftime("%Y-%m-%d")
            end = (datetime.now() + timedelta(days=90)).strftime("%Y-%m-%d")
            resp = requests.get(
                "https://finnhub.io/api/v1/calendar/earnings",
                params={"symbol": symbol, "from": today, "to": end},
                headers={"X-Finnhub-Token": self.finnhub_key},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            items = data.get("earningsCalendar", [])
            if not items:
                return {}
            # 取最近的一条
            item = items[0]
            next_date = item.get("date", "")
            days_away = None
            if next_date:
                try:
                    dt = datetime.strptime(next_date, "%Y-%m-%d")
                    days_away = (dt - datetime.now()).days
                except ValueError:
                    pass
            hour_map = {"bmo": "盘前", "amc": "盘后", "dmh": "盘中"}
            rev_est = item.get("revenueEstimate")
            return {
                "next_date": next_date,
                "days_away": days_away,
                "eps_estimate": item.get("epsEstimate"),
                "revenue_estimate": rev_est,
                "hour": hour_map.get(item.get("hour", ""), item.get("hour", "")),
                "quarter": f"Q{item.get('quarter', '?')} {item.get('year', '')}",
            }
        except Exception as e:
            logger.warning(f"Finnhub earnings calendar failed for {symbol}: {e}")
            return {}

    def _get_insider_trading(self, symbol: str) -> Dict[str, Any]:
        """获取近 3 个月内部人交易"""
        if not self.finnhub_key:
            return {}
        try:
            resp = requests.get(
                "https://finnhub.io/api/v1/stock/insider-transactions",
                params={"symbol": symbol},
                headers={"X-Finnhub-Token": self.finnhub_key},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json().get("data", [])
            if not data:
                return {}
            cutoff = (datetime.now() - timedelta(days=90)).strftime("%Y-%m-%d")
            recent = [t for t in data if (t.get("transactionDate") or "") >= cutoff and not t.get("isDerivative")]
            buys = [t for t in recent if t.get("transactionCode") == "P"]
            sells = [t for t in recent if t.get("transactionCode") == "S"]
            buy_shares = sum(abs(t.get("change", 0)) for t in buys)
            sell_shares = sum(abs(t.get("change", 0)) for t in sells)
            net = buy_shares - sell_shares
            if len(buys) > len(sells) * 2:
                sentiment = "bullish"
            elif len(sells) > len(buys) * 3:
                sentiment = "bearish"
            else:
                sentiment = "neutral"
            # 取最显著的交易
            notable = []
            for t in sorted(recent, key=lambda x: abs(x.get("change", 0)), reverse=True)[:3]:
                code = t.get("transactionCode", "?")
                action = "买入" if code == "P" else "卖出" if code == "S" else code
                notable.append({
                    "name": t.get("name", "?"),
                    "action": action,
                    "shares": abs(t.get("change", 0)),
                    "date": t.get("transactionDate", ""),
                })
            return {
                "recent_buys": len(buys),
                "recent_sells": len(sells),
                "buy_shares": buy_shares,
                "sell_shares": sell_shares,
                "net_shares": net,
                "net_sentiment": sentiment,
                "notable": notable,
            }
        except Exception as e:
            logger.warning(f"Finnhub insider trading failed for {symbol}: {e}")
            return {}

    def _analyze_fundamentals(self, valuation: dict, earnings: dict, analyst: dict, insider: dict = None) -> tuple:
        bullish = 0
        bearish = 0
        points = []

        pe = valuation.get("pe_ratio")
        peg = valuation.get("peg_ratio")
        if pe is not None:
            if pe < 15:
                bullish += 1
                points.append(f"PE={pe:.1f}(低估)")
            elif pe > 30:
                bearish += 1
                points.append(f"PE={pe:.1f}(偏高)")
        if peg is not None:
            if peg < 1.0:
                bullish += 1
                points.append(f"PEG={peg:.1f}(低估)")
            elif peg > 2.0:
                bearish += 1

        # FCF yield
        fcf_yield = valuation.get("fcf_yield")
        if fcf_yield is not None:
            if fcf_yield > 5:
                bullish += 1
                points.append(f"FCF收益率{fcf_yield:.1f}%(优秀)")
            elif fcf_yield < 0:
                bearish += 1
                points.append(f"FCF为负(烧钱)")

        # 负债水平
        dte = valuation.get("debt_to_equity")
        if dte is not None:
            if dte > 200:
                bearish += 1
                points.append(f"负债率偏高(D/E={dte:.0f}%)")
            elif dte < 30:
                bullish += 1

        eg = earnings.get("earnings_growth")
        rg = earnings.get("revenue_growth")
        if eg is not None:
            if eg > 0.15:
                bullish += 1
                points.append(f"盈利增长{eg*100:.0f}%")
            elif eg < 0:
                bearish += 1
                points.append(f"盈利下滑{eg*100:.0f}%")
        if rg is not None:
            if rg > 0.10:
                bullish += 1
            elif rg < 0:
                bearish += 1

        nm = earnings.get("net_margin")
        if nm is not None:
            if nm > 0.20:
                bullish += 1
            elif nm < 0.05:
                bearish += 1

        # EPS 趋势
        eps_trend = earnings.get("eps_trend")
        if eps_trend == "improving":
            bullish += 1
            points.append("季度EPS连续改善")
        elif eps_trend == "declining":
            bearish += 1
            points.append("季度EPS连续下滑")

        consensus = analyst.get("consensus")
        if consensus == "buy":
            bullish += 1
            points.append("分析师共识: 买入")
        elif consensus == "sell":
            bearish += 1
            points.append("分析师共识: 卖出")

        # 目标价上行空间
        target_median = analyst.get("target_median")
        if target_median and valuation.get("market_cap"):
            # 需要当前价格来算 upside，这里用 forward_pe 间接判断
            pass  # upside 在 decision_agent 的 prompt 里已有展示

        if insider:
            sentiment = insider.get("net_sentiment")
            if sentiment == "bullish":
                bullish += 1
                points.append(f"内部人净买入{insider.get('net_shares', 0)}股")
            elif sentiment == "bearish":
                bearish += 1
                points.append(f"内部人净卖出{abs(insider.get('net_shares', 0))}股")

        if bullish > bearish + 1:
            signal = "bullish"
        elif bearish > bullish + 1:
            signal = "bearish"
        else:
            signal = "neutral"

        summary = "，".join(points) if points else "基本面数据不足"
        return signal, summary
