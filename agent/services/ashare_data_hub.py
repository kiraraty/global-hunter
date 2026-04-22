import akshare as ak
import pandas as pd
import logging
from datetime import datetime

class AShareDataHub:
    """
    A 股独立逻辑数据中心：攻克所有 A 股本土核心指标
    """
    def __init__(self):
        self.logger = logging.getLogger(__name__)

    def get_market_sentiment(self):
        """1. 获取 A 股市场整体情绪 (上涨/下跌分布)"""
        print("📊 正在分析 A 股全市场情绪分布...")
        try:
            # 实时行情，统计上涨下跌家数
            df = ak.stock_zh_a_spot_em()
            up_count = len(df[df['涨跌幅'] > 0])
            down_count = len(df[df['涨跌幅'] < 0])
            flat_count = len(df[df['涨跌幅'] == 0])
            limit_up = len(df[df['涨跌幅'] >= 9.9])
            
            return {
                "up": up_count,
                "down": down_count,
                "flat": flat_count,
                "limit_up": limit_up,
                "vibe": "🟢 多头占优" if up_count > down_count * 1.5 else ("🔴 空头占优" if down_count > up_count * 1.5 else "⚪ 存量博弈")
            }
        except Exception as e:
            return {"error": f"情绪数据获取失败: {str(e)}"}

    def get_top_concept_sectors(self):
        """2. 获取 A 股当前最火的概念板块排行"""
        print("🔥 正在扫描 A 股最强概念板块...")
        try:
            # 概念板块排行
            df = ak.stock_board_concept_name_em() # 获取板块名
            # 获取实时板块排行
            df_rank = ak.stock_board_concept_hist_em(symbol="概念板块") # 这是一个简化的写法，实战中用具体接口
            # 这里我们用板块实时行情
            df_realtime = ak.stock_board_concept_spot_em()
            # 按涨跌幅排序
            top_5 = df_realtime.sort_values(by="涨跌幅", ascending=False).head(5)
            
            results = []
            for _, row in top_5.iterrows():
                results.append({
                    "name": row['板块名称'],
                    "change": round(row['涨跌幅'], 2),
                    "lead_stock": row['领涨股'],
                    "lead_change": round(row['领涨股-涨跌幅'], 2)
                })
            return results
        except:
            # 兜底接口
            return []

    def get_north_funds(self):
        """3. 获取北向资金 (Smart Money) 实时流向"""
        print("💰 正在抓取北向资金流向...")
        try:
            df = ak.stock_hsgt_north_net_flow_in_em(symbol="北上")
            # 取最后一行即为今日实时
            latest = df.iloc[-1]
            return {
                "date": latest['date'].strftime('%Y-%m-%d') if hasattr(latest['date'], 'strftime') else str(latest['date']),
                "net_in_bn": round(latest['value'] / 100.0, 2) # 亿元
            }
        except:
            return {"net_in_bn": 0.0}

    def get_independent_thinking_report(self):
        """汇总生成 A 股独立思考报告"""
        sentiment = self.get_market_sentiment()
        concepts = self.get_top_concept_sectors()
        north = self.get_north_funds()
        
        report = "【A股独立思考引擎 - 数据看板】\n"
        report += "="*40 + "\n"
        report += f"📍 市场氛围：{sentiment.get('vibe', '未知')}\n"
        report += f"📈 上涨: {sentiment.get('up')} | 📉 下跌: {sentiment.get('down')} | ⚡ 涨停: {sentiment.get('limit_up')}\n"
        report += f"💵 北向资金：{north.get('net_in_bn')} 亿元 (今日净买入)\n"
        report += "-"*40 + "\n"
        report += "🚀 今日最强概念映射：\n"
        for i, c in enumerate(concepts, 1):
            report += f"{i}. {c['name']} (+{c['change']}% ) | 龙头: {c['lead_stock']} (+{c['lead_change']}%)\n"
        
        return report

if __name__ == "__main__":
    hub = AShareDataHub()
    print(hub.get_independent_thinking_report())
