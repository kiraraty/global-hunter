import os
from agent.services.tavily_service import TavilyService

class PowerNarrativeService:
    """
    权力叙事服务：专门盯着美联储和特朗普等核心变量
    """
    def __init__(self):
        self.tavily = TavilyService()

    def get_latest_macro_catalysts(self):
        """抓取美联储和特朗普的最新动向"""
        print("🔍 正在侦测【权力意志】最新情报 (美联储 & 特朗普)...")
        
        # 1. 抓取美联储叙事
        fed_query = "最新美联储鲍威尔讲话内容，以及市场对降息预期的最新定价变化"
        fed_intelligence = self.tavily.search_market_intelligence(fed_query)
        
        # 2. 抓取特朗普/政治叙事
        politics_query = "特朗普（Trump）最近关于关税、对华贸易以及传统能源的最新言论和政策主张"
        politics_intelligence = self.tavily.search_market_intelligence(politics_query)
        
        return {
            "fed_narrative": fed_intelligence,
            "politics_narrative": politics_intelligence
        }

    def summarize_catalysts(self, narratives):
        """将杂乱的新闻总结成可供辩论的‘逻辑炸弹’"""
        summary = "【核心叙事与逻辑催化】\n"
        
        # 模拟提取关键影响点（在完整版中这会由 LLM 完成，这里先做结构化展示）
        summary += f"🏦 美联储风向：{narratives['fed_narrative'][:300]}...\n\n"
        summary += f"🦅 特朗普动态：{narratives['politics_narrative'][:300]}...\n"
        
        return summary

if __name__ == "__main__":
    service = PowerNarrativeService()
    data = service.get_latest_macro_catalysts()
    print("\n" + service.summarize_catalysts(data))
