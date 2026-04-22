import sys
import os

from agent.services.global_linkage import get_market_drivers, CAUSAL_LINKAGE_MAP
from agent.services.firecrawl_service import FirecrawlService
from agent.services.quantitative_signals import compute_quant_signals, fetch_extended_data
from agent.services.tavily_service import TavilyService
from agent.services.cls_service import CLSService
from server.database import SessionLocal
from server.intelligence_archive import query_recent_cls_telegraphs, query_recent_tavily_bundle

# 港股ETF - 主流宽基+行业ETF
HK_ETFS = [
    # 宽基指数
    {"symbol": "2800.HK", "name": "盈富基金", "sector": "恒指大盘", "us": "SPY"},
    {"symbol": "3115.HK", "name": "恒生科技ETF", "sector": "科技", "us": "QQQ"},
    {"symbol": "3088.HK", "name": "恒生中国企业", "sector": "国企", "us": "KWEB"},
    # 行业ETF
    {"symbol": "3033.HK", "name": "恒生科技ETF", "sector": "科技", "us": "QQQ"},
    {"symbol": "3092.HK", "name": "AI科技ETF", "sector": "AI算力", "us": "NVDA"},
    {"symbol": "2845.HK", "name": "电动车ETF", "sector": "新能源", "us": "TSLA"},
    {"symbol": "3019.HK", "name": "环球半导体", "sector": "半导体", "us": "NVDA"},
    {"symbol": "3020.HK", "name": "环球医疗", "sector": "医疗", "us": "XLV"},
    {"symbol": "2833.HK", "name": "恒指能源", "sector": "能源", "us": "USO"},
    {"symbol": "3142.HK", "name": "越南ETF", "sector": "新兴市场", "us": "VWO"},
    {"symbol": "3028.HK", "name": "全球互联网", "sector": "互联网", "us": "KWEB"},
    {"symbol": "3010.HK", "name": "环球黄金", "sector": "黄金", "us": "GLD"},
    {"symbol": "3070.HK", "name": "环球原油", "sector": "原油", "us": "USO"},
    {"symbol": "3081.HK", "name": "价值ETF", "sector": "价值", "us": "VTV"},
    {"symbol": "3082.HK", "name": "成长ETF", "sector": "成长", "us": "VUG"},
]

# A股ETF - 主流宽基+行业ETF
CN_ETFS = [
    # 宽基指数
    {"symbol": "510300.SH", "name": "沪深300ETF", "sector": "大盘", "us": "SPY"},
    {"symbol": "510500.SH", "name": "中证500ETF", "sector": "中盘", "us": "IJH"},
    {"symbol": "510050.SH", "name": "上证50ETF", "sector": "蓝筹", "us": "DIA"},
    {"symbol": "159915.SZ", "name": "创业板ETF", "sector": "成长", "us": "QQQ"},
    {"symbol": "588000.SH", "name": "科创50ETF", "sector": "科技", "us": "QQQ"},
    # 行业ETF
    {"symbol": "512480.SH", "name": "半导体ETF", "sector": "半导体", "us": "NVDA"},
    {"symbol": "515050.SH", "name": "5GETF", "sector": "通信", "us": "SMH"},
    {"symbol": "515030.SH", "name": "新能源车ETF", "sector": "新能源", "us": "TSLA"},
    {"symbol": "159892.SZ", "name": "恒生科技ETF", "sector": "科技", "us": "QQQ"},
    {"symbol": "512170.SH", "name": "医药ETF", "sector": "医疗", "us": "XLV"},
    {"symbol": "512690.SH", "name": "酒ETF", "sector": "消费", "us": "XLP"},
    {"symbol": "510880.SH", "name": "红利ETF", "sector": "红利", "us": "VYM"},
    {"symbol": "518880.SH", "name": "黄金ETF", "sector": "黄金", "us": "GLD"},
    {"symbol": "512220.SH", "name": "煤炭ETF", "sector": "能源/周期", "us": "XLE"},
    {"symbol": "515450.SH", "name": "电力ETF", "sector": "公用事业", "us": "XLU"},
    {"symbol": "513050.SH", "name": "中概互联ETF", "sector": "互联网", "us": "KWEB"},
    {"symbol": "159819.SZ", "name": "人工智能ETF", "sector": "AI", "us": "NVDA"},
    {"symbol": "515210.SH", "name": "钢铁ETF", "sector": "周期", "us": "PICK"},
    {"symbol": "512400.SH", "name": "有色金属ETF", "sector": "周期", "us": "PICK"},
    {"symbol": "515220.SH", "name": "煤炭ETF", "sector": "能源", "us": "USO"},
    {"symbol": "159766.SZ", "name": "旅游ETF", "sector": "消费", "us": "XLY"},
]


def _macro_cache_hours(freshness: str) -> int:
    if freshness == "day":
        return max(1, int(os.getenv("INTEL_ARCHIVE_TAVILY_DAY_CACHE_HOURS", "6")))
    return max(1, int(os.getenv("INTEL_ARCHIVE_TAVILY_WEEK_CACHE_HOURS", "12")))


def _telegraph_cache_minutes() -> int:
    return max(5, int(os.getenv("INTEL_ARCHIVE_TELEGRAPH_CACHE_MINUTES", "20")))


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except Exception:
        return default


def _bundle_has_content(bundle: dict | None) -> bool:
    if not isinstance(bundle, dict):
        return False
    answer = str(bundle.get("answer") or "").strip()
    results = bundle.get("results") or []
    return bool(answer or results)


def _firecrawl_realtime_enabled() -> bool:
    key = (os.getenv("FIRECRAWL_API_KEY") or "").strip()
    if not key:
        return False
    return os.getenv("INTEL_REALTIME_FIRECRAWL_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}


def _firecrawl_allowed_keys() -> set[str]:
    raw = (
        os.getenv("INTEL_REALTIME_FIRECRAWL_ALLOWED_KEYS")
        or "fed,macro,china,treasury,geopolitical,special_regime"
    ).strip()
    return {part.strip() for part in raw.replace(";", ",").split(",") if part.strip()}


# 事实源优先：Firecrawl 的 site: 过滤映射
_FIRECRAWL_SITE_HINTS: dict[str, list[str]] = {
    "fed": ["reuters.com", "bloomberg.com", "federalreserve.gov"],
    "macro": ["reuters.com", "bloomberg.com", "bls.gov"],
    "china": ["cls.cn", "caixin.com", "gov.cn"],
    "china_policy": ["cls.cn", "caixin.com", "gov.cn", "pbc.gov.cn"],
    "treasury": ["reuters.com", "treasury.gov", "bloomberg.com"],
    "geopolitical": ["reuters.com", "bbc.com", "ft.com"],
}


def _firecrawl_query_settings(key: str, query: str) -> dict:
    freshness = "day" if key in {"geopolitical", "treasury"} else "week"
    # 事实源优先：对有 site hint 的 key，在 query 末尾追加 site: 限制（最多 3 个）
    site_hints = _FIRECRAWL_SITE_HINTS.get(key)
    enhanced_query = query
    if site_hints:
        site_clause = " OR ".join(f"site:{domain}" for domain in site_hints[:3])
        enhanced_query = f"{query} ({site_clause})"
    settings = {
        "freshness": freshness,
        "limit": max(1, int(os.getenv("INTEL_REALTIME_FIRECRAWL_RESULT_LIMIT", "3"))),
        "sources": ["news", "web"],
        "tbs": "sbd:1,qdr:d" if freshness == "day" else "sbd:1,qdr:w",
        "country": None,
        "location": None,
        "scrape_markdown": os.getenv("INTEL_REALTIME_FIRECRAWL_SCRAPE_MARKDOWN", "0").strip().lower() in {"1", "true", "yes", "on"},
        "query": enhanced_query,
        "original_query": query,
        "source_priority_applied": bool(site_hints),
    }
    if key == "china" or "中国" in query:
        settings["country"] = "CN"
    elif key in {"fed", "macro", "treasury"}:
        settings["country"] = "US"
    return settings


def _load_firecrawl_macro_bundles(queries: dict[str, str]) -> tuple[dict[str, dict], dict[str, object]]:
    stats: dict[str, object] = {
        "enabled": _firecrawl_realtime_enabled(),
        "used_keys": [],
        "skipped_keys": {},
        "estimated_credits": 0,
        "requested_keys": list((queries or {}).keys()),
    }
    if not queries or not _firecrawl_realtime_enabled():
        return {}, stats

    allowed_keys = _firecrawl_allowed_keys()
    service = FirecrawlService()
    if not service.is_available:
        stats["enabled"] = False
        stats["skipped_keys"] = {key: "missing_api_key" for key in queries}
        return {}, stats

    max_queries = max(0, int(os.getenv("INTEL_REALTIME_FIRECRAWL_MAX_QUERIES", "3")))
    max_estimated_credits = max(1.0, _env_float("INTEL_REALTIME_FIRECRAWL_MAX_ESTIMATED_CREDITS", 8.0))
    timeout_ms = max(3000, int(os.getenv("INTEL_REALTIME_FIRECRAWL_TIMEOUT_MS", "30000")))
    max_age_ms = max(0, int(os.getenv("INTEL_REALTIME_FIRECRAWL_MAX_AGE_MS", "172800000")))

    bundles: dict[str, dict] = {}
    planned_count = 0
    estimated_credits = 0.0
    skipped: dict[str, str] = {}

    for key, query in (queries or {}).items():
        if allowed_keys and key not in allowed_keys:
            skipped[key] = "not_allowed"
            continue
        if planned_count >= max_queries:
            skipped[key] = "max_queries"
            continue

        settings = _firecrawl_query_settings(key, query)
        next_cost = service.estimate_search_credits(
            limit=settings["limit"],
            sources=settings["sources"],
            scrape_markdown=settings["scrape_markdown"],
        )
        if estimated_credits + next_cost > max_estimated_credits:
            skipped[key] = "max_estimated_credits"
            continue

        planned_count += 1
        estimated_credits += next_cost
        bundle = service.search_bundle(
            query=settings["query"],
            freshness=settings["freshness"],
            limit=settings["limit"],
            sources=settings["sources"],
            tbs=settings["tbs"],
            location=settings["location"],
            country=settings["country"],
            timeout_ms=timeout_ms,
            scrape_markdown=settings["scrape_markdown"],
            max_age_ms=max_age_ms,
        )
        if _bundle_has_content(bundle):
            bundles[key] = bundle
        else:
            skipped[key] = str(bundle.get("error") or "empty_result")

    stats["used_keys"] = list(bundles.keys())
    stats["skipped_keys"] = skipped
    stats["estimated_credits"] = estimated_credits
    return bundles, stats


def _load_cached_macro_bundles(db, queries: dict[str, str]) -> tuple[dict[str, dict], dict[str, str], list[str]]:
    cached: dict[str, dict] = {}
    missing: dict[str, str] = {}
    hits: list[str] = []
    for key, query in (queries or {}).items():
        freshness = "day" if key in ["sentiment_noise", "geopolitical"] else "week"
        bundle = query_recent_tavily_bundle(
            db,
            category=key,
            query_text=query,
            lookback_hours=_macro_cache_hours(freshness),
        )
        if bundle:
            cached[key] = bundle
            hits.append(key)
        else:
            missing[key] = query
    return cached, missing, hits


def _load_cached_sector_bundle(db, sector_name: str, us_symbol: str) -> dict | None:
    query = f"{sector_name} {us_symbol} sector performance outlook past week"
    return query_recent_tavily_bundle(
        db,
        category=f"sector_news:{sector_name}",
        query_text=query,
        lookback_hours=max(1, int(os.getenv("INTEL_ARCHIVE_SECTOR_CACHE_HOURS", "12"))),
    )


def surgical_screener_node(state, custom_queries=None):
    """收集所有可用数据，交给大模型分析"""
    print("\n[数据收集] 正在获取全球市场数据...")

    tavily = TavilyService()
    cls = CLSService()
    archive_db = SessionLocal()

    try:
        # 1. 全球市场数据（价格+涨跌幅）
        drivers = get_market_drivers()

        # 1.5 量化信号层
        northbound_flow = None
        try:
            from agent.services.ashare_data_hub import AShareDataHub
            northbound_flow = AShareDataHub().get_north_funds()
        except Exception as exc:
            print(f"  [量化信号] 北向资金获取失败: {exc}")

        extended_data = None
        try:
            extended_data = fetch_extended_data()
        except Exception as exc:
            print(f"  [量化信号] 扩展数据获取失败: {exc}")

        quant_signals = compute_quant_signals(drivers, northbound_flow, extended_data)
        active_signals = [s for s in quant_signals if s.get("direction") not in ("neutral", "")]
        print(f"  [量化信号] {len(quant_signals)} 个信号，{len(active_signals)} 个有方向")

        # 2. 所有宏观情报 (优先查 archive，再 fallback 到实时搜索)
        query_map = custom_queries or {
            "fed": "Latest Fed policy signals and interest rate path",
            "macro": "US CPI and GDP latest economic data outlook",
            "china": "中国最新货币与财政政策 股市监管",
            "sentiment_noise": "A股 最新散户情绪与博主讨论热点",
        }
        cached_macro_bundle, missing_macro_queries, macro_cache_hits = _load_cached_macro_bundles(archive_db, query_map)
        live_macro_bundle = (
            tavily.get_macro_intelligence_bundle(custom_queries=missing_macro_queries)
            if missing_macro_queries else {}
        )
        remaining_macro_queries = {
            key: query
            for key, query in missing_macro_queries.items()
            if not _bundle_has_content(live_macro_bundle.get(key))
        }
        firecrawl_macro_bundle, firecrawl_usage = _load_firecrawl_macro_bundles(remaining_macro_queries)
        macro_bundle = {**cached_macro_bundle, **live_macro_bundle}
        for key, bundle in firecrawl_macro_bundle.items():
            if not _bundle_has_content(macro_bundle.get(key)):
                macro_bundle[key] = bundle
        macro = {key: str(bundle.get("answer") or "") for key, bundle in macro_bundle.items()}

        # 3. 财联社本土情报 (优先查 archive)
        telegraphs = query_recent_cls_telegraphs(
            archive_db,
            lookback_minutes=_telegraph_cache_minutes(),
            limit=30,
        )
        telegraph_source = "archive" if telegraphs else "live"
        if not telegraphs:
            telegraphs = cls.fetch_telegraphs(30) or []

        # 4. 猎手级异动发现 (Chain Reaction Detection)
        alert_chains = []
        for sym, config in CAUSAL_LINKAGE_MAP.items():
            change = drivers.get(sym, {}).get("change", 0)
            if abs(change) > 1.2: # 设定异动阈值
                alert_chains.append({
                    "source": sym,
                    "change": change,
                    "logic": config["logic"],
                    "positive": config.get("positive", []),
                    "negative": config.get("negative", [])
                })

        # 5. 识别波动显著的板块 (优先查 archive)
        all_us_etfs = HK_ETFS + CN_ETFS
        unique_sectors = {}
        for s in all_us_etfs:
            change = drivers.get(s["us"], {}).get("change", 0)
            if s["sector"] not in unique_sectors or abs(change) > abs(unique_sectors[s["sector"]]["change"]):
                unique_sectors[s["sector"]] = {"us": s["us"], "change": change}
        
        # 按绝对涨跌幅排序，取前 3 个
        top_movers = sorted(unique_sectors.items(), key=lambda x: abs(x[1]["change"]), reverse=True)[:3]
        top_sector_names = [m[0] for m in top_movers if abs(m[1]["change"]) > 1.0]
        
        sector_news_cache = {}
        sector_news_bundle_cache = {}
        sector_cache_hits = []
        for sector_name in top_sector_names:
            print(f"🔍 正在获取显著波动板块新闻: {sector_name}...")
            cached_bundle = _load_cached_sector_bundle(archive_db, sector_name, unique_sectors[sector_name]["us"])
            if cached_bundle:
                sector_cache_hits.append(sector_name)
                bundle = cached_bundle
            else:
                bundle = tavily.get_sector_news_bundle(sector_name, unique_sectors[sector_name]["us"])
            sector_news_bundle_cache[sector_name] = bundle
            sector_news_cache[sector_name] = str(bundle.get("answer") or "")

        # 6. 组装港股ETF数据
        hk_etfs = []
        for s in HK_ETFS:
            us_change = drivers.get(s["us"], {}).get("change", 0)
            news = sector_news_cache.get(s["sector"], "")

            hk_etfs.append(
                {
                    "symbol": s["symbol"],
                    "name": s["name"],
                    "sector": s["sector"],
                    "market": "港股",
                    "us_lead": s["us"],
                    "us_change": us_change,
                    "sector_news": news[:300] if news else "",
                }
            )

        # 7. 组装A股ETF数据
        cn_etfs = []
        for s in CN_ETFS:
            us_change = drivers.get(s["us"], {}).get("change", 0)
            news = sector_news_cache.get(s["sector"], "")

            cn_etfs.append(
                {
                    "symbol": s["symbol"],
                    "name": s["name"],
                    "sector": s["sector"],
                    "market": "A股",
                    "us_lead": s["us"],
                    "us_change": us_change,
                    "sector_news": news[:300] if news else "",
                }
            )

        # 8. 完整数据报告
        alerts_text = chr(10).join([f"⚠️ 预警指标 {c['source']} ({c['change']:+.1f}%): {c['logic']}" for c in alert_chains]) if alert_chains else "暂无源头指标异动"
        
        report = f"""
【数据采集时间戳: {tavily.real_today} | 模拟决策日期: 2026-03-20】

=== Archive 命中情况 ===
宏观查询命中: {len(macro_cache_hits)}/{len(query_map)} | 命中项: {', '.join(macro_cache_hits) if macro_cache_hits else '无'}
Firecrawl补位: {len(firecrawl_usage.get("used_keys", []))}/{len(remaining_macro_queries)} | 命中项: {', '.join(firecrawl_usage.get("used_keys", [])) if firecrawl_usage.get("used_keys") else '无'}
板块新闻命中: {len(sector_cache_hits)}/{len(top_sector_names)} | 命中项: {', '.join(sector_cache_hits) if sector_cache_hits else '无'}
电报来源: {telegraph_source}

=== 🔴 猎手连锁反应预警 (Chain Reaction Alerts) ===
{alerts_text}

=== 全球核心流动性 ===
美元指数: {drivers.get("DX-Y.NYB", {}).get("price", 0)} ({drivers.get("DX-Y.NYB", {}).get("change", 0):+.2f}%)
离岸人民币: {drivers.get("USDCNH=X", {}).get("price", 0)} ({drivers.get("USDCNH=X", {}).get("change", 0):+.2f}%)
美债10Y: {drivers.get("^TNX", {}).get("price", 0)}% ({drivers.get("^TNX", {}).get("change", 0):+.2f}%)
市场情绪: VIX {drivers.get("^VIX", {}).get("price", 0)} ({drivers.get("^VIX", {}).get("change", 0):+.2f}%)

=== 美股大盘趋势 ===
SPY: {drivers.get("SPY", {}).get("change", 0):+.2f}% | QQQ: {drivers.get("QQQ", {}).get("change", 0):+.2f}%
避险资产: GLD黄金 {drivers.get("GLD", {}).get("change", 0):+.2f}% | USO原油 {drivers.get("USO", {}).get("change", 0):+.2f}%

=== 美联储情报 ===
{macro.get("fed", "N/A")}

=== 美国经济数据(CPI/非农/GDP) ===
{macro.get("macro", "N/A")}

=== 特朗普政策(关税/制裁/贸易/美联储) ===
{macro.get("trump", "N/A")}

=== 美国财政部 ===
{macro.get("treasury", "N/A")}

=== 地缘与博弈情报 ===
地缘冲突: {macro.get("geopolitical", "N/A")}
贸易制裁/关税/脱钩: {macro.get("special_regime", "N/A")}

=== 全网情绪噪音 (Retail/Blogger Heat) ===
{macro.get("sentiment_noise", "N/A")}

=== 中国政策 ===
{macro.get("china", "N/A")}

=== 财联社电报 ===
{chr(10).join([f"[{t.get('time', '')}] {t.get('title', t.get('content', ''))[:80]}" for t in telegraphs[:5]]) if telegraphs else "无"}

=== 量化信号层 (Quantitative Signals) ===
{chr(10).join([f"{'[多]' if s['direction']=='bullish' else '[空]' if s['direction']=='bearish' else '[中]'} {s['title']}: {s['claim'][:100]}" for s in quant_signals]) if quant_signals else "无量化信号"}

=== 港股ETF池 ({len(hk_etfs)}个) ===
{chr(10).join([f"- {s['symbol']} {s['name']} ({s['sector']}): 联动美股{s['us_lead']} {s['us_change']:+.1f}%" for s in hk_etfs])}

=== A股ETF池 ({len(cn_etfs)}个) ===
{chr(10).join([f"- {s['symbol']} {s['name']} ({s['sector']}): 联动美股{s['us_lead']} {s['us_change']:+.1f}%" for s in cn_etfs])}
"""

        all_etfs = hk_etfs + cn_etfs
        print(
            f"✅ 数据收集完成: {len(hk_etfs)}个港股ETF + {len(cn_etfs)}个A股ETF = {len(all_etfs)}个标的"
        )

        return {
            "market_report": report,
            "hk_etfs": hk_etfs,
            "cn_etfs": cn_etfs,
            "all_etfs": all_etfs,
            "drivers": drivers,
            "macro": macro,
            "macro_bundle": macro_bundle,
            "telegraphs": telegraphs,
            "alert_chains": alert_chains,
            "quant_signals": quant_signals,
            "top_movers": top_movers,
            "sector_news_cache": sector_news_cache,
            "sector_news_bundle_cache": sector_news_bundle_cache,
            "archive_usage": {
                "macro_cache_hits": macro_cache_hits,
                "macro_missing_queries": list(missing_macro_queries.keys()),
                "firecrawl_usage": firecrawl_usage,
                "sector_cache_hits": sector_cache_hits,
                "telegraph_source": telegraph_source,
            },
        }
    finally:
        archive_db.close()


if __name__ == "__main__":
    result = surgical_screener_node({})
    print(f"\n收集了 {len(result['all_etfs'])} 个ETF")
    print(result["market_report"])
