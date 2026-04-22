from agent.services.global_linkage import get_market_drivers, analyze_linkage
from agent.services.tavily_service import TavilyService
from agent.services.cls_service import CLSService

def screener_node(state):
    print("\n[Step 1: 全球扫描] 正在复盘美股隔夜驱动力...")
    drivers, macro_map = get_market_drivers()
    m_context, opps = analyze_linkage(drivers, macro_map)
    
    tavily = TavilyService()
    cls = CLSService()
    
    full_intelligence = ""
    target_symbol = "2800.HK" 
    
    if opps:
        top_lead = opps[0]
        print(f"🔥 发现强力联动源: {top_lead['us_leader']} ({top_lead['sector']})")
        
        # 调用 Tavily 进行逻辑深度破译
        search_query = f"{top_lead['us_leader']} 昨晚波动原因及对 A股/港股 {top_lead['sector']} 龙头的映射逻辑"
        intelligence = tavily.get_ashear_mapping(search_query)
        
        full_intelligence = f"【美股领涨逻辑破译】\n{intelligence}\n"
        target_symbol = top_lead['local_targets']['hk']['etf']
    else:
        full_intelligence = "昨晚美股板块效应平淡，转向 A 股原生逻辑扫描。\n"

    print("[Step 2: 舆情验证] 正在扫描财联社高价值情报...")
    telegraphs = cls.fetch_telegraphs(30)
    cls_report = cls.get_quality_report(telegraphs)
    
    us_spy = drivers.get('SPY', {}).get('change', 0)
    
    return {
        "us_market_report": f"美股大盘变动: {us_spy}%\n{m_context}",
        "linkage_leads": opps,
        "market_report": full_intelligence + "\n" + cls_report,
        "symbol": target_symbol,
        "current_sector": opps[0]['sector'] if opps else "常规轮动"
    }

if __name__ == "__main__":
    res = screener_node({"messages": []})
    print("\n" + "="*50)
    print("🚀 预处理完成，生成的情报汇总：")
    print(res['market_report'])
