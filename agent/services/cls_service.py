import requests
import json
import time
from datetime import datetime
import logging
from typing import List, Dict

logger = logging.getLogger(__name__)

class CLSService:
    """
    财联社官方分级增强版：精准锁定 Level 3 重磅情报
    """
    def __init__(self):
        self.url = "https://www.cls.cn/nodeapi/telegraphList"
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Referer": "https://www.cls.cn/telegraph"
        }

    def fetch_telegraphs(self, limit: int = 30) -> List[Dict]:
        print(f"📡 正在获取财联社电报（含官方分级解析）...")
        params = {"rn": limit, "last_time": int(time.time()), "app": "CailianPress", "os": "web", "sv": "7.7.5"}
        try:
            response = requests.get(self.url, headers=self.headers, params=params, timeout=10)
            if response.status_code == 200:
                items = response.json().get("data", {}).get("roll_data", [])
                enriched_news = []
                for item in items:
                    # 官方核心分级字段
                    # level: 1-普通, 2-重要, 3-重磅
                    official_level = item.get("level", 1)
                    title = str(item.get("title") or "")
                    content = str(item.get("content") or "")
                    
                    # 权重计算
                    # Level 3 直接给 20 分，Level 2 给 10 分
                    importance_score = 0
                    if official_level == 3: importance_score = 20
                    elif official_level == 2: importance_score = 10
                    
                    # 自定义语义加分
                    heavyweight_keywords = ["重磅", "突发", "国常会", "央行", "证监会"]
                    if any(kw in (title + content) for kw in heavyweight_keywords):
                        importance_score += 5

                    enriched_news.append({
                        "title": title,
                        "content": content,
                        "time": datetime.fromtimestamp(item.get("ctime", 0)).strftime('%H:%M'),
                        "ctime": item.get("ctime", 0),
                        "published_at": datetime.fromtimestamp(item.get("ctime", 0)).isoformat() if item.get("ctime") else None,
                        "official_level": official_level,
                        "total_score": importance_score,
                        "subjects": [s.get("name") for s in (item.get("subjects") or [])]
                    })
                
                # 返回按重要性降序排列的新闻
                return sorted(enriched_news, key=lambda x: x['total_score'], reverse=True)
            return []
        except Exception as e:
            logger.error(f"CLS Fetch Failed: {e}")
            return []

    def get_quality_report(self, news_list: List[Dict]):
        """生成带分级的分析报告"""
        # 挑选最高优先级的 5 条
        high_val = [n for n in news_list if n['total_score'] > 0][:5]
        
        report = "【财联社官方分级情报窗】\n"
        report += "="*40 + "\n"
        if not high_val:
            report += "当前均为常规 Level 1 资讯，无重磅异动。\n"
        else:
            for n in high_val:
                # 不同分级对应不同视觉提示
                if n['official_level'] == 3: icon = "🔥 [L3 重磅]"
                elif n['official_level'] == 2: icon = "📌 [L2 重要]"
                else: icon = "💡 [语义加分]"
                
                report += f"{icon} {n['time']} | {n['title'] or n['content'][:40]}...\n"
        return report

if __name__ == "__main__":
    service = CLSService()
    news = service.fetch_telegraphs(50)
    print(service.get_quality_report(news))
