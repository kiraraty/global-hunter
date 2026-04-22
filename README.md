# Global Hunter

一个面向全球宏观和 ETF 轮动研究的 AI 工作台。

它的核心不是“聊几句市场观点”，而是把一句模糊的研究目标，变成一套可执行、可追踪、可复盘的研究流程：自动拆解任务、动态抓取情报、组织多空辩论、输出结构化结论、沉淀证据卡和历史评估结果。

## 这个项目到底在干什么

你给它一个目标，比如：

- “分析未来 2-6 周全球风险偏好、ETF 轮动和关键预警”
- “判断未来几周是否进入 risk-off，并给出 A/H/美股 ETF 应对方案”

它会自动完成这样一条链路：

```text
用户目标
  -> Planner 生成研究计划
  -> Intel 阶段抓取宏观 / 行情 / 快讯 / 搜索结果
  -> Archive 阶段沉淀证据卡与情报归档
  -> Debate 阶段生成 Bull / Bear 两套论证
  -> Judge 输出统一裁决
  -> Save 持久化 run、证据、结论、评估结果
  -> Review 对历史判断做事后验证
```

最终给出的不是一段泛泛而谈的长文，而是一份适合继续行动和复盘的结构化研究结果，包括：

- `overall_action`: `buy / hold / sell`
- `risk_level`: `low / medium / high`
- `regime`: 当前宏观环境判断
- `tradable / caution / avoid`: ETF 分桶
- `watch_items / risk_triggers`: 后续重点观察项与预警条件
- `thesis_spec`: 可验证、可回看的结构化命题

## 为什么这个项目会显得“有东西”

很多 AI 金融项目，本质上只是“拿一堆新闻让模型总结一下”。  
这个项目更强的地方在于，它做的是完整研究工作流，而不是一次性的问答。

### 1. 不是单轮问答，而是多阶段研究编排

- 先做 planner，把模糊目标转成研究计划
- 再做情报采集，而不是直接让模型脑补
- 然后用多空对立视角做辩论，最后再给 judge 裁决
- 整个过程有步骤状态、日志和回放能力

### 2. 不只产出观点，还保存“观点背后的证据”

- 每次运行都会沉淀情报归档
- 证据会被整理成 evidence cards
- 后续可以从历史 run 回看：当时为什么这么判断、用了什么依据、哪些信号后来被验证或被打脸

### 3. 有反馈闭环，而不是一次生成就结束

- 历史 run 可以做事后评估
- 评估结果会反过来喂给后续 planner / judge
- 这让系统更像一个持续进化的研究流程，而不是一次性的 prompt 工具

### 4. 输出是结构化的，可以继续被系统消费

- 不是只给自然语言段落
- 输出中有 regime、ETF bucket、预警触发器、thesis_spec
- 这些结果可以继续用于 dashboard、diff、评估、自动化告警，甚至后续接执行层

## 核心展示能力

### 1. 自然语言目标 -> 研究计划

系统会先把用户目标转成一份研究计划，明确：

- 分析模式
- 时间窗口
- 重点市场
- 重点维度
- Bull / Bear / Judge 的不同关注点

这一步把“随便分析一下”变成“有研究边界的任务定义”。

### 2. 动态情报收集与市场扫描

系统会聚合多类来源：

- 宏观和市场驱动信息
- ETF universe 与映射关系
- 搜索结果与网页抓取
- 快讯 / RSS / 第三方数据源
- 历史归档中的证据和上下文

重点不是“抓得多”，而是把分散的信息整理成后续 debate / judge 能真正利用的输入。

### 3. 多空辩论 + 裁判裁决

系统不是直接让一个模型给结论，而是显式拆成：

- 多头战略立论
- 空头战略辩驳
- 裁判在完整上下文里做统一判断

这种设计更接近真实研究过程，也更容易暴露单边偏见。

### 4. 证据卡归档

每次 run 的关键情报会沉淀为 evidence cards，包含：

- claim
- direction
- strength / confidence / importance
- why it matters
- impacted assets
- invalidation hint
- source linkage

这让研究结果不只是一个结论，而是一个可查询、可复用的知识层。

### 5. 历史复盘与效果评估

项目里有完整的历史表结构和 review 逻辑，可以做：

- run 历史查看
- 同类 run 对比
- 指定 horizon 的事后评估
- 结果分桶验证
- selection edge / validation score 这类回看指标

这部分让项目从“分析器”变成“研究系统”。

## 页面和交互层能看到什么

前端仪表盘支持：

- 发起新一轮 Global Hunter run
- 看到流式步骤推进
- 查看历史 run 和细节
- 看最终结论、证据卡和评估结果
- 对不同 run 做 diff / timeline 对比

这点很重要，因为它说明项目不是只会离线跑脚本，而是已经具备“研究工作台”的产品形态。

## 一个典型输出长什么样

```json
{
  "overall_action": "hold",
  "confidence": 0.68,
  "risk_level": "medium",
  "regime": "mixed",
  "summary": "全球风险偏好未明显转向，但防御性资产相对占优。",
  "tradable": [
    {"symbol": "XLV", "name": "Health Care Select Sector SPDR", "market": "US"}
  ],
  "caution": [
    {"symbol": "QQQ", "name": "Invesco QQQ", "market": "US"}
  ],
  "avoid": [
    {"symbol": "ARKK", "name": "ARK Innovation ETF", "market": "US"}
  ],
  "watch_items": [
    {"item": "美债长端收益率", "why": "决定成长资产估值压力是否继续抬升"}
  ],
  "risk_triggers": [
    {"signal": "VIX 快速上行", "threshold": "> 22", "meaning": "风险偏好明显恶化"}
  ]
}
```

## 技术设计

### 后端

- FastAPI 提供 API、历史查询、评估和工作流入口
- SQLAlchemy + SQLite 做运行记录、证据卡、评估结果持久化
- LangChain / LangGraph 负责多阶段 agent 编排
- Intelligence Collector / Review Service 在启动后持续运行

### 工作流层

- Planner 负责任务定义
- Intel 阶段负责采集和整理上下文
- Debate 阶段并行构造 Bull / Bear 立场
- Judge 阶段统一输出结构化 JSON
- Review 阶段对历史 run 做反馈与修正

### 前端

- React 18 + Vite
- EventSource 流式进度展示
- 历史结果查询、对比和复盘展示

## 项目结构

```text
global-hunter/
├── agent/                 # Agent 编排、节点、服务、工具
├── server/                # FastAPI、数据模型、评估、归档
├── web/                   # React 仪表盘
├── data/                  # 轻量静态数据与缓存种子
├── scripts/               # 回填 archive / thesis spec 等脚本
├── requirements.txt
├── run_server.py
├── run_server_stable.py
└── .env.example
```

## 技术栈

后端：

- FastAPI
- SQLAlchemy + SQLite
- LangChain / LangGraph
- yfinance / akshare / requests / BeautifulSoup

前端：

- React 18
- Vite
- EventSource

外部能力：

- OpenAI-compatible LLM API
- Tavily 搜索
- Firecrawl 抓取
- Finnhub / JIN10 等可选数据源

## 快速开始

### 1. 准备 Python 环境

```bash
cd <repo-root>
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 配置环境变量

```bash
cp .env.example .env
```

最少需要：

```ini
LLM_API_KEY=your_key
LLM_API_BASE=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
```

可选增强：

- `TAVILY_API_KEY`
- `FIRECRAWL_API_KEY`
- `FINNHUB_API_KEY`
- `JIN10_TOKEN`

### 3. 启动后端

开发模式：

```bash
python run_server.py
```

稳定模式：

```bash
python run_server_stable.py
```

默认地址：

- API: `http://127.0.0.1:9002`
- Docs: `http://127.0.0.1:9002/docs`

### 4. 启动前端

```bash
cd web
npm install
npm run dev
```

默认前端地址：

- `http://127.0.0.1:5173`

## 主要接口

Global Hunter：

- `POST /api/global-hunter/run`
- `GET /api/global-hunter/stream`
- `GET /api/global-hunter/history`
- `GET /api/global-hunter/history/{run_id}`
- `POST /api/global-hunter/history/{run_id}/evaluate`
- `GET /api/global-hunter/runs/diff`
- `GET /api/global-hunter/evaluations/timeline`

其它模块：

- `POST /api/analysis`
- `GET /api/analysis/history`
- `POST /api/screener`
- `POST /api/picker`

## 适合展示给别人看的几个点

- 这不是一个“问答机器人”，而是一套 AI 研究流水线
- 它把金融研究的过程拆成了 planner / intel / debate / judge / review
- 它有前端、有持久化、有历史评估，不是一次性 demo
- 它的输出是结构化的，具备继续接自动化系统的潜力
- 它把“观点”升级成了“证据 + 结论 + 复盘”的系统

## 当前边界

这个项目更适合定位为：

- 结构化研究助理
- 宏观与 ETF 轮动的 AI 工作台
- 风险审查与研究复盘系统

它不承诺：

- 自动稳定盈利
- 替代人工投资决策
- 无需验证即可直接实盘执行

## 开源版清理说明

公开仓已移除或留空：

- 本地 `.env`
- 数据库、日志、缓存和构建产物
- 示例中的真实 API key
- 本机路径相关配置
- 与主应用无关的私有研究脚本

## License

MIT
