"""Macro Service - 宏观经济数据（Finnhub 报价 + 美国经济日历 + 美联储动态）

数据源:
- Finnhub quote API: SPY/QQQ/GLD/TLT/UUP/VIXY/^TNX
- 汇通财经 USAdata (主): rl.fx678.com/USAdata.html 仅美国经济指标
- ForexFactory calendar (备): USD High/Medium impact 经济事件
- 汇通财经 Fed: bank.fx678.com 当前利率 + news.fx678.com/column/FEDJYJY 决议纪要

缓存策略: 4 小时（宏观数据变化慢）
"""
import os
import re
import time
import logging
import requests
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)

# 日级别缓存
_cache: Dict[str, Any] = {}
_CACHE_TTL = int(os.getenv("MACRO_CACHE_TTL", "14400"))  # 默认 4 小时

# Finnhub ETF -> 宏观指标映射
_MACRO_SYMBOLS = {
    "SPY": {"name": "标普500", "type": "equity"},
    "QQQ": {"name": "纳斯达克", "type": "equity"},
    "GLD": {"name": "黄金", "type": "safe_haven"},
    "TLT": {"name": "美债20Y", "type": "bond"},
    "UUP": {"name": "美元指数", "type": "dollar"},
    "VIXY": {"name": "VIX恐慌指数", "type": "vix"},
    "^TNX": {"name": "10Y国债收益率", "type": "yield_10y"},
}


class MacroService:
    """宏观经济数据服务"""

    def __init__(self):
        self.finnhub_key = os.getenv("Finnhub_API_Key") or os.getenv("FINNHUB_API_KEY", "")
        self.timeout = int(os.getenv("AGENT_TIMEOUT", "15"))

    def get_macro_data(self) -> Dict[str, Any]:
        """获取完整宏观数据（带缓存）"""
        cached = _from_cache("macro_all")
        if cached:
            logger.info("[MacroService] Using cached macro data")
            return cached

        quotes = self._fetch_quotes()
        events = self._fetch_economic_calendar()
        fed_info = self._fetch_fed_info()
        macro_bias, macro_summary = self._analyze_macro(quotes, events)

        result = {
            **quotes,
            "upcoming_events": events,
            "fed": fed_info,
            "macro_bias": macro_bias,
            "macro_summary": macro_summary,
        }

        _to_cache("macro_all", result)
        return result

    # ─── Finnhub 报价 ────────────────────────────────────────

    def _fetch_quotes(self) -> Dict[str, Any]:
        """从 Finnhub 获取宏观 ETF 报价"""
        if not self.finnhub_key:
            logger.warning("Finnhub API key not set, skipping macro quotes")
            return {}

        result = {}
        for symbol, meta in _MACRO_SYMBOLS.items():
            try:
                data = self._fetch_single_quote(symbol)
                if data:
                    result[symbol.lower()] = {
                        "name": meta["name"],
                        "price": data["c"],
                        "change": data["d"],
                        "change_pct": round(data["dp"], 2),
                        "high": data["h"],
                        "low": data["l"],
                        "prev_close": data["pc"],
                        "signal": self._quote_signal(symbol, data["dp"], meta["type"]),
                    }
            except Exception as e:
                logger.warning(f"Finnhub quote {symbol} failed: {e}")

        return result

    def _fetch_single_quote(self, symbol: str) -> Optional[Dict]:
        """获取单个 ETF 报价"""
        resp = requests.get(
            "https://finnhub.io/api/v1/quote",
            params={"symbol": symbol},
            headers={"X-Finnhub-Token": self.finnhub_key},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        # Finnhub 返回 c=0 表示无数据
        if data.get("c", 0) == 0:
            return None
        return data

    @staticmethod
    def _quote_signal(symbol: str, change_pct: float, asset_type: str) -> str:
        """根据涨跌幅生成信号"""
        if asset_type == "dollar":
            if change_pct > 0.5:
                return "美元走强，利空风险资产"
            elif change_pct < -0.5:
                return "美元走弱，利多风险资产"
            return "美元平稳"

        elif asset_type == "equity":
            if change_pct > 1:
                return "美股大涨，风险偏好上升"
            elif change_pct > 0.3:
                return "美股小涨"
            elif change_pct < -1:
                return "美股大跌，风险偏好下降"
            elif change_pct < -0.3:
                return "美股小跌"
            return "美股平稳"

        elif asset_type == "safe_haven":
            if change_pct > 1:
                return "黄金大涨，避险情绪升温"
            elif change_pct < -1:
                return "黄金回落，避险情绪降温"
            return "黄金平稳"

        elif asset_type == "bond":
            if change_pct > 0.5:
                return "美债价格上涨（收益率下行），利多风险资产"
            elif change_pct < -0.5:
                return "美债价格下跌（收益率上行），利空风险资产"
            return "美债平稳"

        elif asset_type == "vix":
            if change_pct > 10:
                return "VIX飙升，市场恐慌"
            elif change_pct > 3:
                return "VIX上升，市场谨慎"
            elif change_pct < -5:
                return "VIX回落，市场乐观"
            return "VIX平稳"

        elif asset_type == "yield_10y":
            if change_pct > 3:
                return "10Y收益率大幅上行，利空成长股"
            elif change_pct > 1:
                return "10Y收益率上行，关注估值压力"
            elif change_pct < -3:
                return "10Y收益率大幅下行，利多成长股"
            elif change_pct < -1:
                return "10Y收益率下行，估值压力缓解"
            return "10Y收益率平稳"

        return ""

    # ─── 经济日历 ─────────────────────────────────────────────

    def _fetch_economic_calendar(self) -> List[Dict]:
        """获取经济日历：汇通财经优先（含公布值），ForexFactory 兜底"""
        events = self._fetch_fx678_calendar()
        if events:
            logger.info(f"[MacroService] USAdata: {len(events)} events")
            return events

        logger.info("[MacroService] USAdata failed, falling back to ForexFactory")
        return self._fetch_forexfactory_calendar()

    def _fetch_fx678_calendar(self) -> List[Dict]:
        """从汇通财经 USAdata 页面获取美国经济数据（仅美国，无日本/加拿大噪音）

        数据源: https://rl.fx678.com/USAdata.html
        表格 class="cjsj_tab3"，每行一个指标:
        指标名 | 前值 | 预测值 | 公布值 | 公布日期 | 下次公布 | 重要性(星) | 链接
        """
        try:
            from bs4 import BeautifulSoup
        except ImportError:
            logger.warning("[MacroService] beautifulsoup4 not installed, skip fx678")
            return []

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }

        try:
            resp = requests.get(
                "https://rl.fx678.com/USAdata.html",
                headers=headers, timeout=self.timeout,
            )
            if resp.status_code != 200:
                logger.warning(f"[MacroService] USAdata.html status={resp.status_code}")
                return []
            soup = BeautifulSoup(resp.text, "html.parser")
            return self._parse_usa_data_page(soup)
        except Exception as e:
            logger.warning(f"[MacroService] USAdata.html failed: {e}")
            return []

    def _parse_usa_data_page(self, soup) -> List[Dict]:
        """解析 USAdata.html 表格

        表格 class="cjsj_tab3"，每行 8 列:
        td[0]: 指标名 (a 标签)
        td[1]: 前值 (class tab_font)
        td[2]: 预测值
        td[3]: 公布值 (class gb_td)
        td[4]: 公布日期+下次日期粘连 (内含 2 个日期)
        td[5]: 下次公布日期 (MM-DD 或 --)
        td[6]: 重要性 (img src 含 star_N)
        td[7]: 链接

        注意: USAdata 页面已是精选美国数据，全部 star_3，无需过滤重要性
        日期格式为 MM-DD，需补全年份
        """
        events = []
        now = datetime.now()
        current_year = now.year

        table = soup.find("table", class_="cjsj_tab3")
        if not table:
            tables = soup.find_all("table")
            for t in tables:
                if t.find("td", class_="tab_font"):
                    table = t
                    break
        if not table:
            logger.warning("[MacroService] USAdata table not found")
            return []

        for tr in table.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) < 6:
                continue

            # 指标名
            indicator = tds[0].get_text(strip=True)
            if not indicator:
                continue

            # 前值 / 预测值 / 公布值
            previous = tds[1].get_text(strip=True)
            forecast = tds[2].get_text(strip=True)
            actual = tds[3].get_text(strip=True)

            # 下次公布日期 (td[5])
            next_date_raw = tds[5].get_text(strip=True) if len(tds) > 5 else ""

            # 重要性: 从 img src 提取 star_N
            stars = 3  # USAdata 默认都是重要数据
            if len(tds) > 6:
                img = tds[6].find("img")
                if img and img.get("src"):
                    import re as _re
                    m = _re.search(r"star_(\d)", img["src"])
                    if m:
                        stars = int(m.group(1))

            # 解析公布日期 — 从 td[4] 提取第一个 MM-DD
            publish_date_raw = ""
            td4_text = tds[4].get_text(strip=True)
            if td4_text and td4_text != "--":
                # td[4] 可能是 "02-1402-21" 或 "02-13--"，取前 5 字符
                publish_date_raw = td4_text[:5]

            # 补全年份
            publish_date = self._complete_date(publish_date_raw, current_year)
            next_date = self._complete_date(next_date_raw, current_year) if next_date_raw and next_date_raw != "--" else ""

            # 计算 days_away
            days_away = None
            if next_date:
                try:
                    next_dt = datetime.strptime(next_date, "%Y-%m-%d")
                    days_away = (next_dt - now).days
                except (ValueError, TypeError):
                    pass

            # 判断是否已公布
            is_published = bool(actual and actual not in ("--", "---", ""))

            event = {
                "event": f"美国{indicator}",
                "impact": "High" if stars >= 3 else "Medium",
                "previous": previous,
                "forecast": forecast,
                "actual": actual if is_published else "",
                "stars": stars,
            }

            if is_published and publish_date:
                event["date"] = publish_date
                event["status"] = "已公布"
                # 已公布事件：days_away 用下次公布日期（供前端/日志参考）
                if next_date:
                    event["next_publish_date"] = next_date
            elif next_date:
                # 未公布事件：date 和 days_away 都用下次公布日期
                event["date"] = next_date
                if days_away is not None:
                    event["days_away"] = days_away

            events.append(event)

        return self._filter_usa_events(events)

    @staticmethod
    def _complete_date(mm_dd: str, year: int) -> str:
        """将 MM-DD 格式补全为 YYYY-MM-DD"""
        if not mm_dd or mm_dd == "--" or len(mm_dd) < 5:
            return ""
        try:
            dt = datetime.strptime(f"{year}-{mm_dd}", "%Y-%m-%d")
            return dt.strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            return ""

    def _filter_usa_events(self, events: List[Dict]) -> List[Dict]:
        """筛选和排序美国经济数据事件"""
        now = datetime.now()
        upcoming = []
        recent = []

        for ev in events:
            # 计算 surprise
            actual = ev.get("actual", "")
            forecast = ev.get("forecast", "")
            if actual and forecast and actual not in ("--", "---") and forecast not in ("--", "---"):
                surprise = self._calc_surprise(actual, forecast)
                if surprise is not None:
                    ev["surprise"] = surprise
                    ev["surprise_direction"] = "above" if surprise > 0 else "below" if surprise < 0 else "inline"

            if ev.get("status") == "已公布":
                recent.append(ev)
            else:
                upcoming.append(ev)

        # 即将公布: 按日期排序
        upcoming.sort(key=lambda x: x.get("days_away", 999))
        # 已公布: 高重要性优先，然后按日期倒序
        recent.sort(key=lambda x: (-x.get("stars", 0), x.get("date", "")), reverse=False)

        return (upcoming[:10] + recent[:10])[:20]

    @staticmethod
    def _calc_surprise(actual_str: str, forecast_str: str) -> Optional[float]:
        """计算实际值 vs 预期值的意外百分比，clamp 到 [-100, 100]"""
        try:
            actual_clean = actual_str.replace("%", "").replace(",", "").replace("万", "").strip()
            forecast_clean = forecast_str.replace("%", "").replace(",", "").replace("万", "").strip()
            actual_val = float(actual_clean)
            forecast_val = float(forecast_clean)
            if forecast_val == 0:
                return None
            raw = (actual_val - forecast_val) / abs(forecast_val) * 100
            return round(max(-100, min(100, raw)), 1)
        except (ValueError, TypeError):
            return None

    def _fetch_forexfactory_calendar(self) -> List[Dict]:
        """从 ForexFactory 获取 USD 高影响经济事件（兜底，无 actual）"""
        events = []

        for url in [
            "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
            "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
        ]:
            try:
                resp = requests.get(url, timeout=self.timeout)
                resp.raise_for_status()
                data = resp.json()

                for e in data:
                    if e.get("country") != "USD":
                        continue
                    if e.get("impact") not in ("High", "Medium"):
                        continue

                    event_time = e.get("date", "")
                    events.append({
                        "date": event_time,
                        "event": e.get("title", ""),
                        "impact": e.get("impact", ""),
                        "forecast": e.get("forecast", ""),
                        "previous": e.get("previous", ""),
                    })
            except Exception as ex:
                logger.warning(f"ForexFactory calendar fetch failed ({url}): {ex}")

        now = datetime.now()
        upcoming = []
        recent = []
        for ev in events:
            try:
                dt_str = ev["date"][:19]
                dt = datetime.fromisoformat(dt_str)
                ev["days_away"] = (dt - now).days
                if dt >= now - timedelta(hours=12):
                    upcoming.append(ev)
                elif dt >= now - timedelta(days=7) and ev.get("impact") == "High":
                    ev["status"] = "已公布"
                    recent.append(ev)
            except (ValueError, TypeError):
                upcoming.append(ev)

        upcoming.sort(key=lambda x: x.get("date", ""))
        recent.sort(key=lambda x: x.get("date", ""), reverse=True)
        return (upcoming + recent[:5])[:10]

    # ─── 美联储动态 ───────────────────────────────────────────

    def _fetch_fed_info(self) -> Dict[str, Any]:
        """获取美联储信息：当前利率 + 最新决议纪要摘要"""
        fed = {}

        # 1. 当前利率 — 从 bank.fx678.com JS 变量提取
        try:
            rate = self._fetch_fed_rate()
            if rate:
                fed["current_rate"] = rate
        except Exception as e:
            logger.warning(f"[MacroService] Fed rate fetch failed: {e}")

        # 2. 最新决议纪要文章
        try:
            articles = self._fetch_fed_minutes()
            if articles:
                fed["recent_minutes"] = articles
        except Exception as e:
            logger.warning(f"[MacroService] Fed minutes fetch failed: {e}")

        return fed

    def _fetch_fed_rate(self) -> Optional[str]:
        """从 bank.fx678.com 提取当前联邦基金利率

        页面 JS 变量: current_all_rate_json = {"FED":"3.5-3.75",...}
        """
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        }
        resp = requests.get(
            "https://bank.fx678.com/",
            headers=headers, timeout=self.timeout,
        )
        if resp.status_code != 200:
            return None

        # 提取 JSON: var current_all_rate_json = JSON.parse('{"FED":"3.5-3.75",...}');
        match = re.search(r"current_all_rate_json\s*=\s*JSON\.parse\('(\{.*?\})'\)", resp.text)
        if match:
            import json
            try:
                rates = json.loads(match.group(1))
                return rates.get("FED")
            except (json.JSONDecodeError, KeyError):
                pass
        return None

    def _fetch_fed_minutes(self) -> List[Dict[str, str]]:
        """从 news.fx678.com/column/FEDJYJY 获取最新 3 篇美联储决议纪要

        页面结构: ul.list > li.item
        每篇: a[href] > h3(标题) + p(摘要), i.recent(日期)
        详情页: div.content#content 包含全文
        """
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        }
        try:
            from bs4 import BeautifulSoup
        except ImportError:
            return []

        resp = requests.get(
            "https://news.fx678.com/column/FEDJYJY",
            headers=headers, timeout=self.timeout,
        )
        if resp.status_code != 200:
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        articles = []

        for item in soup.select("li.item")[:3]:
            title_tag = item.find("h3")
            summary_tag = item.find("p")
            date_tag = item.find("i", class_="recent")

            if not title_tag:
                continue

            article = {
                "title": title_tag.get_text(strip=True),
                "summary": summary_tag.get_text(strip=True)[:200] if summary_tag else "",
                "date": date_tag.get_text(strip=True) if date_tag else "",
            }

            articles.append(article)

        if articles:
            logger.info(f"[MacroService] Fed minutes: {len(articles)} articles, latest: {articles[0].get('date', '?')}")

        return articles

    # ─── 综合分析 ─────────────────────────────────────────────

    def _analyze_macro(
        self, quotes: Dict[str, Any], events: List[Dict]
    ) -> tuple:
        """综合分析宏观环境，返回 (bias, summary)"""
        signals = []
        bullish_count = 0
        bearish_count = 0

        # 美股
        spy = quotes.get("spy", {})
        qqq = quotes.get("qqq", {})
        if spy.get("change_pct") is not None:
            pct = spy["change_pct"]
            if pct > 0.3:
                bullish_count += 1
                signals.append(f"美股上涨({pct:+.1f}%)")
            elif pct < -0.3:
                bearish_count += 1
                signals.append(f"美股下跌({pct:+.1f}%)")

        # 美元
        uup = quotes.get("uup", {})
        if uup.get("change_pct") is not None:
            pct = uup["change_pct"]
            if pct > 0.3:
                bearish_count += 1  # 美元强 → 利空风险资产
                signals.append(f"美元走强({pct:+.1f}%)")
            elif pct < -0.3:
                bullish_count += 1
                signals.append(f"美元走弱({pct:+.1f}%)")

        # 黄金
        gld = quotes.get("gld", {})
        if gld.get("change_pct") is not None:
            pct = gld["change_pct"]
            if pct > 1:
                signals.append(f"黄金大涨({pct:+.1f}%)，避险升温")
            elif pct < -1:
                signals.append(f"黄金回落({pct:+.1f}%)")

        # 美债
        tlt = quotes.get("tlt", {})
        if tlt.get("change_pct") is not None:
            pct = tlt["change_pct"]
            if pct > 0.3:
                bullish_count += 1  # 收益率下行 → 利多
                signals.append("美债收益率下行")
            elif pct < -0.3:
                bearish_count += 1
                signals.append("美债收益率上行")

        # 10Y 国债收益率
        tnx = quotes.get("^tnx", {})
        if tnx.get("price") is not None:
            yield_10y = tnx["price"]
            pct = tnx.get("change_pct", 0)
            if yield_10y > 4.5:
                bearish_count += 1
                signals.append(f"10Y收益率{yield_10y:.2f}%(高位，估值承压)")
            elif yield_10y < 3.5:
                bullish_count += 1
                signals.append(f"10Y收益率{yield_10y:.2f}%(低位，利多成长)")
            elif abs(pct) > 2:
                signals.append(f"10Y收益率{yield_10y:.2f}%({pct:+.1f}%)")

        # VIX
        vixy = quotes.get("vixy", {})
        if vixy.get("change_pct") is not None:
            pct = vixy["change_pct"]
            if pct > 5:
                bearish_count += 1
                signals.append(f"VIX上升({pct:+.1f}%)，恐慌加剧")
            elif pct < -5:
                bullish_count += 1
                signals.append(f"VIX回落({pct:+.1f}%)，情绪改善")

        # 经济数据意外
        surprises = [e for e in events if e.get("surprise") is not None and e.get("status") == "已公布"]
        if surprises:
            positive = [e for e in surprises if e["surprise"] > 5]
            negative = [e for e in surprises if e["surprise"] < -5]
            if positive:
                names = [e["event"] for e in positive[:2]]
                signals.append(f"经济数据超预期: {', '.join(names)}")
            if negative:
                names = [e["event"] for e in negative[:2]]
                signals.append(f"经济数据不及预期: {', '.join(names)}")

        # 事件预警
        high_events_soon = [
            e for e in events
            if e.get("impact") == "High" and e.get("days_away", 99) <= 2
        ]
        if high_events_soon:
            names = [e["event"] for e in high_events_soon[:3]]
            signals.append(f"近期重大事件: {', '.join(names)}")

        # 判断 bias
        if bullish_count > bearish_count + 1:
            bias = "bullish"
        elif bearish_count > bullish_count + 1:
            bias = "bearish"
        else:
            bias = "neutral"

        summary = "，".join(signals) if signals else "宏观环境无明显变化"

        return bias, summary


# ─── 缓存工具 ────────────────────────────────────────────────

def _from_cache(key: str) -> Optional[Dict]:
    entry = _cache.get(key)
    if entry and time.time() - entry["ts"] < _CACHE_TTL:
        return entry["data"]
    return None


def _to_cache(key: str, data: Dict):
    _cache[key] = {"data": data, "ts": time.time()}
