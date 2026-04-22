import akshare as ak
import pandas as pd
from agent.services.tavily_service import TavilyService

class GlobalIntelligenceHub:
    """
    全球全景情报中心：整合地缘、会议、宏观指标
    """
    def __init__(self):
        self.tavily = TavilyService()

    def get_geopolitical_narrative(self):
        """1. 抓取全球地缘政治最新动向"""
        print("🌍 正在扫描全球地缘政治风险 (Geopolitics)...")
        query = "最新全球地缘政治局势：包括中东冲突、俄乌最新进展、以及潜在的海上贸易路线风险"
        return self.tavily.search_market_intelligence(query)

    def get_latest_meetings_summary(self):
        """2. 抓取近期核心政策会议"""
        print("🏛️ 正在同步国内外核心政策会议内容 (Meetings)...")
        query = "最近48小时内，美联储(Fed)官员讲话、中国国常会、发改委或央行最新会议摘要"
        return self.tavily.search_market_intelligence(query)

    def get_china_macro_indicators(self):
        """3. 获取中国核心经济指标 (硬数据)"""
        print("📊 正在提取中国宏观经济指标数据...")
        try:
            # 抓取最新的 PMI 数据
            df_pmi = ak.macro_china_pmi()
            latest_pmi = df_pmi.iloc[-1].to_dict()
            # 抓取最新的 CPI 数据
            df_cpi = ak.macro_china_cpi()
            latest_cpi = df_cpi.iloc[-1].to_dict()
            return {
                "pmi": latest_pmi.get("制造业-指数"),
                "cpi": latest_cpi.get("全国-当月"),
                "desc": "中国制造业PMI与CPI实时水位"
            }
        except:
            return {"error": "本土指标抓取异常"}

    def get_full_intel_package(self):
        """汇总全景情报包"""
        geopolitics = self.get_geopolitical_narrative()
        meetings = self.get_latest_meetings_summary()
        china_macro = self.get_china_macro_indicators()
        
        report = f"""
        【全球博弈全景情报包】
        --------------------------------------------------
        🔥 地缘政治风险：
        {geopolitics[:500]}...
        
        🏛️ 核心会议/政策逻辑：
        {meetings[:500]}...
        
        📊 中国宏观硬数据：
        - 制造业PMI: {china_macro.get('pmi', 'N/A')}
        - CPI(当月): {china_macro.get('cpi', 'N/A')}
        --------------------------------------------------
        """
        return report

if __name__ == "__main__":
    hub = GlobalIntelligenceHub()
    print(hub.get_full_intel_package())
