"""Stock News Service - Finnhub 股票新闻

替代 code-m 的加密新闻源（金色财经/FreeCryptoNews）
"""
import os
import logging
import requests
from datetime import datetime, timedelta
from typing import Dict, Any, List

logger = logging.getLogger(__name__)


class StockNewsService:
    def __init__(self):
        self.finnhub_key = os.getenv("Finnhub_API_Key") or os.getenv("FINNHUB_API_KEY", "")
        self.timeout = int(os.getenv("AGENT_TIMEOUT", "15"))

    def fetch_company_news(self, symbol: str, days: int = 7) -> List[Dict[str, Any]]:
        if not self.finnhub_key:
            logger.warning("Finnhub API key not set, skipping company news")
            return []
        try:
            end = datetime.now()
            start = end - timedelta(days=days)
            resp = requests.get(
                "https://finnhub.io/api/v1/company-news",
                params={
                    "symbol": symbol,
                    "from": start.strftime("%Y-%m-%d"),
                    "to": end.strftime("%Y-%m-%d"),
                },
                headers={"X-Finnhub-Token": self.finnhub_key},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            now_ts = datetime.now().timestamp()
            news = []
            for item in data[:20]:
                ts = item.get("datetime", 0)
                title = item.get("headline", "")
                importance = self._classify_importance(title, item.get("summary", ""))
                # 时间衰减: 越新权重越高
                age_hours = max(0, (now_ts - ts) / 3600) if ts else 168
                time_weight = max(0.3, 1.0 - age_hours / 168)  # 7天衰减到0.3
                news.append({
                    "source": item.get("source", ""),
                    "title": title,
                    "description": item.get("summary", "")[:200],
                    "url": item.get("url", ""),
                    "datetime": ts,
                    "importance": importance,
                    "time_weight": round(time_weight, 2),
                    "weighted_importance": round(importance * time_weight, 2),
                })
            news.sort(key=lambda x: x.get("weighted_importance", 0), reverse=True)
            return news[:15]
        except Exception as e:
            logger.error(f"Finnhub company news failed for {symbol}: {e}")
            return []

    def fetch_market_news(self, category: str = "general") -> List[Dict[str, Any]]:
        if not self.finnhub_key:
            return []
        try:
            resp = requests.get(
                "https://finnhub.io/api/v1/news",
                params={"category": category},
                headers={"X-Finnhub-Token": self.finnhub_key},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            news = []
            for item in data[:10]:
                title = item.get("headline", "")
                importance = self._classify_importance(title, item.get("summary", ""))
                news.append({
                    "source": item.get("source", ""),
                    "title": title,
                    "description": item.get("summary", "")[:200],
                    "importance": max(1, importance - 1),  # 市场新闻比公司新闻降一级
                })
            return news
        except Exception as e:
            logger.error(f"Finnhub market news failed: {e}")
            return []

    @staticmethod
    def _classify_importance(title: str, summary: str = "") -> int:
        """根据关键词分类新闻重要性 1-5"""
        text = (title + " " + summary).lower()

        # 5 = 重大事件
        critical_kw = [
            "earnings", "revenue", "profit", "guidance", "forecast",
            "acquisition", "merger", "buyout", "ipo", "bankruptcy",
            "fda approval", "fda reject", "sec investigation",
            "tariff", "sanction", "ban", "antitrust",
            "财报", "收购", "合并", "破产", "制裁", "关税",
        ]
        if any(kw in text for kw in critical_kw):
            return 5

        # 4 = 重要
        high_kw = [
            "upgrade", "downgrade", "price target", "analyst",
            "beat", "miss", "surprise", "record",
            "layoff", "restructur", "dividend", "buyback", "split",
            "fed", "interest rate", "inflation", "cpi",
            "利率", "降息", "加息", "通胀", "裁员",
        ]
        if any(kw in text for kw in high_kw):
            return 4

        # 3 = 关注
        medium_kw = [
            "launch", "partner", "contract", "deal", "expand",
            "growth", "decline", "surge", "plunge", "rally", "crash",
            "上涨", "下跌", "暴涨", "暴跌", "利好", "利空",
        ]
        if any(kw in text for kw in medium_kw):
            return 3

        # 2 = 一般
        return 2
