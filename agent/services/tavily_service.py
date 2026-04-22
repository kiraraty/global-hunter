import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Callable, Dict, Iterable, Optional, Sequence

import requests


logger = logging.getLogger(__name__)

# 事实源优先：官方和一级媒体域名列表，用于 Tavily include_domains
_OFFICIAL_DOMAINS = [
    "reuters.com", "bloomberg.com", "ft.com", "wsj.com",
    "cnbc.com", "bbc.com",
    "federalreserve.gov", "bls.gov", "treasury.gov", "ecb.europa.eu",
    "gov.cn", "pbc.gov.cn", "stats.gov.cn", "mof.gov.cn",
    "cls.cn", "caixin.com", "yicai.com", "stcn.com",
    "hkex.com.hk", "sse.com.cn", "szse.cn",
]
# 搜索 query key 到优先域名的映射
_QUERY_DOMAIN_HINTS: dict[str, list[str]] = {
    "fed": ["federalreserve.gov", "reuters.com", "bloomberg.com", "wsj.com", "cnbc.com"],
    "macro": ["reuters.com", "bloomberg.com", "bls.gov", "ft.com", "cnbc.com"],
    "china": ["gov.cn", "pbc.gov.cn", "cls.cn", "caixin.com", "yicai.com", "reuters.com"],
    "china_policy": ["gov.cn", "pbc.gov.cn", "cls.cn", "caixin.com", "yicai.com"],
    "treasury": ["treasury.gov", "reuters.com", "bloomberg.com", "ft.com"],
    "geopolitical": ["reuters.com", "bbc.com", "ft.com", "bloomberg.com"],
}

# 公开仓默认不内置任何 Tavily key，只从环境变量或回调读取。
DEFAULT_TAVILY_API_KEYS: list[str] = []

_tavily_api_key_callback: Optional[Callable[[], object]] = None
_tavily_api_keys_callback: Optional[Callable[[], object]] = None


def _flatten_keys(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = value.replace("\n", ",").replace(";", ",").split(",")
        return [part.strip() for part in parts if part.strip()]
    if isinstance(value, (list, tuple, set)):
        flattened: list[str] = []
        for item in value:
            flattened.extend(_flatten_keys(item))
        return flattened
    text = str(value).strip()
    return [text] if text else []


def _dedupe_keys(keys: Iterable[str]) -> list[str]:
    seen = set()
    ordered: list[str] = []
    for key in keys:
        cleaned = (key or "").strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        ordered.append(cleaned)
    return ordered


def register_tavily_api_key_callback(callback: Optional[Callable[[], object]]) -> None:
    """注册单个 Tavily API Key 回调。

    兼容旧接口：回调可以返回字符串或字符串列表。
    """
    global _tavily_api_key_callback
    _tavily_api_key_callback = callback


def register_tavily_api_keys_callback(callback: Optional[Callable[[], object]]) -> None:
    """注册 Tavily API Key 池回调。"""
    global _tavily_api_keys_callback
    _tavily_api_keys_callback = callback


def set_tavily_api_key(api_key: str) -> None:
    """快速注册一个固定 key。"""
    cleaned = (api_key or "").strip()
    register_tavily_api_key_callback(lambda: cleaned)


def set_tavily_api_keys(api_keys: Sequence[str]) -> None:
    """快速注册一个固定 key 池。"""
    cleaned = [str(item).strip() for item in api_keys if str(item).strip()]
    register_tavily_api_keys_callback(lambda: cleaned)


def _build_key_candidates() -> list[str]:
    candidates: list[str] = []

    if _tavily_api_keys_callback is not None:
        try:
            candidates.extend(_flatten_keys(_tavily_api_keys_callback()))
        except Exception as exc:
            logger.warning("Tavily API keys callback failed: %s", exc)

    if _tavily_api_key_callback is not None:
        try:
            candidates.extend(_flatten_keys(_tavily_api_key_callback()))
        except Exception as exc:
            logger.warning("Tavily API key callback failed: %s", exc)

    candidates.extend(_flatten_keys(os.getenv("TAVILY_API_KEYS", "")))
    candidates.extend(_flatten_keys(os.getenv("TAVILY_API_KEY", "")))
    candidates.extend(DEFAULT_TAVILY_API_KEYS)
    return _dedupe_keys(candidates)


class TavilyService:
    """Tavily搜索 - 增强时间锚点版"""

    def __init__(
        self,
        api_key: str | None = None,
        api_key_callback: Optional[Callable[[], object]] = None,
        api_keys_callback: Optional[Callable[[], object]] = None,
    ):
        self.api_key = (api_key or "").strip()
        self.api_key_callback = api_key_callback
        self.api_keys_callback = api_keys_callback
        self.base_url = "https://api.tavily.com/search"
        # 记录真实世界的“今天”，用于校准搜索
        self.real_today = datetime.now().strftime("%Y-%m-%d")

    @staticmethod
    def _normalize_result_item(item: dict) -> dict:
        return {
            "title": str(item.get("title") or "").strip(),
            "url": str(item.get("url") or "").strip(),
            "content": str(item.get("content") or item.get("snippet") or "").strip(),
            "score": item.get("score"),
            "published_date": item.get("published_date") or item.get("publishedDate"),
        }

    def _resolve_api_keys(self) -> list[str]:
        candidates: list[str] = []
        if self.api_key:
            candidates.append(self.api_key)
        if self.api_keys_callback is not None:
            try:
                candidates.extend(_flatten_keys(self.api_keys_callback()))
            except Exception as exc:
                logger.warning("Tavily API keys callback failed: %s", exc)
        if self.api_key_callback is not None:
            try:
                candidates.extend(_flatten_keys(self.api_key_callback()))
            except Exception as exc:
                logger.warning("Tavily API key callback failed: %s", exc)
        candidates.extend(_build_key_candidates())
        return _dedupe_keys(candidates)

    def _search_once(
        self,
        query: str,
        api_key: str,
        freshness: str = "week",
        include_domains: list[str] | None = None,
    ) -> tuple[dict[str, object], int | None]:
        payload = {
            "api_key": api_key,
            "query": query,
            "search_depth": "advanced",
            "include_answer": True,
            "time_range": freshness,  # 动态控制时间范围 (day/week/month)
            "max_results": 5,
        }
        if include_domains:
            payload["include_domains"] = include_domains

        try:
            response = requests.post(self.base_url, json=payload, timeout=25)
            if response.status_code != 200:
                return {}, response.status_code

            result = response.json()
            answer = str(result.get("answer") or "").strip()
            # 如果没有直接答案，拼接结果摘要
            if not answer and result.get("results"):
                answer = "\n".join([str(r.get("content", "") or "")[:200] for r in result["results"][:3]])
            bundle = {
                "query": query,
                "freshness": freshness,
                "answer": answer,
                "results": [
                    self._normalize_result_item(item)
                    for item in result.get("results", [])
                    if isinstance(item, dict)
                ],
                "fetched_at": datetime.now().isoformat(),
            }
            return bundle, response.status_code
        except Exception as exc:
            logger.warning("Tavily request failed: %s", exc)
            return {}, None

    def _search_bundle(self, query: str, freshness: str = "week", include_domains: list[str] | None = None) -> dict[str, object]:
        """执行搜索并返回结构化结果。"""
        try:
            api_keys = self._resolve_api_keys()
            if not api_keys:
                logger.warning("Tavily API key is missing, skip query: %s", query)
                return {
                    "query": query,
                    "freshness": freshness,
                    "answer": "",
                    "results": [],
                    "fetched_at": datetime.now().isoformat(),
                }

            last_status = None
            for api_key in api_keys:
                bundle, status = self._search_once(query, api_key=api_key, freshness=freshness, include_domains=include_domains)
                last_status = status
                answer = str(bundle.get("answer") or "").strip()
                results = bundle.get("results") or []
                if answer or results:
                    return bundle
                if status in {401, 403, 429}:
                    logger.info("Tavily key fallback triggered: status=%s query=%s", status, query)
                    continue
                if status and status != 200:
                    logger.warning("Tavily search failed: status=%s query=%s", status, query)
                    continue

            if last_status:
                logger.warning("Tavily search exhausted keys: last_status=%s query=%s", last_status, query)
        except Exception as exc:
            logger.warning("Tavily search exception: %s", exc)

        return {
            "query": query,
            "freshness": freshness,
            "answer": "",
            "results": [],
            "fetched_at": datetime.now().isoformat(),
        }

    def _search(self, query: str, freshness: str = "week") -> str:
        """执行搜索，强制时间范围控制"""
        bundle = self._search_bundle(query, freshness=freshness)
        return str(bundle.get("answer") or "").strip()

    def get_macro_intelligence(self, custom_queries: Dict[str, str] = None) -> Dict[str, str]:
        """获取宏观情报 - 动态查询版"""
        bundle_map = self.get_macro_intelligence_bundle(custom_queries=custom_queries)
        return {key: str(bundle.get("answer") or "") for key, bundle in bundle_map.items()}

    def get_macro_intelligence_bundle(self, custom_queries: Dict[str, str] = None, *, source_priority: bool = True) -> Dict[str, dict]:
        """获取宏观情报的结构化检索结果。

        source_priority=True 时优先从官方和一级媒体域名搜索，
        如果结果为空则 fallback 到无域名限制的全网搜索。
        """

        # 如果没有传入自定义查询，使用默认的基础查询
        queries = custom_queries or {
            "fed": "Latest Fed policy signals and interest rate path",
            "macro": "US CPI and GDP latest economic data outlook",
            "china": "中国最新货币与财政政策 股市监管",
            "sentiment_noise": "A股 最新散户情绪与博主讨论热点"
        }

        def _fetch_one(key: str, query: str) -> tuple[str, dict]:
            freshness = "day" if key in ["sentiment_noise", "geopolitical"] else "week"
            domains = _QUERY_DOMAIN_HINTS.get(key) if source_priority else None
            tag = f"[事实源优先] {key}" if domains else f"[全网检索] {key}"
            print(f"  {tag}: {query}...")
            bundle = self._search_bundle(query, freshness=freshness, include_domains=domains)
            answer = str(bundle.get("answer") or "").strip()
            result_items = bundle.get("results") or []
            if domains and not answer and not result_items:
                logger.info("Source-priority search empty for %s, falling back to unrestricted", key)
                print(f"  [Fallback 全网] {key}: {query}...")
                bundle = self._search_bundle(query, freshness=freshness, include_domains=None)
                bundle["source_priority_fallback"] = True
            elif domains:
                bundle["source_priority_applied"] = True
            return key, bundle

        results = {}
        max_workers = min(len(queries), int(os.getenv("TAVILY_MAX_CONCURRENT", "4")))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(_fetch_one, k, q): k for k, q in queries.items()}
            for future in as_completed(futures):
                try:
                    key, bundle = future.result()
                    results[key] = bundle
                except Exception as exc:
                    key = futures[future]
                    logger.warning("Concurrent tavily search failed for %s: %s", key, exc)
                    results[key] = {
                        "query": queries.get(key, ""),
                        "answer": "",
                        "results": [],
                        "fetched_at": datetime.now().isoformat(),
                        "error": str(exc),
                    }

        return results

    def _merge_results(self, results: list) -> str:
        """合并多个搜索结果"""
        valid_results = [r for r in results if r and len(r) > 20]
        if not valid_results:
            return "无相关情报"
        return "\n".join(valid_results[:3])  # 取前3个结果

    def get_sector_news(self, sector: str, symbol: str) -> str:
        """获取板块新闻"""
        bundle = self.get_sector_news_bundle(sector, symbol)
        return str(bundle.get("answer") or "").strip()

    def get_sector_news_bundle(self, sector: str, symbol: str) -> dict[str, object]:
        """获取板块新闻的结构化检索结果。"""
        query = f"{sector} {symbol} sector performance outlook past week"
        bundle = self._search_bundle(query, freshness="week")
        bundle["sector"] = sector
        bundle["symbol"] = symbol
        return bundle
