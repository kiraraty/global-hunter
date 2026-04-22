"""Stock Universe Service — Finnhub symbol list + profile2 sector classification

Finnhub 免费版 /v1/stock/symbol 不返回 gsector 字段，
改用 /v1/stock/profile2 按需获取 finnhubIndustry 做板块分类。

策略:
1. 从 Finnhub 拉全量 US Common Stock symbol 列表（~18000 只）
2. 对主要交易所（XNYS/XNAS）的股票，批量用 profile2 获取 sector
3. 结果缓存到本地 JSON 文件，避免重复请求（60 calls/min 限制）
4. 首次加载较慢，后续从缓存读取
"""
import os
import json
import time
import logging
import requests
from pathlib import Path
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)

# 内存缓存
_cache: Dict[str, Any] = {}
_CACHE_TTL = int(os.getenv("UNIVERSE_CACHE_TTL", "14400"))  # 4h

# Finnhub industry → 标准化 sector 名称
_INDUSTRY_TO_SECTOR = {
    "Technology": "Technology",
    "Financial Services": "Financial Services",
    "Healthcare": "Healthcare",
    "Energy": "Energy",
    "Industrials": "Industrials",
    "Consumer Cyclical": "Consumer Cyclical",
    "Consumer Defensive": "Consumer Defensive",
    "Communication Services": "Communication Services",
    "Real Estate": "Real Estate",
    "Utilities": "Utilities",
    "Basic Materials": "Basic Materials",
}

# GICS sector → ETF
_SECTOR_TO_ETF = {
    "Technology": "XLK",
    "Financial Services": "XLF",
    "Healthcare": "XLV",
    "Energy": "XLE",
    "Industrials": "XLI",
    "Consumer Defensive": "XLP",
    "Consumer Cyclical": "XLY",
    "Communication Services": "XLC",
    "Real Estate": "XLRE",
    "Utilities": "XLU",
    "Basic Materials": "XLB",
}

# 本地缓存文件路径
_CACHE_DIR = Path(__file__).parent.parent.parent / "data"
_CACHE_FILE = _CACHE_DIR / "universe_cache.json"


class StockUniverseService:
    """Finnhub 美股 universe + 板块分类"""

    def __init__(self):
        self.finnhub_key = os.getenv("Finnhub_API_Key") or os.getenv("FINNHUB_API_KEY", "")
        self.timeout = int(os.getenv("AGENT_TIMEOUT", "30"))

    def _ensure_loaded(self):
        """确保数据已加载"""
        cached = _from_cache("universe")
        if cached:
            return cached

        # 尝试从本地文件加载
        data = self._load_from_file()
        if data:
            _to_cache("universe", data)
            return data

        # 从 Finnhub 拉取
        count = self.refresh()
        if count == 0:
            logger.warning("[Universe] No data loaded")
        return _from_cache("universe") or {}

    def refresh(self) -> int:
        """从 Finnhub 拉取 symbol 列表 + profile2 获取 sector 分类"""
        if not self.finnhub_key:
            logger.warning("[Universe] Finnhub API key not set")
            return 0

        try:
            # Step 1: 拉全量 symbol 列表
            resp = requests.get(
                "https://finnhub.io/api/v1/stock/symbol",
                params={"exchange": "US"},
                headers={"X-Finnhub-Token": self.finnhub_key},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            all_symbols = resp.json()

            if not isinstance(all_symbols, list):
                logger.error(f"[Universe] Unexpected response: {type(all_symbols)}")
                return 0

            # 只保留主要交易所的 Common Stock
            major_exchanges = {"XNYS", "XNAS", "XNMS", "XNGS", "XNCM", "ARCX", "BATS"}
            common_stocks = []
            for item in all_symbols:
                if item.get("type") != "Common Stock":
                    continue
                sym = item.get("symbol", "")
                if not sym or "." in sym:
                    continue
                mic = item.get("mic", "")
                if mic in major_exchanges:
                    common_stocks.append({
                        "symbol": sym,
                        "description": item.get("description", ""),
                        "mic": mic,
                    })

            logger.info(f"[Universe] Found {len(common_stocks)} Common Stocks on major exchanges")

            # Step 2: 加载已有缓存，只查新增的
            existing = self._load_from_file() or {}
            existing_symbols = set()
            for stocks in existing.values():
                for s in stocks:
                    existing_symbols.add(s["symbol"])

            # 需要查 profile2 的新 symbol
            new_symbols = [s for s in common_stocks if s["symbol"] not in existing_symbols]
            logger.info(f"[Universe] {len(existing_symbols)} cached, {len(new_symbols)} new to fetch")

            # Step 3: 批量查 profile2（限速 60/min）
            sector_map = {}  # symbol -> sector info
            # 先把已有的放进去
            for sector, stocks in existing.items():
                for s in stocks:
                    sector_map[s["symbol"]] = s

            # 查新的（每次最多查 55 个，留余量）
            batch_size = min(len(new_symbols), 55)
            if batch_size > 0:
                logger.info(f"[Universe] Fetching profile2 for {batch_size} new symbols...")
                fetched = 0
                for item in new_symbols[:batch_size]:
                    try:
                        profile = requests.get(
                            "https://finnhub.io/api/v1/stock/profile2",
                            params={"symbol": item["symbol"]},
                            headers={"X-Finnhub-Token": self.finnhub_key},
                            timeout=10,
                        )
                        if profile.status_code == 200:
                            pdata = profile.json()
                            industry = pdata.get("finnhubIndustry", "")
                            if industry and industry in _INDUSTRY_TO_SECTOR:
                                sector = _INDUSTRY_TO_SECTOR[industry]
                                sector_map[item["symbol"]] = {
                                    "symbol": item["symbol"],
                                    "description": pdata.get("name", item["description"]),
                                    "sector": sector,
                                    "ggroup": "",
                                    "gind": industry,
                                }
                                fetched += 1
                        elif profile.status_code == 429:
                            logger.warning("[Universe] Rate limited, stopping profile2 fetch")
                            break
                        time.sleep(1.1)  # ~55 calls/min
                    except Exception as e:
                        logger.debug(f"[Universe] profile2 {item['symbol']} failed: {e}")

                logger.info(f"[Universe] Fetched {fetched} new sector classifications")

            # Step 4: 按 sector 分组
            by_sector: Dict[str, List[Dict]] = {}
            for info in sector_map.values():
                sector = info.get("sector", "")
                if not sector:
                    continue
                if sector not in by_sector:
                    by_sector[sector] = []
                by_sector[sector].append(info)

            for sector in by_sector:
                by_sector[sector].sort(key=lambda x: x["symbol"])

            total = sum(len(v) for v in by_sector.values())
            _to_cache("universe", by_sector)
            self._save_to_file(by_sector)
            logger.info(f"[Universe] Total {total} stocks in {len(by_sector)} sectors")
            return total

        except Exception as e:
            logger.error(f"[Universe] Refresh failed: {e}")
            return 0

    def _load_from_file(self) -> Optional[Dict]:
        """从本地 JSON 缓存加载"""
        try:
            if _CACHE_FILE.exists():
                data = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict) and len(data) > 0:
                    total = sum(len(v) for v in data.values())
                    logger.info(f"[Universe] Loaded {total} stocks from cache file")
                    return data
        except Exception as e:
            logger.warning(f"[Universe] Cache file load failed: {e}")
        return None

    def _save_to_file(self, data: Dict):
        """保存到本地 JSON 缓存"""
        try:
            _CACHE_DIR.mkdir(parents=True, exist_ok=True)
            _CACHE_FILE.write_text(
                json.dumps(data, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            total = sum(len(v) for v in data.values())
            logger.info(f"[Universe] Saved {total} stocks to cache file")
        except Exception as e:
            logger.warning(f"[Universe] Cache file save failed: {e}")

    def get_all_sectors(self) -> List[Dict[str, Any]]:
        """返回所有板块 [{sector, count, etf}]"""
        by_sector = self._ensure_loaded()
        result = []
        for sector, stocks in by_sector.items():
            result.append({
                "sector": sector,
                "count": len(stocks),
                "etf": _SECTOR_TO_ETF.get(sector, ""),
            })
        result.sort(key=lambda x: x["count"], reverse=True)
        return result

    def get_stocks_by_sector(self, sector: str) -> List[str]:
        """返回某板块的全部 symbol 列表"""
        by_sector = self._ensure_loaded()
        stocks = self._find_sector(by_sector, sector)
        return [s["symbol"] for s in stocks]

    def get_sector_stocks_detail(self, sector: str) -> List[Dict[str, Any]]:
        """返回某板块的股票详情列表"""
        by_sector = self._ensure_loaded()
        return self._find_sector(by_sector, sector)

    def search(self, query: str, limit: int = 20) -> List[Dict[str, Any]]:
        """按 symbol 或 description 模糊搜索"""
        by_sector = self._ensure_loaded()
        query_upper = query.upper()
        query_lower = query.lower()
        results = []

        # 优先精确匹配 symbol
        for stocks in by_sector.values():
            for s in stocks:
                if s["symbol"] == query_upper:
                    results.append(s)
                    if len(results) >= limit:
                        return results

        # 再前缀匹配 symbol
        for stocks in by_sector.values():
            for s in stocks:
                if s["symbol"].startswith(query_upper) and s not in results:
                    results.append(s)
                    if len(results) >= limit:
                        return results

        # 最后模糊匹配 description
        for stocks in by_sector.values():
            for s in stocks:
                if s not in results and query_lower in s.get("description", "").lower():
                    results.append(s)
                    if len(results) >= limit:
                        return results

        return results

    @staticmethod
    def _find_sector(by_sector: Dict, sector: str) -> List[Dict]:
        """查找板块（支持多种匹配方式）"""
        if sector in by_sector:
            return by_sector[sector]
        sector_lower = sector.lower()
        for key, val in by_sector.items():
            if key.lower() == sector_lower:
                return val
        return []


# ── 缓存工具 ────────────────────────────────────────────────

def _from_cache(key: str) -> Optional[Dict]:
    entry = _cache.get(key)
    if entry and time.time() - entry["ts"] < _CACHE_TTL:
        return entry["data"]
    return None


def _to_cache(key: str, data: Any):
    _cache[key] = {"data": data, "ts": time.time()}
