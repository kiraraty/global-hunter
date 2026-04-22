"""News Agent - 股票新闻采集 Agent

整合 StockNewsService + TrumpService，输出结构化 news_view。
"""
import logging
from typing import Dict, Any
from agent.services.news_service import StockNewsService
from agent.services.trump_service import TrumpService
from agent.services.fx678_service import fetch_fx678_news

logger = logging.getLogger(__name__)


def news_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """
    News Agent: 采集股票新闻 + 政治动态，输出 news_view

    数据源:
    - Finnhub company news（按 symbol）
    - Finnhub market news（综合市场新闻）
    - 金十数据 特朗普/美国财长动态
    """
    sources: Dict[str, str] = {}

    try:
        symbol = state.get("symbol", "AAPL")

        # 1. 获取公司新闻
        company_news = []
        try:
            news_service = StockNewsService()
            company_news = news_service.fetch_company_news(symbol, days=7)
            sources["finnhub_company"] = "ok"
        except Exception as e:
            logger.error(f"[NewsAgent] company news failed: {e}")
            sources["finnhub_company"] = f"error: {e}"

        # 2. 获取市场新闻（汇通财经）
        market_news = []
        try:
            fx_articles = fetch_fx678_news(limit=15)
            market_news = [{"title": a["title"], "description": a["summary"],
                            "importance": 3, "source": "fx678"} for a in fx_articles]
            sources["fx678_market"] = "ok"
        except Exception as e:
            logger.error(f"[NewsAgent] fx678 market news failed: {e}")
            sources["fx678_market"] = f"error: {e}"

        # 3. 获取特朗普动态
        trump_data = {}
        try:
            trump_service = TrumpService()
            trump_data = trump_service.get_trump_summary()
            sources["trump"] = "ok" if trump_data else "empty"
        except Exception as e:
            logger.warning(f"[NewsAgent] TrumpService failed: {e}")
            sources["trump"] = f"error: {e}"

        # 4. 合并新闻（公司新闻优先）
        all_news = list(company_news)
        seen = {n["title"].lower() for n in all_news}
        for n in market_news:
            if n["title"].lower() not in seen:
                all_news.append(n)
                seen.add(n["title"].lower())

        all_news.sort(key=lambda x: x.get("importance", 0), reverse=True)
        top_news = all_news[:15]

        # 5. 简单情绪评估（基于新闻数量和关键词）
        sentiment = _estimate_sentiment(top_news)

        # 6. 生成摘要
        news_summary = _build_news_summary(top_news, sentiment)

        news_view = {
            "top_news": top_news,
            "market_news": market_news,
            "sentiment": sentiment,
            "news_summary": news_summary,
            "trump": trump_data,
        }

        trump_signal = trump_data.get("signal", "")
        logger.info(
            f"[NewsAgent] {len(company_news)} company + {len(market_news)} market news, "
            f"sentiment={sentiment:.2f}, "
            f"trump={'有数据' if trump_data else '无'}"
            f"{' (' + trump_signal + ')' if trump_signal else ''}"
        )

        return {
            "news_view": news_view,
            "data_sources": {"news": sources},
        }

    except Exception as e:
        logger.error(f"[NewsAgent] unexpected failure: {e}", exc_info=True)
        sources["_fatal"] = f"error: {e}"
        return {
            "news_view": {},
            "data_sources": {"news": sources},
        }


def _estimate_sentiment(news: list) -> float:
    """基于关键词的加权情绪评估，返回 0-1（0.5=中性）"""
    if not news:
        return 0.5

    bullish_kw = ["surge", "rally", "beat", "upgrade", "record", "growth",
                  "breakout", "outperform", "bullish", "strong", "soar",
                  "上涨", "利好", "突破", "新高", "增长", "超预期"]
    bearish_kw = ["crash", "drop", "miss", "downgrade", "warning", "decline",
                  "plunge", "underperform", "bearish", "weak", "slump",
                  "下跌", "利空", "暴跌", "下滑", "衰退", "不及预期"]

    weighted_score = 0.0
    total_weight = 0.0
    for n in news:
        text = (n.get("title", "") + " " + n.get("description", "")).lower()
        weight = n.get("weighted_importance", n.get("importance", 2))
        item_score = 0
        for kw in bullish_kw:
            if kw in text:
                item_score += 1
        for kw in bearish_kw:
            if kw in text:
                item_score -= 1
        weighted_score += item_score * weight
        total_weight += weight

    if total_weight == 0:
        return 0.5
    normalized = max(-1, min(1, weighted_score / total_weight))
    return round(0.5 + normalized * 0.3, 3)


def _build_news_summary(news: list, sentiment: float) -> str:
    """生成一句话新闻摘要"""
    parts = []

    if sentiment > 0.6:
        parts.append("新闻情绪偏多")
    elif sentiment < 0.4:
        parts.append("新闻情绪偏空")
    else:
        parts.append("新闻情绪中性")

    if news:
        titles = " ".join(n.get("title", "") for n in news[:5])
        if any(kw in titles for kw in ("earnings", "财报", "业绩")):
            parts.append("财报相关动态")
        if any(kw in titles for kw in ("Fed", "利率", "降息", "加息")):
            parts.append("美联储政策相关")
        if any(kw in titles for kw in ("tariff", "关税", "贸易")):
            parts.append("贸易政策相关")

    parts.append(f"共{len(news)}条新闻")
    return "，".join(parts)
