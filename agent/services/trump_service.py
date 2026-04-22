"""Trump News Service - 特朗普 & 美国财长动态追踪

数据源: 金十数据 mp-api
- 特朗普24小时活动摘要 (tidy-news, category_id=50031)
- 特朗普最新讲话 (free-flash, people_org_id=83)
- 美国财长最新讲话 (free-flash, people_org_id=134)

需要环境变量: JIN10_TOKEN (登录后的 x-token)
缓存策略: 1 小时
"""
import os
import re
import time
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta

import requests

logger = logging.getLogger(__name__)

_BASE_URL = "https://mp-api.jin10.com"
_TRUMP_CATEGORY_ID = 50031   # 特朗普24小时
_TRUMP_PEOPLE_ID = 83        # 特朗普讲话
_TREASURY_PEOPLE_ID = 134    # 美国财长讲话

# 模块级缓存
_cache: Dict[str, Any] = {}
_CACHE_TTL = int(os.getenv("TRUMP_CACHE_TTL", "3600"))  # 默认 1h


class TrumpService:
    """特朗普动态追踪服务（金十 mp-api）"""

    def __init__(self):
        self.token = os.getenv("JIN10_TOKEN", "")
        self.timeout = int(os.getenv("AGENT_TIMEOUT", "30"))
        self.proxy = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy", "")
        self._headers = {
            "x-app-id": "fiXF2nOnDycGutVA",
            "x-version": "1.0",
            "Origin": "https://www.jin10.com",
            "Referer": "https://www.jin10.com/",
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        }
        if self.token:
            self._headers["x-token"] = self.token

    def get_trump_summary(self) -> Dict[str, Any]:
        """获取特朗普 + 美国财长综合摘要

        Returns:
            {
                "daily_summary": {...},
                "latest_speech": {...},
                "treasury_speech": {...},
                "signal": str,
            }
        """
        if not self.token:
            logger.warning("[TrumpService] JIN10_TOKEN not set, skipping")
            return {}

        cached = _from_cache("trump_summary")
        if cached:
            logger.info("[TrumpService] Using cached data")
            return cached

        result = {}

        # 1. 24小时摘要（今天或昨天）
        daily = self._fetch_daily_summary()
        if daily:
            result["daily_summary"] = daily

        # 2. 特朗普最新讲话
        speech = self._fetch_latest_speech()
        if speech:
            result["latest_speech"] = speech

        # 3. 美国财长最新讲话
        treasury = self._fetch_person_speech(_TREASURY_PEOPLE_ID, "美国财长")
        if treasury:
            result["treasury_speech"] = treasury

        # 4. 生成信号
        result["signal"] = self._generate_signal(result)

        if result.get("daily_summary") or result.get("latest_speech") or result.get("treasury_speech"):
            _to_cache("trump_summary", result)

        return result

    def _fetch_daily_summary(self) -> Optional[Dict[str, Any]]:
        """获取特朗普24小时活动摘要"""
        # 先试今天，没有就试昨天
        today = datetime.now().strftime("%Y-%m-%d")
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

        for date in (today, yesterday):
            try:
                resp = self._get(
                    "/api/tidy-news/details",
                    params={"category_id": _TRUMP_CATEGORY_ID, "date": date},
                )
                if not resp:
                    continue

                data = resp.get("data")
                if not data or not data.get("contents"):
                    continue

                items = []
                for item in data["contents"]:
                    title = item.get("title", "")
                    clean = re.sub(r"<[^>]+>", "", title).strip()
                    if clean:
                        items.append(clean)

                return {
                    "date": data.get("date", date),
                    "title": data.get("title", ""),
                    "items": items,
                }
            except Exception as e:
                logger.warning(f"[TrumpService] daily summary ({date}) failed: {e}")

        return None

    def _fetch_latest_speech(self) -> Optional[Dict[str, Any]]:
        """获取特朗普最新讲话"""
        return self._fetch_person_speech(_TRUMP_PEOPLE_ID, "特朗普")

    def _fetch_person_speech(self, people_id: int, label: str) -> Optional[Dict[str, Any]]:
        """获取指定人物最新讲话（通用方法）"""
        try:
            resp = self._get(
                "/api/free-flash/list",
                params={"people_org_id": people_id, "limit": 1, "page": 1},
            )
            if not resp:
                return None

            data = resp.get("data")
            if not data:
                return None

            items = data if isinstance(data, list) else data.get("items", [])
            if not items:
                return None

            item = items[0]
            summary = re.sub(r"<[^>]+>", "", item.get("summary", "")).strip()
            content = re.sub(r"<[^>]+>", "", item.get("content", "")).strip()

            return {
                "title": item.get("title", ""),
                "summary": summary,
                "content": content[:500],
                "publish_time": item.get("publish_time", ""),
            }
        except Exception as e:
            logger.warning(f"[TrumpService] {label} speech failed: {e}")
            return None

    def _get(self, path: str, params: dict = None) -> Optional[dict]:
        """发送 GET 请求"""
        proxies = {"https": self.proxy, "http": self.proxy} if self.proxy else None
        resp = requests.get(
            f"{_BASE_URL}{path}",
            params=params,
            headers=self._headers,
            timeout=self.timeout,
            proxies=proxies,
        )
        resp.raise_for_status()
        body = resp.json()

        if body.get("status") == 401:
            logger.error("[TrumpService] 401 - JIN10_TOKEN expired or invalid")
            return None

        if body.get("status") != 200:
            logger.warning(f"[TrumpService] API status={body.get('status')}: {body.get('message')}")
            return None

        return body

    @staticmethod
    def _generate_signal(data: Dict[str, Any]) -> str:
        """从特朗普动态中提取市场相关信号"""
        keywords_bearish = ["关税", "制裁", "加征", "贸易战", "禁令", "封锁"]
        keywords_bullish = ["协议", "谈判", "合作", "降息", "减税", "利好"]

        all_text = ""
        daily = data.get("daily_summary", {})
        if daily:
            all_text += " ".join(daily.get("items", []))
        speech = data.get("latest_speech", {})
        if speech:
            all_text += " " + speech.get("content", "")
        treasury = data.get("treasury_speech", {})
        if treasury:
            all_text += " " + treasury.get("content", "")

        if not all_text:
            return ""

        bearish_hits = [kw for kw in keywords_bearish if kw in all_text]
        bullish_hits = [kw for kw in keywords_bullish if kw in all_text]

        parts = []
        if bearish_hits:
            parts.append(f"特朗普提及{'、'.join(bearish_hits)}（偏空）")
        if bullish_hits:
            parts.append(f"特朗普提及{'、'.join(bullish_hits)}（偏多）")

        if not parts:
            return "特朗普动态无明显市场信号"

        return "；".join(parts)


# ─── 缓存工具 ────────────────────────────────────────────────

def _from_cache(key: str) -> Optional[Dict]:
    entry = _cache.get(key)
    if entry and time.time() - entry["ts"] < _CACHE_TTL:
        return entry["data"]
    return None


def _to_cache(key: str, data: Dict):
    _cache[key] = {"data": data, "ts": time.time()}
