"""Decision Agent - 场景识别 + Bull/Bear 两轮对抗辩论 + Judge 裁决（美股版）

6 次 LLM 调用：
  Scene: 场景识别，输出分析重点指引（1 次）
  R1: Bull + Bear 并行立论（2 次）
  R2: Bull + Bear 并行交叉反驳（2 次）
  Judge: 基于两轮辩论 + 原始数据独立裁决（1 次）
输出 llm_view 兼容 risk_check 节点。
"""
import os
import json
import re
import logging
import concurrent.futures
from datetime import datetime
from typing import Dict, Any, Optional
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate

logger = logging.getLogger(__name__)


def decision_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Decision Agent: Bull/Bear 辩论 → Judge 裁决"""
    tech = state.get("tech_summary", {})
    market = state.get("market_summary", {})
    news_view = state.get("news_view", {})
    fundamental_view = state.get("fundamental_view", {})
    macro_view = state.get("macro_view")
    sector_view = state.get("sector_view", {})
    data_sources = state.get("data_sources", {})

    quality_note = _assess_data_quality(data_sources, news_view, fundamental_view, macro_view, sector_view)
    if quality_note:
        logger.warning(f"[DecisionAgent] quality_note: {quality_note}")

    context = _build_shared_context(tech, market, news_view, fundamental_view, macro_view, sector_view)
    context["quality_note"] = quality_note

    progress_cb = state.get("_progress_callback")

    try:
        # 场景识别（辩论前）
        scene_guidance, primary_scene = _run_scene_recognition(state, callback=progress_cb)
        context["scene_guidance"] = scene_guidance
        context["scene_rules"] = _get_scene_rules(primary_scene)

        bull_case, bear_case = _run_debate(context, callback=progress_cb)
        state["bull_case"] = bull_case
        state["bear_case"] = bear_case

        bull_r1_conf = bull_case.get("round1", {}).get("confidence", bull_case.get("confidence"))
        bull_r2_conf = bull_case.get("confidence")
        bear_r1_conf = bear_case.get("round1", {}).get("confidence", bear_case.get("confidence"))
        bear_r2_conf = bear_case.get("confidence")
        logger.info(
            f"[Debate] Bull R1: {bull_r1_conf} -> R2: {bull_r2_conf}, "
            f"Bear R1: {bear_r1_conf} -> R2: {bear_r2_conf}"
        )

        llm_view = _run_judge(bull_case, bear_case, context, callback=progress_cb)
        state["llm_view"] = llm_view

        logger.info(
            f"[Judge] action={llm_view.get('action')} "
            f"confidence={llm_view.get('confidence')} "
            f"winner={llm_view.get('winner')}"
        )

    except Exception as e:
        logger.error(f"[DecisionAgent] failed: {e}")
        state["error"] = str(e)
        state["llm_view"] = {
            "action": "hold",
            "confidence": 0.0,
            "risk_level": "high",
            "sentiment": "neutral",
            "narrative": f"决策失败: {e}",
        }

    return state


# --- 数据质量评估 ---

def _assess_data_quality(
    data_sources: Dict[str, Dict[str, str]],
    news_view: Optional[dict],
    fundamental_view: Optional[dict],
    macro_view: Optional[dict],
    sector_view: Optional[dict] = None,
) -> str:
    failed_sources = []
    degraded_sources = []

    for dimension, label in [("news", "新闻"), ("fundamental", "基本面"), ("macro", "宏观"), ("sector", "板块")]:
        src = data_sources.get(dimension, {})
        if not src:
            view = {"news": news_view, "fundamental": fundamental_view, "macro": macro_view, "sector": sector_view}.get(dimension)
            if not view:
                failed_sources.append(label)
            continue
        if src.get("_fatal"):
            failed_sources.append(label)
            continue
        statuses = [v for k, v in src.items() if k != "_fatal"]
        errors = [v for v in statuses if v != "ok"]
        if len(errors) == len(statuses) and statuses:
            failed_sources.append(label)
        elif errors:
            degraded_sources.append(label)

    if len(failed_sources) >= 3:
        return (
            "【数据质量警告】多个数据维度获取失败，"
            "当前数据不完整。请大幅降低置信度（建议 <=0.3），优先选择 hold。"
        )
    parts = []
    if failed_sources:
        parts.append(f"{'、'.join(failed_sources)}数据不可用（获取失败）")
    if degraded_sources:
        parts.append(f"{'、'.join(degraded_sources)}数据部分获取失败")
    if parts:
        return f"【数据质量提示】{'；'.join(parts)}，请酌情降低置信度。"
    return ""


# --- 共享上下文构建 ---

def _build_shared_context(
    tech: dict, market: dict,
    news_view: dict, fundamental_view: dict, macro_view: Optional[dict],
    sector_view: Optional[dict] = None,
) -> dict:
    current_price = market.get("price", 0)

    tech_text = (
        f"规则引擎信号: {tech.get('signal', 'N/A')}\n"
        f"趋势: {tech.get('trend', 'N/A')} (长期: {tech.get('long_trend', 'N/A')})\n"
        f"趋势强度(ADX): {tech.get('adx', 'N/A')} ({tech.get('trend_strength', 'N/A')})\n"
        f"RSI: {tech.get('rsi', 'N/A')}\n"
        f"CCI: {tech.get('cci', 'N/A')}\n"
        f"Williams %R: {tech.get('willr', 'N/A')}\n"
        f"波动率: {tech.get('volatility', 'N/A')} ({tech.get('volatility_pct', 'N/A')}%)\n"
        f"成交量趋势: {tech.get('volume_trend', 'N/A')}\n"
        f"布林带突破: {tech.get('breakout', False)}\n"
        f"信号强度: {tech.get('strength_score', 'N/A')}"
    )

    # 原始均线/指标数值
    inds = tech.get("indicators", {})
    if inds:
        tech_text += (
            f"\n--- 原始指标数值 ---"
            f"\nSMA: 7={inds.get('sma_7','?')}, 20={inds.get('sma_20','?')}, 50={inds.get('sma_50','?')}, 200={inds.get('sma_200','?')}"
            f"\nEMA9: {inds.get('ema_9','?')}"
            f"\nMACD: {inds.get('macd','?')}, Signal: {inds.get('macd_signal','?')}, Hist: {inds.get('macd_hist','?')}"
            f"\nBB: Upper={inds.get('bb_upper','?')}, Mid={inds.get('bb_mid','?')}, Lower={inds.get('bb_lower','?')}"
            f"\nATR: {inds.get('atr','?')}"
        )

    # 附加高级技术信号
    ma_cross = tech.get("ma_crossover", {})
    if ma_cross and ma_cross.get("cross_type"):
        cross_label = "金叉" if ma_cross["cross_type"] == "golden_cross" else "死叉"
        tech_text += f"\nMA交叉: SMA20/SMA50 {cross_label} ({ma_cross.get('cross_days_ago', '?')}天前)"

    obv_div = tech.get("obv_divergence", {})
    if obv_div and obv_div.get("divergence"):
        tech_text += f"\nOBV背离: {obv_div['description']}"

    sr = tech.get("support_resistance", {})
    if sr:
        if sr.get("nearest_support"):
            tech_text += f"\n最近支撑位: ${sr['nearest_support']}"
        if sr.get("nearest_resistance"):
            tech_text += f"\n最近阻力位: ${sr['nearest_resistance']}"

    stoch = tech.get("stochastic", {})
    if stoch and stoch.get("signal") != "neutral":
        tech_text += f"\nKDJ信号: {stoch.get('description', stoch.get('signal', ''))}"

    # 新增信号
    rsi_div = tech.get("rsi_divergence", {})
    if rsi_div and rsi_div.get("divergence"):
        tech_text += f"\nRSI背离: {rsi_div['description']}"

    macd_hist = tech.get("macd_histogram", {})
    if macd_hist and macd_hist.get("trend") != "flat":
        tech_text += f"\nMACD柱状图: {macd_hist['description']}"

    vol_anom = tech.get("volume_anomaly", {})
    if vol_anom and vol_anom.get("anomaly"):
        tech_text += f"\n成交量异动: {vol_anom['description']} (连续放量{vol_anom.get('consecutive_high',0)}天)"

    consec = tech.get("consecutive_days", {})
    if consec and consec.get("description"):
        tech_text += f"\n连续走势: {consec['description']}"

    market_text = (
        f"当前价格: ${current_price}\n"
        f"日涨跌: {market.get('change_1d', 0)}%\n"
        f"成交量: {market.get('volume', 'N/A')}"
    )

    news_text = _format_news_for_prompt(news_view)
    political_text = _format_political_for_prompt(news_view)
    fundamental_text = _format_fundamental_for_prompt(fundamental_view)
    macro_text = _format_macro_for_prompt(macro_view)
    sector_text = _format_sector_for_prompt(sector_view)

    return {
        "current_time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "timeframe": tech.get("timeframe", "1d"),
        "tech_text": tech_text,
        "market_text": market_text,
        "news_text": news_text,
        "political_text": political_text,
        "fundamental_text": fundamental_text,
        "macro_text": macro_text,
        "sector_text": sector_text,
    }


def _format_news_for_prompt(news_view: dict) -> str:
    if not news_view:
        return "无新闻数据"
    lines = []
    sentiment = news_view.get("sentiment", 0.5)
    lines.append(f"新闻情绪评分: {sentiment:.3f}")
    lines.append("")
    top_news = news_view.get("top_news", [])
    for i, n in enumerate(top_news[:10]):
        if isinstance(n, dict):
            imp = n.get("importance", 1)
            tag = "重要" if imp >= 5 else "关注" if imp >= 3 else "一般"
            lines.append(f"{i+1}) [{n.get('source', 'News')}][{tag}] {n.get('title', '')}")
            if n.get("description"):
                lines.append(f"   {n['description'][:100]}")
        else:
            lines.append(f"{i+1}) {n}")
    return "\n".join(lines) if lines else "无新闻数据"


def _format_political_for_prompt(news_view: dict) -> str:
    trump = news_view.get("trump", {}) if news_view else {}
    if not trump:
        return "无政治动态数据"
    lines = []
    daily = trump.get("daily_summary", {})
    if daily and daily.get("items"):
        lines.append(f"[特朗普24小时] {daily.get('title', '')}")
        for item in daily["items"][:8]:
            lines.append(f"  {item}")
    speech = trump.get("latest_speech", {})
    if speech and speech.get("summary"):
        lines.append(f"[特朗普讲话] {speech['summary'][:200]}")
    treasury = trump.get("treasury_speech", {})
    if treasury and treasury.get("summary"):
        lines.append(f"[美国财长] {treasury.get('title', '财长讲话')}")
        lines.append(f"  摘要: {treasury['summary'][:200]}")
    signal = trump.get("signal", "")
    if signal:
        lines.append(f"政治信号: {signal}")
    return "\n".join(lines) if lines else "无政治动态数据"


def _format_fundamental_for_prompt(fundamental_view: dict) -> str:
    if not fundamental_view:
        return "无基本面数据"
    lines = []
    val = fundamental_view.get("valuation", {})
    if val:
        if val.get("pe_ratio") is not None:
            lines.append(f"PE(TTM): {val['pe_ratio']:.1f}")
        if val.get("forward_pe") is not None:
            lines.append(f"Forward PE: {val['forward_pe']:.1f}")
        if val.get("pb_ratio") is not None:
            lines.append(f"PB: {val['pb_ratio']:.2f}")
        if val.get("ps_ratio") is not None:
            lines.append(f"PS: {val['ps_ratio']:.2f}")
        if val.get("peg_ratio") is not None:
            lines.append(f"PEG: {val['peg_ratio']:.2f}")
        if val.get("ev_to_ebitda") is not None:
            lines.append(f"EV/EBITDA: {val['ev_to_ebitda']:.1f}")
        if val.get("ev_to_revenue") is not None:
            lines.append(f"EV/Revenue: {val['ev_to_revenue']:.1f}")
        if val.get("market_cap") is not None:
            mc = val["market_cap"]
            if mc >= 1e12:
                lines.append(f"市值: {mc/1e12:.2f}T")
            else:
                lines.append(f"市值: {mc/1e9:.1f}B")
        if val.get("dividend_yield") is not None:
            lines.append(f"股息率: {val['dividend_yield']*100:.2f}%")
        # 现金流与负债
        if val.get("free_cash_flow") is not None:
            fcf = val["free_cash_flow"]
            if abs(fcf) >= 1e9:
                lines.append(f"自由现金流: ${fcf/1e9:.1f}B")
            else:
                lines.append(f"自由现金流: ${fcf/1e6:.0f}M")
        if val.get("fcf_yield") is not None:
            lines.append(f"FCF收益率: {val['fcf_yield']:.1f}%")
        if val.get("debt_to_equity") is not None:
            lines.append(f"负债/权益比: {val['debt_to_equity']:.0f}%")
        if val.get("current_ratio") is not None:
            lines.append(f"流动比率: {val['current_ratio']:.2f}")
        if val.get("net_debt") is not None:
            nd = val["net_debt"]
            if abs(nd) >= 1e9:
                lines.append(f"净负债: ${nd/1e9:.1f}B")
            elif nd != 0:
                lines.append(f"净负债: ${nd/1e6:.0f}M")

    earn = fundamental_view.get("earnings", {})
    if earn:
        if earn.get("eps_ttm") is not None:
            lines.append(f"EPS(TTM): {earn['eps_ttm']:.2f}")
        if earn.get("revenue_growth") is not None:
            lines.append(f"营收增长: {earn['revenue_growth']*100:.1f}%")
        if earn.get("earnings_growth") is not None:
            lines.append(f"盈利增长: {earn['earnings_growth']*100:.1f}%")
        if earn.get("net_margin") is not None:
            lines.append(f"净利率: {earn['net_margin']*100:.1f}%")
        if earn.get("roe") is not None:
            lines.append(f"ROE: {earn['roe']*100:.1f}%")
        if earn.get("roa") is not None:
            lines.append(f"ROA: {earn['roa']*100:.1f}%")
        # EPS 趋势
        eps_trend = earn.get("eps_trend")
        if eps_trend:
            trend_label = {"improving": "连续改善", "declining": "连续下滑", "mixed": "波动"}.get(eps_trend, eps_trend)
            lines.append(f"季度EPS趋势: {trend_label}")
        quarterly = earn.get("quarterly_eps", [])
        if quarterly:
            q_parts = []
            for q in quarterly[:4]:
                eps = q.get("actual_eps")
                if eps is not None:
                    q_parts.append(f"{q.get('quarter', '?')}:{eps}")
            if q_parts:
                lines.append(f"近期季度EPS: {', '.join(q_parts)}")

    analyst = fundamental_view.get("analyst", {})
    if analyst:
        if analyst.get("consensus"):
            lines.append(f"分析师共识: {analyst['consensus']} (共{analyst.get('total_analysts', '?')}人)")
        if analyst.get("target_median") is not None:
            lines.append(
                f"目标价: ${analyst.get('target_low', '?')} ~ ${analyst.get('target_high', '?')} "
                f"(中位数 ${analyst['target_median']:.0f})"
            )

    # 财报日历
    ec = fundamental_view.get("earnings_calendar", {})
    if ec and ec.get("next_date"):
        days = ec.get("days_away")
        days_str = f" ({days}天后)" if days is not None else ""
        hour = ec.get("hour", "")
        hour_str = f", {hour}" if hour else ""
        lines.append(f"下次财报: {ec['next_date']}{days_str}{hour_str}")
        if ec.get("eps_estimate") is not None:
            lines.append(f"  预期EPS: ${ec['eps_estimate']}")
        if ec.get("revenue_estimate") is not None:
            rev = ec["revenue_estimate"]
            if rev and rev >= 1e9:
                lines.append(f"  预期营收: ${rev/1e9:.1f}B")
            elif rev:
                lines.append(f"  预期营收: ${rev/1e6:.0f}M")

    # 内部人交易
    insider = fundamental_view.get("insider_trading", {})
    if insider and (insider.get("recent_buys", 0) + insider.get("recent_sells", 0)) > 0:
        lines.append(f"内部人交易(近3月): 买入{insider['recent_buys']}笔, 卖出{insider['recent_sells']}笔 ({insider.get('net_sentiment', 'neutral')})")
        for t in insider.get("notable", [])[:3]:
            lines.append(f"  {t.get('name', '?')}: {t.get('action', '?')} {t.get('shares', 0)}股 ({t.get('date', '')})")

    summary = fundamental_view.get("fundamental_summary", "")
    if summary:
        lines.append(f"基本面摘要: {summary}")

    return "\n".join(lines) if lines else "无基本面数据"


def _format_macro_for_prompt(macro_view: Optional[dict]) -> str:
    if not macro_view:
        return "无宏观数据"
    lines = []
    for key, label in [("spy", "标普500"), ("qqq", "纳斯达克"), ("gld", "黄金"), ("tlt", "美债20Y"), ("uup", "美元"), ("vixy", "VIX恐慌"), ("tnx", "10Y国债收益率")]:
        q = macro_view.get(key)
        if q and q.get("price"):
            lines.append(f"{label}: {q['price']} ({q.get('change_pct', 0):+.2f}%) - {q.get('signal', '')}")
    events = macro_view.get("upcoming_events", [])
    if events:
        lines.append("")
        lines.append("近期经济事件:")
        for e in events[:5]:
            impact_tag = "高" if e.get("impact") == "High" else "中"
            days = e.get("days_away")
            days_str = f"({days}天后)" if days is not None else ""
            surprise = e.get("surprise")
            surprise_str = ""
            if surprise is not None:
                direction = "超预期" if surprise > 0 else "不及预期"
                surprise_str = f" [实际{direction} {abs(surprise):.1f}%]"
            lines.append(f"  [{impact_tag}] {e.get('event', '?')} {days_str}{surprise_str}")
            if e.get("forecast") or e.get("previous"):
                actual_str = f", 公布: {e['actual']}" if e.get("actual") and e["actual"] != "--" else ""
                lines.append(f"       预期: {e.get('forecast', '?')}, 前值: {e.get('previous', '?')}{actual_str}")
    bias = macro_view.get("macro_bias", "neutral")
    summary = macro_view.get("macro_summary", "")
    if summary:
        lines.append(f"\n宏观偏向: {bias}, {summary}")

    # 美联储动态
    fed = macro_view.get("fed", {})
    if fed:
        lines.append("")
        if fed.get("current_rate"):
            lines.append(f"美联储当前利率: {fed['current_rate']}%")
        minutes = fed.get("recent_minutes", [])
        if minutes:
            lines.append("美联储最新动态:")
            for m in minutes[:3]:
                lines.append(f"  [{m.get('date', '?')}] {m.get('title', '')}")
                if m.get("summary"):
                    lines.append(f"    {m['summary'][:200]}")

    return "\n".join(lines) if lines else "无宏观数据"


def _format_sector_for_prompt(sector_view: Optional[dict]) -> str:
    if not sector_view:
        return "无板块数据"
    lines = []

    sector = sector_view.get("sector")
    industry = sector_view.get("industry")
    if sector:
        lines.append(f"所属板块: {sector}")
    if industry:
        lines.append(f"所属行业: {industry}")

    etf = sector_view.get("sector_etf")
    perf = sector_view.get("sector_performance", {})
    if etf and perf:
        perf_parts = []
        for label in ["1d", "1w", "1m", "3m"]:
            val = perf.get(f"change_{label}")
            if val is not None:
                perf_parts.append(f"{label}: {val:+.1f}%")
        if perf_parts:
            lines.append(f"板块ETF({etf}): {', '.join(perf_parts)}")

    vs_spy = sector_view.get("sector_vs_spy")
    if vs_spy is not None:
        direction = "跑赢" if vs_spy > 0 else "跑输"
        lines.append(f"板块 vs 大盘(1月): {direction}{abs(vs_spy):.1f}%")

    rank = sector_view.get("sector_rank")
    total = sector_view.get("total_sectors")
    if rank is not None:
        lines.append(f"板块排名: 第{rank}/{total or 11}")

    # 个股 vs 板块相对强度
    stock_vs = sector_view.get("stock_vs_sector")
    if stock_vs is not None:
        direction = "跑赢" if stock_vs > 0 else "跑输"
        lines.append(f"个股 vs 板块(1月): {direction}{abs(stock_vs):.1f}%")

    # 板块轮动
    rotation = sector_view.get("rotation", {})
    if rotation and rotation.get("signal") != "mixed":
        lines.append(f"板块轮动: {rotation.get('description', '')}")

    peers = sector_view.get("industry_peers", [])
    if peers:
        lines.append("同行对比:")
        for p in peers[:5]:
            pe_str = f"PE={p['pe']:.1f}" if p.get("pe") else "PE=N/A"
            lines.append(f"  {p['symbol']}: {pe_str}, 1月涨跌={p.get('change_1m', 0):+.1f}%")

    summary = sector_view.get("sector_summary", "")
    if summary:
        lines.append(f"板块摘要: {summary}")

    return "\n".join(lines) if lines else "无板块数据"


# --- 场景识别 Prompt ---

_SCENE_PROMPT = ChatPromptTemplate.from_template("""你是一个美股分析场景识别专家。根据以下数据快照，判断当前最重要的分析场景，并给出分析重点指引。

股票: {symbol}
当前价格: {price} ({change_1d}%)
市值: {market_cap}
技术信号: {signal} | 趋势: {trend} | RSI: {rsi} | 波动率: {volatility}
成交量: {volume_info}
财报: {earnings_info}
基本面: {fundamental_brief}
板块: {sector_brief}
宏观: {macro_brief}
新闻情绪: {news_brief}

请判断当前属于以下哪种场景（可多选，通常 1-3 个），并输出分析重点指引。

场景类型：
- earnings_imminent: 财报临近（7天内）。3-7天为预热期，重点关注 EPS 预期合理性、分析师调整方向、内部人交易；≤3天为临近期，重点关注期权隐含波动、历史 beat 率、财报前股价是否已 price-in、风险提示应更强
- high_volatility: 高波动期（波动率 >3% 或日涨跌 >3%），重点关注支撑阻力、VIX、止损位
- trend_breakout: 趋势突破或反转信号（布林带突破、均线交叉），重点确认趋势有效性和成交量
- breakdown: 跌破关键支撑位或均线，重点关注下一支撑位、成交量放大是否确认、是否恐慌抛售
- overbought_extended: 连续上涨后超买（RSI>70），重点关注获利回吐风险、上方阻力位
- pump_dump_risk: 短期暴涨（日涨跌>10% 或近期涨幅异常）且成交量激增，疑似炒作/meme行情，重点关注回撤风险、是否有基本面支撑、散户情绪过热信号
- crash_recovery: 近期暴跌后（日跌>10% 或连续大跌），重点判断是恐慌超卖（抄底机会）还是基本面恶化（继续下跌），关注成交量萎缩、RSI超卖、机构是否接盘
- deep_value: 估值远低于行业均值（低 PE/PB），重点判断是真正低估还是"价值陷阱"（基本面恶化）
- overvalued: 估值远高于行业均值（高 PE/PB），重点判断高增长能否支撑高估值
- ipo_recent: 新股/次新股（上市不足 1 年），历史数据少，重点看行业前景、发行估值、锁定期解禁
- large_cap_stable: 大盘蓝筹股横盘震荡，重点看股息率、宏观环境、长期趋势
- small_cap_growth: 小市值成长股，重点看营收增长速度、现金流烧钱率、行业空间
- macro_event: 重大宏观事件临近（CPI/非农/Fed 决议 2 天内），重点评估事件对个股的影响路径
- sector_rotation: 板块轮动明显（板块排名大幅变化），重点评估资金流向和相对强弱
- insider_signal: 内部人交易异常（大量买入或卖出），重点关注信号含义和历史准确率
- normal: 以上场景均不明显，均衡分析各维度

请严格输出 JSON，不要添加其他内容：
{{
  "scenes": ["场景1", "场景2"],
  "primary_scene": "最主要的场景",
  "focus_guidance": "用 2-3 句话说明当前分析应该重点关注什么、次要关注什么、可以忽略什么",
  "key_question": "当前最核心的一个问题是什么"
}}""")


def _build_scene_snapshot(state: dict) -> dict:
    """从 state 中提取场景识别所需的紧凑数据"""
    market = state.get("market_summary", {})
    tech = state.get("tech_summary", {})
    fundamental = state.get("fundamental_view", {})
    macro = state.get("macro_view") or {}
    sector = state.get("sector_view") or {}
    news = state.get("news_view") or {}

    # 财报信息
    ec = fundamental.get("earnings_calendar", {})
    if ec and ec.get("next_date"):
        days = ec.get("days_away")
        eps_est = ec.get("eps_estimate")
        earnings_info = f"下次财报: {ec['next_date']}"
        if days is not None:
            earnings_info += f" ({days}天后)"
        if eps_est is not None:
            earnings_info += f", 预期EPS: ${eps_est}"
    else:
        earnings_info = "无近期财报"

    # 基本面简要
    val = fundamental.get("valuation", {})
    earn = fundamental.get("earnings", {})
    insider = fundamental.get("insider_trading", {})
    parts = []
    if val.get("pe_ratio") is not None:
        parts.append(f"PE={val['pe_ratio']:.1f}")
    if val.get("forward_pe") is not None:
        parts.append(f"FwdPE={val['forward_pe']:.1f}")
    if earn.get("earnings_growth") is not None:
        parts.append(f"盈利增长={earn['earnings_growth']*100:.0f}%")
    if insider:
        buys = insider.get("recent_buys", 0)
        sells = insider.get("recent_sells", 0)
        if buys + sells > 0:
            parts.append(f"内部人买{buys}/卖{sells}")
    fundamental_brief = ", ".join(parts) if parts else "无"

    # 板块简要
    sector_parts = []
    if sector.get("sector"):
        sector_parts.append(sector["sector"])
    vs_spy = sector.get("sector_vs_spy")
    if vs_spy is not None:
        direction = "跑赢" if vs_spy > 0 else "跑输"
        sector_parts.append(f"vs大盘{direction}{abs(vs_spy):.1f}%")
    rank = sector.get("sector_rank")
    if rank is not None:
        sector_parts.append(f"排名#{rank}")
    sector_brief = ", ".join(sector_parts) if sector_parts else "无"

    # 宏观简要
    macro_brief = macro.get("macro_summary", "无") if macro else "无"
    # 截断
    if len(macro_brief) > 100:
        macro_brief = macro_brief[:100] + "..."

    # 新闻简要
    sentiment = news.get("sentiment", 0.5) if news else 0.5
    top_news = news.get("top_news", [])
    important = [n for n in top_news if isinstance(n, dict) and n.get("importance", 0) >= 5]
    news_brief = f"情绪={sentiment:.2f}"
    if important:
        news_brief += f", 重要新闻{len(important)}条"

    # 市值
    mc = val.get("market_cap")
    if mc and mc >= 1e12:
        market_cap = f"{mc/1e12:.2f}T"
    elif mc and mc >= 1e9:
        market_cap = f"{mc/1e9:.1f}B"
    elif mc:
        market_cap = f"{mc/1e6:.0f}M"
    else:
        market_cap = "未知"

    # 成交量信息
    volume = market.get("volume")
    vol_trend = tech.get("volume_trend", "")
    if volume:
        if volume >= 1e8:
            volume_info = f"{volume/1e6:.0f}M ({vol_trend})" if vol_trend else f"{volume/1e6:.0f}M"
        else:
            volume_info = f"{volume/1e3:.0f}K ({vol_trend})" if vol_trend else f"{volume/1e3:.0f}K"
    else:
        volume_info = "无"

    return {
        "symbol": tech.get("symbol", state.get("symbol", "?")),
        "price": market.get("price", 0),
        "change_1d": market.get("change_1d", 0),
        "market_cap": market_cap,
        "signal": tech.get("signal", "N/A"),
        "trend": tech.get("trend", "N/A"),
        "rsi": tech.get("rsi", "N/A"),
        "volatility": f"{tech.get('volatility', 'N/A')} ({tech.get('volatility_pct', 'N/A')}%)",
        "volume_info": volume_info,
        "earnings_info": earnings_info,
        "fundamental_brief": fundamental_brief,
        "sector_brief": sector_brief,
        "macro_brief": macro_brief,
        "news_brief": news_brief,
    }


def _run_scene_recognition(state: dict, callback=None) -> tuple:
    """调用 LLM 识别当前场景，返回 (focus_guidance 文本, primary_scene)"""
    if callback:
        callback("scene", "running")

    snapshot = _build_scene_snapshot(state)
    llm = _create_llm()

    try:
        chain = _SCENE_PROMPT | llm
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(lambda: chain.invoke(snapshot))
            response = future.result(timeout=60)

        result = _parse_llm_json(response.content.strip())

        scenes = result.get("scenes", ["normal"])
        primary = result.get("primary_scene", "normal")
        guidance = result.get("focus_guidance", "")
        key_q = result.get("key_question", "")

        scene_text = (
            f"【场景识别】{primary}\n"
            f"分析重点: {guidance}\n"
            f"核心问题: {key_q}"
        )

        logger.info(f"[SceneRecognition] scenes={scenes}, primary={primary}")

        if callback:
            callback("scene", "done", primary, scene_text)

        return scene_text, primary

    except Exception as e:
        logger.warning(f"[SceneRecognition] failed: {e}, using default")
        if callback:
            callback("scene", "done", "normal", "场景识别失败，使用均衡分析")
        return "", "normal"


# --- 场景分组 + 动态规则注入 ---

_SCENE_TO_GROUP = {
    "earnings_imminent": "earnings",
    "high_volatility": "volatility",
    "pump_dump_risk": "volatility",
    "crash_recovery": "volatility",
    "breakdown": "volatility",
    "deep_value": "valuation",
    "overvalued": "valuation",
    "overbought_extended": "valuation",
    "ipo_recent": "special",
    "small_cap_growth": "special",
    "insider_signal": "special",
    "trend_breakout": "default",
    "large_cap_stable": "default",
    "macro_event": "default",
    "sector_rotation": "default",
    "normal": "default",
}

_GROUP_RULES = {
    "earnings": (
        "【场景专属规则 — 财报临近】\n"
        "分析权重分配：财报预期(35%) > 基本面(25%) > 技术面(20%) > 宏观+板块(10%) > 新闻(10%)\n"
        "重点分析维度：\n"
        "- EPS 预期是否合理（对比历史 beat 率、同行表现）\n"
        "- 内部人交易信号（财报前大量卖出是强烈警告）\n"
        "- 分析师预期一致性（一致看多时反而要警惕预期过高）\n"
        "- 财报前股价走势（是否已 price-in 好消息）\n"
        "- 若≤3天：风险权重上调，重点关注期权隐含波动和历史 beat 率，置信度应更保守\n"
        "弱化维度：宏观环境、政治动态（除非直接影响该公司）\n"
        "特殊要求：必须评估\"财报 beat/miss 后的可能走势\"作为论据之一"
    ),
    "volatility": (
        "【场景专属规则 — 高波动/异动】\n"
        "分析权重分配：技术面(35%) > 成交量+资金流(25%) > 基本面(20%) > 新闻催化(15%) > 宏观(5%)\n"
        "重点分析维度：\n"
        "- 支撑位和阻力位（当前价格距离关键位的百分比）\n"
        "- 成交量是否确认趋势（放量突破 vs 缩量反弹）\n"
        "- VIX 和市场恐慌情绪\n"
        "- 是否有基本面支撑异动（有则可能持续，无则大概率回撤）\n"
        "- 止损位建议\n"
        "弱化维度：长期估值、板块轮动\n"
        "特殊要求：必须给出\"如果判断错误的最大回撤幅度\"作为风险评估"
    ),
    "valuation": (
        "【场景专属规则 — 估值驱动】\n"
        "分析权重分配：基本面估值(35%) > 盈利增长(25%) > 同行对比(15%) > 技术面(15%) > 宏观(10%)\n"
        "重点分析维度：\n"
        "- PE/PB/PS 与行业均值和历史均值的对比\n"
        "- 盈利增长能否支撑当前估值（PEG 是否合理）\n"
        "- 自由现金流收益率 vs 无风险利率\n"
        "- 同行估值对比（是个股问题还是行业普遍）\n"
        "- 是否存在\"价值陷阱\"或\"成长陷阱\"信号\n"
        "弱化维度：短期技术信号、政治动态\n"
        "特殊要求：必须明确回答\"当前估值是否合理\"并给出理由"
    ),
    "special": (
        "【场景专属规则 — 特殊情况】\n"
        "分析权重分配：根据具体场景动态调整\n"
        "- 新股/次新股：行业前景(30%) > 发行估值(25%) > 资金面(20%) > 技术面(15%) > 宏观(10%)\n"
        "- 小市值成长股：营收增长(30%) > 现金流(20%) > 行业空间(20%) > 技术面(15%) > 竞争格局(15%)\n"
        "- 内部人异动：内部人交易详情(30%) > 基本面(25%) > 技术面(20%) > 新闻(15%) > 宏观(10%)\n"
        "特殊要求：必须指出该类型股票最常见的风险模式"
    ),
    "default": (
        "【场景专属规则 — 均衡分析】\n"
        "分析权重分配：技术面(20%) ≈ 基本面(20%) ≈ 宏观(15%) ≈ 新闻(15%) ≈ 板块(15%) ≈ 政治(15%)\n"
        "各维度均衡分析，不特别偏重某一维度。\n"
        "重点关注多个维度是否指向同一方向（一致性越高，置信度越高）。"
    ),
}


def _get_scene_rules(primary_scene: str) -> str:
    """根据主场景查找对应的分组规则"""
    group = _SCENE_TO_GROUP.get(primary_scene, "default")
    return _GROUP_RULES.get(group, _GROUP_RULES["default"])


# --- Bull / Bear 辩论 Prompts ---

_BULL_PROMPT = ChatPromptTemplate.from_template("""你是美股多头交易员。从数据中找出支持买入的理由。

时间：{current_time} | 周期：{timeframe}
{scene_guidance}
{scene_rules}

【技术面】
{tech_text}

【市场】{market_text}

【新闻】{news_text}

【政治】{political_text}

【基本面】{fundamental_text}

【宏观】{macro_text}

【板块】{sector_text}
{quality_note}
规则：站在做多立场，给出3-5个最强论据，评估强度，给出置信度。

输出JSON（简洁）：
{{
  "position": "bull",
  "arguments": [{{"dimension": "维度", "point": "论据", "strength": "strong/moderate/weak", "data": "数据"}}],
  "biggest_risk": "最大风险",
  "confidence": 0.0到1.0,
  "suggested_action": "buy/hold"
}}""")

_BEAR_PROMPT = ChatPromptTemplate.from_template("""你是美股空头交易员。从数据中找出支持卖出或观望的理由。

时间：{current_time} | 周期：{timeframe}
{scene_guidance}
{scene_rules}

【技术面】
{tech_text}

【市场】{market_text}

【新闻】{news_text}

【政治】{political_text}

【基本面】{fundamental_text}

【宏观】{macro_text}

【板块】{sector_text}
{quality_note}
规则：站在做空立场，给出3-5个最强论据，评估强度，给出置信度。

输出JSON（简洁）：
{{
  "position": "bear",
  "arguments": [{{"dimension": "维度", "point": "论据", "strength": "strong/moderate/weak", "data": "数据"}}],
  "biggest_risk": "最大风险",
  "confidence": 0.0到1.0,
  "suggested_action": "sell/hold"
}}""")

_BULL_REBUTTAL_PROMPT = ChatPromptTemplate.from_template("""多头交易员反驳环节。

{scene_guidance}

【你的R1】{own_r1_text}

【空头R1】{opponent_r1_text}
{quality_note}
反驳对方最强2-3个论据，承认自己弱点，给修正置信度。

输出JSON：
{{
  "rebuttals": [{{"target": "对方论据", "rebuttal": "反驳", "effectiveness": "strong/moderate/weak"}}],
  "concessions": ["弱点"],
  "revised_confidence": 0.0到1.0,
  "revised_action": "buy/hold",
  "confidence_change_reason": "原因"
}}""")

_BEAR_REBUTTAL_PROMPT = ChatPromptTemplate.from_template("""空头交易员反驳环节。

{scene_guidance}

【你的R1】{own_r1_text}

【多头R1】{opponent_r1_text}
{quality_note}
反驳对方最强2-3个论据，承认自己弱点，给修正置信度。

输出JSON：
{{
  "rebuttals": [{{"target": "对方论据", "rebuttal": "反驳", "effectiveness": "strong/moderate/weak"}}],
  "concessions": ["弱点"],
  "revised_confidence": 0.0到1.0,
  "revised_action": "sell/hold",
  "confidence_change_reason": "原因"
}}""")


# --- 辩论辅助函数 ---

def _fill_case_defaults(case: dict, position: str) -> dict:
    case.setdefault("position", position)
    case.setdefault("arguments", [])
    case.setdefault("biggest_risk", "")
    case.setdefault("confidence", 0.5)
    case.setdefault("suggested_action", "hold")
    return case


def _fill_rebuttal_defaults(r2: dict) -> dict:
    r2.setdefault("rebuttals", [])
    r2.setdefault("concessions", [])
    r2.setdefault("new_arguments", [])
    r2.setdefault("revised_confidence", 0.5)
    r2.setdefault("revised_action", "hold")
    r2.setdefault("confidence_change_reason", "")
    return r2


def _assemble_case(r1: dict, r2: dict, r1_prompt: str, r1_response: str,
                   r2_prompt: str, r2_response: str, position: str) -> dict:
    return {
        "position": position,
        "round1": {
            "arguments": r1.get("arguments", []),
            "biggest_risk": r1.get("biggest_risk", ""),
            "confidence": r1.get("confidence", 0.5),
            "suggested_action": r1.get("suggested_action", "hold"),
            "_prompt": r1_prompt,
            "_response": r1_response,
        },
        "round2": {
            "rebuttals": r2.get("rebuttals", []),
            "concessions": r2.get("concessions", []),
            "new_arguments": r2.get("new_arguments", []),
            "revised_confidence": r2.get("revised_confidence", 0.5),
            "revised_action": r2.get("revised_action", "hold"),
            "confidence_change_reason": r2.get("confidence_change_reason", ""),
            "_prompt": r2_prompt,
            "_response": r2_response,
        },
        "arguments": r1.get("arguments", []),
        "biggest_risk": r1.get("biggest_risk", ""),
        "confidence": r2.get("revised_confidence", 0.5),
        "suggested_action": r2.get("revised_action", "hold"),
        "_prompt": r2_prompt,
        "_response": r2_response,
    }


def _format_r1_for_rebuttal(case: dict) -> str:
    lines = []
    lines.append(f"立场: {case.get('position', '?')}")
    lines.append(f"建议操作: {case.get('suggested_action', '?')}")
    lines.append(f"置信度: {case.get('confidence', '?')}")
    lines.append("")
    for i, arg in enumerate(case.get("arguments", []), 1):
        lines.append(
            f"{i}. [{arg.get('strength', '?')}][{arg.get('dimension', '?')}] "
            f"{arg.get('point', '')}"
        )
        if arg.get("data"):
            lines.append(f"   数据: {arg['data']}")
    lines.append(f"\n最大风险: {case.get('biggest_risk', '未说明')}")
    return "\n".join(lines)


def _format_full_debate_for_judge(case: dict) -> str:
    lines = []
    r1 = case.get("round1", {})
    r2 = case.get("round2", {})
    lines.append(f"=== 第一轮立论 ===")
    lines.append(f"立场: {case.get('position', '?')}")
    lines.append(f"置信度: {r1.get('confidence', '?')}")
    lines.append(f"建议操作: {r1.get('suggested_action', '?')}")
    lines.append("")
    for i, arg in enumerate(r1.get("arguments", []), 1):
        lines.append(
            f"{i}. [{arg.get('strength', '?')}][{arg.get('dimension', '?')}] "
            f"{arg.get('point', '')}"
        )
        if arg.get("data"):
            lines.append(f"   数据: {arg['data']}")
    lines.append(f"最大风险: {r1.get('biggest_risk', '未说明')}")
    lines.append("")
    lines.append(f"=== 第二轮反驳 ===")
    lines.append(f"修正置信度: {r2.get('revised_confidence', '?')} (原: {r1.get('confidence', '?')})")
    lines.append(f"修正操作: {r2.get('revised_action', '?')}")
    lines.append(f"变化原因: {r2.get('confidence_change_reason', '未说明')}")
    lines.append("")
    rebuttals = r2.get("rebuttals", [])
    if rebuttals:
        lines.append("反驳:")
        for i, rb in enumerate(rebuttals, 1):
            lines.append(
                f"  {i}. [{rb.get('effectiveness', '?')}] 针对「{rb.get('target', '?')}」: "
                f"{rb.get('rebuttal', '')}"
            )
    concessions = r2.get("concessions", [])
    if concessions:
        lines.append("承认的弱点:")
        for c in concessions:
            lines.append(f"  - {c}")
    new_args = r2.get("new_arguments", [])
    if new_args:
        lines.append("补充论据:")
        for i, arg in enumerate(new_args, 1):
            lines.append(
                f"  {i}. [{arg.get('strength', '?')}][{arg.get('dimension', '?')}] "
                f"{arg.get('point', '')}"
            )
    return "\n".join(lines)


def _format_case_detail(case: dict, label: str) -> str:
    """格式化 R1 立论的完整详情"""
    lines = [f"{label}立场 | 建议: {case.get('suggested_action', '?').upper()} | 置信度: {case.get('confidence', '?')}"]
    lines.append("")
    for i, arg in enumerate(case.get("arguments", []), 1):
        strength = arg.get("strength", "?")
        dim = arg.get("dimension", "?")
        lines.append(f"{i}. [{strength}][{dim}] {arg.get('point', '')}")
        if arg.get("data"):
            lines.append(f"   数据: {arg['data']}")
    lines.append(f"\n最大风险: {case.get('biggest_risk', '未说明')}")
    return "\n".join(lines)


def _format_rebuttal_detail(r2: dict, label: str) -> str:
    """格式化 R2 反驳的完整详情"""
    lines = [f"{label}反驳 | 修正操作: {r2.get('revised_action', '?').upper()} | 修正置信度: {r2.get('revised_confidence', '?')}"]
    if r2.get("confidence_change_reason"):
        lines.append(f"变化原因: {r2['confidence_change_reason']}")
    lines.append("")
    rebuttals = r2.get("rebuttals", [])
    if rebuttals:
        lines.append("反驳:")
        for i, rb in enumerate(rebuttals, 1):
            lines.append(f"  {i}. [{rb.get('effectiveness', '?')}] 针对「{rb.get('target', '?')}」")
            lines.append(f"     {rb.get('rebuttal', '')}")
    concessions = r2.get("concessions", [])
    if concessions:
        lines.append("\n承认的弱点:")
        for c in concessions:
            lines.append(f"  - {c}")
    new_args = r2.get("new_arguments", [])
    if new_args:
        lines.append("\n补充论据:")
        for i, arg in enumerate(new_args, 1):
            lines.append(f"  {i}. [{arg.get('strength', '?')}][{arg.get('dimension', '?')}] {arg.get('point', '')}")
    return "\n".join(lines)


def _format_judge_detail(result: dict) -> str:
    """格式化裁判裁决的完整详情"""
    lines = []
    lines.append(f"裁决: {result.get('action', '?').upper()} | 胜方: {result.get('winner', '?')} | 置信度: {result.get('confidence', '?')} | 风险: {result.get('risk_level', '?')}")
    if result.get("narrative"):
        lines.append(f"\n{result['narrative']}")
    if result.get("reasoning"):
        lines.append(f"\n{result['reasoning']}")
    verdict = result.get("verdict") or {}
    if verdict.get("key_factor"):
        lines.append(f"\n决定性因素: {verdict['key_factor']}")
    if verdict.get("bull_highlights"):
        lines.append("\n采纳的多头论据:")
        for h in verdict["bull_highlights"]:
            lines.append(f"  + {h}")
    if verdict.get("bear_highlights"):
        lines.append("采纳的空头论据:")
        for h in verdict["bear_highlights"]:
            lines.append(f"  - {h}")
    if verdict.get("rebuttals"):
        lines.append("\n被反驳的论据:")
        for r in verdict["rebuttals"]:
            lines.append(f"  x {r}")
    if verdict.get("cross_exam_summary"):
        lines.append(f"\n交叉反驳总结: {verdict['cross_exam_summary']}")
    return "\n".join(lines)


def _run_debate(context: dict, callback=None) -> tuple:
    """两轮对抗辩论：R1 并行立论 -> R2 并行反驳"""
    llm = _create_llm()

    # Round 1
    if callback:
        callback("bull_r1", "running")
        callback("bear_r1", "running")
    bull_r1_prompt_text = _BULL_PROMPT.format(**context)
    bear_r1_prompt_text = _BEAR_PROMPT.format(**context)
    bull_chain = _BULL_PROMPT | llm
    bear_chain = _BEAR_PROMPT | llm

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        bull_future = executor.submit(lambda: bull_chain.invoke(context))
        bear_future = executor.submit(lambda: bear_chain.invoke(context))
        bull_r1_resp = bull_future.result(timeout=180)
        bear_r1_resp = bear_future.result(timeout=180)

    bull_r1 = _fill_case_defaults(_parse_llm_json(bull_r1_resp.content.strip()), "bull")
    bear_r1 = _fill_case_defaults(_parse_llm_json(bear_r1_resp.content.strip()), "bear")

    if callback:
        bull_r1_detail = _format_case_detail(bull_r1, "多头")
        bear_r1_detail = _format_case_detail(bear_r1, "空头")
        callback("bull_r1", "done",
                 f"{bull_r1.get('suggested_action','?').upper()} 置信度 {bull_r1.get('confidence','?')}",
                 bull_r1_detail)
        callback("bear_r1", "done",
                 f"{bear_r1.get('suggested_action','?').upper()} 置信度 {bear_r1.get('confidence','?')}",
                 bear_r1_detail)

    logger.info(
        f"[Debate R1] Bull: {bull_r1.get('suggested_action')} conf={bull_r1.get('confidence')}, "
        f"Bear: {bear_r1.get('suggested_action')} conf={bear_r1.get('confidence')}"
    )

    # Round 2
    bull_r1_text = _format_r1_for_rebuttal(bull_r1)
    bear_r1_text = _format_r1_for_rebuttal(bear_r1)

    r2_base = {
        "quality_note": context.get("quality_note", ""),
        "scene_guidance": context.get("scene_guidance", ""),
    }

    bull_r2_ctx = {**r2_base, "own_r1_text": bull_r1_text, "opponent_r1_text": bear_r1_text}
    bear_r2_ctx = {**r2_base, "own_r1_text": bear_r1_text, "opponent_r1_text": bull_r1_text}

    if callback:
        callback("bull_r2", "running")
        callback("bear_r2", "running")
    bull_r2_prompt_text = _BULL_REBUTTAL_PROMPT.format(**bull_r2_ctx)
    bear_r2_prompt_text = _BEAR_REBUTTAL_PROMPT.format(**bear_r2_ctx)
    bull_r2_chain = _BULL_REBUTTAL_PROMPT | llm
    bear_r2_chain = _BEAR_REBUTTAL_PROMPT | llm

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        bull_r2_future = executor.submit(lambda: bull_r2_chain.invoke(bull_r2_ctx))
        bear_r2_future = executor.submit(lambda: bear_r2_chain.invoke(bear_r2_ctx))
        try:
            bull_r2_resp = bull_r2_future.result(timeout=120)
        except Exception as e:
            logger.warning(f"[Debate R2] Bull rebuttal failed: {e}, skipping")
            bull_r2_resp = None
        try:
            bear_r2_resp = bear_r2_future.result(timeout=120)
        except Exception as e:
            logger.warning(f"[Debate R2] Bear rebuttal failed: {e}, skipping")
            bear_r2_resp = None

    bull_r2 = _fill_rebuttal_defaults(
        _parse_llm_json(bull_r2_resp.content.strip()) if bull_r2_resp else {}
    )
    bear_r2 = _fill_rebuttal_defaults(
        _parse_llm_json(bear_r2_resp.content.strip()) if bear_r2_resp else {}
    )
    # R2 失败时沿用 R1 置信度
    if not bull_r2_resp:
        bull_r2["revised_confidence"] = bull_r1.get("confidence", 0.5)
        bull_r2["revised_action"] = bull_r1.get("suggested_action", "hold")
    if not bear_r2_resp:
        bear_r2["revised_confidence"] = bear_r1.get("confidence", 0.5)
        bear_r2["revised_action"] = bear_r1.get("suggested_action", "hold")

    if callback:
        bull_r2_detail = _format_rebuttal_detail(bull_r2, "多头")
        bear_r2_detail = _format_rebuttal_detail(bear_r2, "空头")
        callback("bull_r2", "done",
                 f"修正置信度 {bull_r2.get('revised_confidence','?')}",
                 bull_r2_detail)
        callback("bear_r2", "done",
                 f"修正置信度 {bear_r2.get('revised_confidence','?')}",
                 bear_r2_detail)

    logger.info(
        f"[Debate R2] Bull: conf {bull_r1.get('confidence')} -> {bull_r2.get('revised_confidence')}, "
        f"Bear: conf {bear_r1.get('confidence')} -> {bear_r2.get('revised_confidence')}"
    )

    bull_case = _assemble_case(
        bull_r1, bull_r2, bull_r1_prompt_text, bull_r1_resp.content.strip(),
        bull_r2_prompt_text, bull_r2_resp.content.strip() if bull_r2_resp else "", "bull",
    )
    bear_case = _assemble_case(
        bear_r1, bear_r2, bear_r1_prompt_text, bear_r1_resp.content.strip(),
        bear_r2_prompt_text, bear_r2_resp.content.strip() if bear_r2_resp else "", "bear",
    )
    return bull_case, bear_case


# --- Judge 裁决 ---

_JUDGE_PROMPT = ChatPromptTemplate.from_template("""你是一个中立的美股交易裁判。你刚听完多头和空头辩手的两轮辩论。

当前时间：{current_time}
{scene_guidance}
{scene_rules}

【市场快照】
{market_text}

【技术面关键指标】
{tech_text}

【多头辩手论证】
{bull_text}

【空头辩手论证】
{bear_text}
{quality_note}
你的任务：
1. 重点关注"幸存论据"：经过交叉反驳后仍然成立的论据，权重最高
2. 关注双方 concessions：主动承认的弱点是真实风险
3. R1->R2 置信度大幅降低说明该方论证不扎实
4. 你必须做出方向性判断（buy 或 sell），只有数据严重缺失或多空置信度都低于 0.4 时才 hold
5. 你是交易员不是学者，交易员的价值在于做决策

评判标准：
- 幸存论据 > 未被反驳的论据 > 被有效反驳的论据
- 硬数据 > 主观判断，strong > moderate > weak
- 多维度一致 > 单一维度强信号

请严格输出 JSON：
{{
  "winner": "bull 或 bear",
  "action": "buy 或 sell 或 hold",
  "confidence": 0.0到1.0,
  "risk_level": "low/medium/high",
  "sentiment": "bullish/bearish/neutral",
  "narrative": "一句话裁决理由",
  "reasoning": "独立决策理由（2-3段）：关键信号、结论逻辑、主要风险",
  "verdict": {{
    "bull_score": 0到100,
    "bear_score": 0到100,
    "key_factor": "决定性因素",
    "bull_highlights": ["采纳的多头论据"],
    "bear_highlights": ["采纳的空头论据"],
    "cross_exam_summary": "交叉反驳总结"
  }}
}}""")


def _run_judge(bull_case: dict, bear_case: dict, context: dict, callback=None) -> dict:
    if callback:
        callback("judge", "running")
    llm = _create_llm()

    if bull_case.get("round1"):
        bull_text = _format_full_debate_for_judge(bull_case)
        bear_text = _format_full_debate_for_judge(bear_case)
    else:
        bull_text = _format_case_for_judge(bull_case)
        bear_text = _format_case_for_judge(bear_case)

    judge_context = {
        "current_time": context["current_time"],
        "tech_text": context["tech_text"],
        "market_text": context["market_text"],
        "quality_note": context.get("quality_note", ""),
        "scene_guidance": context.get("scene_guidance", ""),
        "scene_rules": context.get("scene_rules", ""),
        "bull_text": bull_text,
        "bear_text": bear_text,
    }

    judge_prompt_text = _JUDGE_PROMPT.format(**judge_context)
    chain = _JUDGE_PROMPT | llm

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(lambda: chain.invoke(judge_context))
        response = future.result(timeout=180)
    content = response.content.strip()

    result = _parse_llm_json(content)

    result.setdefault("winner", "bear")
    result.setdefault("action", "hold")
    result.setdefault("confidence", 0.5)
    result.setdefault("risk_level", "high")
    result.setdefault("sentiment", "neutral")
    result.setdefault("narrative", "")
    result.setdefault("verdict", {})

    if result["sentiment"] not in ("bullish", "bearish", "neutral"):
        result["sentiment"] = "neutral"
    if result["risk_level"] not in ("low", "medium", "high"):
        result["risk_level"] = "high"
    if result["action"] not in ("buy", "sell", "hold"):
        result["action"] = "hold"

    result["_prompt"] = judge_prompt_text
    result["_response"] = content
    result["_model"] = os.getenv("LLM_MODEL", "glm-4")

    if callback:
        judge_detail = _format_judge_detail(result)
        callback("judge", "done", None, judge_detail)

    return result


def _format_case_for_judge(case: dict) -> str:
    lines = []
    lines.append(f"立场: {case.get('position', '?')}")
    lines.append(f"建议操作: {case.get('suggested_action', '?')}")
    lines.append("")
    for i, arg in enumerate(case.get("arguments", []), 1):
        lines.append(
            f"{i}. [{arg.get('strength', '?')}][{arg.get('dimension', '?')}] "
            f"{arg.get('point', '')}"
        )
        if arg.get("data"):
            lines.append(f"   数据: {arg['data']}")
    lines.append(f"\n最大风险: {case.get('biggest_risk', '未说明')}")
    return "\n".join(lines)


# --- 工具函数 ---

def _create_llm() -> ChatOpenAI:
    return ChatOpenAI(
        model=os.getenv("LLM_MODEL", "deepseek-ai/deepseek-v3.2"),
        api_key=os.getenv("LLM_API_KEY"),
        base_url=os.getenv("LLM_API_BASE", "https://integrate.api.nvidia.com/v1"),
        temperature=0.3,
        max_tokens=8192,
        max_retries=2,
        request_timeout=180.0,
    )


def _parse_llm_json(content: str) -> dict:
    # 清理 markdown 代码块
    cleaned = content.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        # 跳过第一行的 ```json 或 ```
        start = 0
        for i, line in enumerate(lines):
            if line.startswith("```"):
                start = i + 1
                break
        # 去掉最后一行的 ```
        end = len(lines)
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip() == "```":
                end = i
                break
        cleaned = "\n".join(lines[start:end]).strip()

    # 尝试直接解析
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # 尝试找最完整的 JSON 对象（处理截断情况）
    # 从第一个 { 开始，尝试找到平衡的 } 位置
    start_idx = cleaned.find("{")
    if start_idx == -1:
        logger.error(f"Failed to parse LLM JSON (no brace found): {cleaned[:200]}")
        return {}

    # 从后往前找最后一个可能的结束 }
    # 通过括号匹配找到最长的有效 JSON 前缀
    best_result = None
    search_text = cleaned[start_idx:]

    for end_idx in range(len(search_text), 0, -1):
        candidate = search_text[:end_idx]
        # 检查末字符是否是 }
        if not candidate.rstrip().endswith("}"):
            continue
        try:
            result = json.loads(candidate)
            best_result = result
            break
        except json.JSONDecodeError:
            continue

    if best_result is not None:
        logger.warning(f"LLM JSON was truncated, recovered partial parse with {len(best_result)} keys")
        return best_result

    logger.error(f"Failed to parse LLM JSON: {cleaned[:200]}")
    return {}
