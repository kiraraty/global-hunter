"""汇通财经推荐要闻爬取服务"""
import os
import time
import logging
from typing import List, Dict, Optional

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

_URL = "https://news.fx678.com/column/commend"
_cache: Optional[Dict] = None
_cache_ts: float = 0
_CACHE_TTL = 1800  # 30 min


def fetch_fx678_news(limit: int = 15) -> List[Dict[str, str]]:
    """爬取汇通财经推荐要闻，返回 [{title, summary}]"""
    global _cache, _cache_ts
    if _cache and time.time() - _cache_ts < _CACHE_TTL:
        return _cache[:limit]

    proxy = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy", "")
    proxies = {"https": proxy, "http": proxy} if proxy else None

    try:
        resp = requests.get(_URL, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
        }, proxies=proxies, timeout=15)
        resp.raise_for_status()
    except Exception as e:
        logger.warning(f"[FX678] fetch failed: {e}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    items = soup.select("li.item")
    results = []
    for item in items:
        h3 = item.select_one("h3")
        p = item.select_one("p")
        if not h3:
            continue
        results.append({
            "title": h3.text.strip(),
            "summary": p.text.strip()[:200] if p else "",
        })

    _cache = results
    _cache_ts = time.time()
    logger.info(f"[FX678] fetched {len(results)} articles")
    return results[:limit]
