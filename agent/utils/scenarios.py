# 经典历史博弈场景数据集
SCENARIOS = {
    "2020_LIQUIDITY_CRISIS": {
        "name": "2020年3月 流动性枯竭危机",
        "description": "疫情全球爆发，美股触发多次熔断，黄金与股市同步暴跌，现金为王。",
        "market_drivers": {
            "SPY": {"price": 240.5, "change": -11.5},
            "QQQ": {"price": 180.2, "change": -12.0},
            "GLD": {"price": 145.2, "change": -4.5}, # 黄金同步下跌
            "USO": {"price": 10.5, "change": -25.0}, # 原油崩溃
            "DX-Y.NYB": {"price": 102.5, "change": +2.1}, # 美元飙升
            "^TNX": {"price": 0.65, "change": -25.0}, # 利率骤降但避险逻辑失效
            "^VIX": {"price": 82.5, "change": +45.0}, # 恐慌极致
            "USDCNH=X": {"price": 7.15, "change": +1.5}
        },
        "macro_intel": {
            "fed": "美联储紧急降息至零并启动无限量量化宽松(QE)，但市场不买账。",
            "geopolitical": "全球多国宣布进入紧急状态，封锁边境。",
            "special_regime": "全球供应链停摆，所有资产被抛售以换取美元流动性。"
        }
    },
    "2026_GOLD_OIL_DIVERGENCE": {
        "name": "2026年3月19日 黄金原油背离陷阱",
        "description": "伊朗局势导致油价跳涨，但美债收益率狂飙，黄金高位崩盘。",
        "market_drivers": {
            "SPY": {"price": 540.2, "change": -0.8},
            "QQQ": {"price": 480.5, "change": -1.2},
            "GLD": {"price": 2450.5, "change": -3.5}, # 黄金暴跌
            "USO": {"price": 92.5, "change": +4.2}, # 原油暴涨
            "DX-Y.NYB": {"price": 105.8, "change": +0.8},
            "^TNX": {"price": 4.65, "change": +5.5}, # 利率陡峭上行
            "^VIX": {"price": 18.5, "change": +12.0},
            "USDCNH=X": {"price": 7.28, "change": +0.4}
        },
        "macro_intel": {
            "fed": "联储官员暗示因能源通胀压力，年内降息次数可能减少。",
            "china": "国内制造业数据走强，能源需求预期增加。",
            "special_regime": "伊朗封锁海峡风险升级，全球二次通胀预期升温。"
        }
    }
}
