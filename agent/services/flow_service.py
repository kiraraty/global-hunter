import requests
import json
import pandas as pd
import logging

class MoneyFlowService:
    """
    监控 A股/港股 的聪明资金流向 (北向/南向资金)
    数据源：东方财富网实时接口
    """
    def __init__(self):
        # 东方财富南北向资金接口
        self.url = "https://push2.eastmoney.com/api/qt/kamt.rtmin/get"
        self.headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://data.eastmoney.com/hsgt/index.html"
        }

    def get_realtime_flow(self):
        """获取今日实时南北向资金净流入额"""
        print("💰 正在抓取跨市场资金流向 (Smart Money)...")
        try:
            # 接口参数：获取今日北向和南向的实时净买入
            response = requests.get(self.url, headers=self.headers, timeout=10)
            data = response.json().get("data", {})
            
            # 北向资金 (沪股通 + 深股通)
            north_total = data.get("n", 0) / 10000.0 # 转换成亿元
            # 南向资金 (港股通沪 + 港股通深)
            south_total = data.get("s", 0) / 10000.0 # 转换成亿元
            
            return {
                "north_bound_net_bn": round(north_total, 2), # 亿元
                "south_bound_net_bn": round(south_total, 2), # 亿元
                "timestamp": pd.Timestamp.now().strftime('%H:%M:%S')
            }
        except Exception as e:
            return {"error": str(e)}

    def get_flow_sentiment(self, flow_data):
        """根据资金流向判断市场情绪"""
        if "error" in flow_data:
            return "资金数据获取异常"
        
        n_flow = flow_data['north_bound_net_bn']
        s_flow = flow_data['south_bound_net_bn']
        
        report = f"【资金面透视】\n"
        # A 股判断
        if n_flow > 30:
            report += f"🟢 北向资金强力净买入 {n_flow} 亿，A股核心资产具备溢价动力。\n"
        elif n_flow < -30:
            report += f"🔴 北向资金大幅流出 {n_flow} 亿，注意 A股权重股抛压。\n"
        else:
            report += f"⚪ 北向资金小幅波动 ({n_flow} 亿)，A股处于存量博弈。\n"
            
        # 港股判断
        if s_flow > 20:
            report += f"🟢 南向资金持续加仓港股 ({s_flow} 亿)，港股底部支撑极强。\n"
            
        return report

if __name__ == "__main__":
    service = MoneyFlowService()
    flow = service.get_realtime_flow()
    print(flow)
    print("\n" + service.get_flow_sentiment(flow))
