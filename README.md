# Global Hunter

一个面向全球宏观与 ETF 轮动场景的 AI 研究工作台。

它不是“自动交易圣杯”，而是一个可持续运行的研究流程系统：把用户目标拆成研究计划，自动采集宏观与市场情报，生成多空观点，给出结构化结论，并把过程与结果持久化，方便复盘与事后评估。

## 能做什么

- 根据自然语言目标生成研究计划，例如“分析未来 2-6 周全球风险偏好、ETF 轮动和关键预警”
- 聚合市场驱动、宏观数据、快讯、RSS/Firecrawl/Tavily 等外部情报
- 生成多头与空头两套战略论证，再由 judge 输出统一结论
- 输出结构化结果：
  - `overall_action`: `buy / hold / sell`
  - `risk_level`: `low / medium / high`
  - `regime`: 当前宏观状态
  - `tradable / caution / avoid`: 标的分桶
  - `watch_items / risk_triggers`: 后续监控与预警条件
  - `thesis_spec`: 可复盘的结构化命题
- 保存历史 run、步骤状态、证据卡和评估结果
- 提供 Web 仪表盘，支持运行、流式进度、历史查看和回放

## 适用场景

- 全球宏观 / ETF 轮动研究
- 风险偏好切换监控
- 周度宏观 briefing
- 事件驱动下的多市场联动分析
- 把主观研究过程收敛为可追踪、可回放的工作流

## 项目结构

```text
global-hunter/
├── agent/                 # Agent 编排、服务、节点、数据抓取
├── server/                # FastAPI API、数据库模型、评估与归档逻辑
├── web/                   # React + Vite 仪表盘
├── data/                  # 轻量级静态数据与缓存种子
├── scripts/               # 维护脚本（回填 archive / thesis spec）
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
- 原生 EventSource 流式进度

外部能力：

- OpenAI-compatible LLM API
- Tavily 搜索
- Firecrawl 抓取
- Finnhub / JIN10 等可选市场数据源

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

最少需要配置：

```ini
LLM_API_KEY=your_key
LLM_API_BASE=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
```

可选能力：

- `TAVILY_API_KEY`: 启用 Tavily 搜索
- `FIRECRAWL_API_KEY`: 启用 Firecrawl 抓取
- `FINNHUB_API_KEY`: 启用部分行情/基本面增强
- `JIN10_TOKEN`: 启用部分快讯源

### 3. 启动后端

开发模式：

```bash
python run_server.py
```

稳定模式：

```bash
python run_server_stable.py
```

默认监听：

- API: `http://127.0.0.1:9002`
- 文档: `http://127.0.0.1:9002/docs`

### 4. 启动前端

```bash
cd web
npm install
npm run dev
```

默认访问：

- `http://127.0.0.1:5173`

前端默认通过同源路径请求 `/api/*`。本地开发时如果你把前端和后端分开跑，建议用 Vite 代理或反向代理把 `/api` 指到 `9002`。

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

## 运行方式

### 方式 1：用前端界面

1. 打开仪表盘
2. 切到 `Global Hunter`
3. 输入研究目标，例如：
   - “分析未来 2-6 周全球风险偏好、ETF 轮动和关键预警”
   - “判断未来 2-6 周是否进入 risk-off，并给出 A/H/美股 ETF 应对方案”
4. 观察 `planner -> intel -> debate -> judge -> save` 的步骤流
5. 查看最终结论、历史记录、证据卡和评估结果

### 方式 2：直接调用 API

```bash
curl -X POST "http://127.0.0.1:9002/api/global-hunter/run?objective=分析未来2-6周全球风险偏好、ETF轮动和关键预警"
```

返回示例：

```json
{
  "run_id": 1,
  "status": "running",
  "objective": "分析未来2-6周全球风险偏好、ETF轮动和关键预警"
}
```

## 环境变量说明

核心变量：

- `LLM_API_KEY`: 必填，OpenAI-compatible LLM key
- `LLM_API_BASE`: 可选，兼容 OpenAI 的网关地址
- `LLM_MODEL`: 可选，默认模型名
- `STOCK_DB_PATH`: SQLite 数据库路径

可选搜索与抓取：

- `TAVILY_API_KEY`
- `TAVILY_API_KEYS`
- `FIRECRAWL_API_KEY`
- `FIRECRAWL_API_BASE_URL`
- `FINNHUB_API_KEY`
- `JIN10_TOKEN`

运行参数：

- `HTTP_PROXY`
- `HTTPS_PROXY`
- `AGENT_TIMEOUT`

## 当前边界

这个项目更适合定位为：

- 结构化研究助理
- 风险审查器
- 多空论点整理与校验器

它并不承诺：

- 自动稳定盈利
- 替代人工投资决策
- 无需验证即可直接实盘执行

## 开源版清理说明

公开仓已移除或留空：

- 本地 `.env`
- 数据库、日志、缓存和构建产物
- 本机路径相关部署文件
- 示例中的真实 API key
- 与主应用无关的本地研究脚本

如果你要在自己的环境运行，请自行补齐 `.env` 中的外部服务凭证。

## License

MIT
