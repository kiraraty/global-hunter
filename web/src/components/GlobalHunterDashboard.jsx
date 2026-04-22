import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  evaluateGlobalHunterRun,
  fetchGlobalHunterDetail,
  fetchGlobalHunterHistory,
  fetchGlobalHunterRunDiff,
  fetchGlobalHunterTimeline,
  fetchMacroBriefing,
  runGlobalHunter,
  triggerMacroBriefing,
} from '../api/client';

const PRESET_OBJECTIVES = [
  {
    title: '风险偏好切换',
    description: '判断未来2-6周是否进入 risk-off，并给出 A/H/美股 ETF 应对方案。',
    value: '判断未来2-6周是否进入risk-off阶段，并给出A股、港股、美股ETF的应对方案',
  },
  {
    title: '跨市场联动',
    description: '分析美元、美债、黄金、纳指之间的最新传导链，提炼ETF方向。',
    value: '分析美元、美债、黄金、纳指之间的最新联动，并提炼可执行ETF方向',
  },
  {
    title: '周度预警清单',
    description: '围绕 CPI、非农、利率、中国政策生成一份下周预警任务书。',
    value: '做一份下周宏观预警清单，重点盯CPI、非农、利率和中国政策信号',
  },
  {
    title: '轮动地图',
    description: '梳理未来2-6周全球风险偏好、ETF轮动和关键预警。',
    value: '分析未来2-6周全球风险偏好、ETF轮动和关键预警',
  },
];

const DRIVER_ORDER = ['SPY', 'QQQ', '^TNX', 'DX-Y.NYB', '^VIX', 'GLD', 'USO', 'JPY=X', 'USDCNH=X'];
const DRIVER_LABELS = {
  SPY: '标普500',
  QQQ: '纳指100',
  '^TNX': '10Y美债',
  'DX-Y.NYB': '美元指数',
  '^VIX': 'VIX',
  GLD: '黄金',
  USO: '原油ETF',
  'JPY=X': '日元汇率',
  'USDCNH=X': '离岸人民币',
};

const WORKFLOW_STAGES = [
  { key: 'planner', label: '研究规划', hint: '解析目标并生成研究计划', tone: 'sky' },
  { key: 'intel', label: '情报采集', hint: '抓取宏观、新闻和驱动数据', tone: 'emerald' },
  { key: 'debate', label: '多空辩论', hint: '生成战略多空分析', tone: 'amber' },
  { key: 'judge', label: '终审裁决', hint: '输出结论与执行方向', tone: 'rose' },
  { key: 'save', label: '落库归档', hint: '保存结果与历史记录', tone: 'slate' },
];

const ACTION_META = {
  buy: {
    label: '偏多 / 增配',
    short: '偏多',
    description: '倾向提高受益资产配置，主动增加风险暴露。',
  },
  hold: {
    label: '中性 / 观察',
    short: '中性',
    description: '暂不大幅调整仓位，等待更多确认信号。',
  },
  sell: {
    label: '偏空 / 降配',
    short: '偏空',
    description: '倾向收缩风险敞口，优先保护回撤。',
  },
};

const RISK_LEVEL_META = {
  high: {
    label: '高风险',
    short: '高',
    description: '波动和回撤压力较大，仓位需要更保守。',
  },
  medium: {
    label: '中风险',
    short: '中',
    description: '风险尚可控，但仍需观察关键触发条件。',
  },
  low: {
    label: '低风险',
    short: '低',
    description: '波动相对可控，风险暴露压力较低。',
  },
};

const REGIME_META = {
  liquidity_crunch: {
    label: '流动性收缩',
    description: '资金偏紧、波动抬升，防御资产和现金流质量更重要。',
  },
  risk_on: {
    label: '风险偏好扩张',
    description: '市场更愿意拥抱成长和高弹性资产。',
  },
  risk_off: {
    label: '风险偏好收缩',
    description: '避险需求走强，防御仓位和现金更占优先级。',
  },
  mixed: {
    label: '中性 / 混合',
    description: '多空信号交叉，暂未形成明确方向。',
  },
  policy_put: {
    label: '政策托底',
    description: '政策预期对风险资产形成支撑，但持续性待验证。',
  },
  inflation_shock: {
    label: '通胀冲击',
    description: '通胀或商品价格扰动抬升，利率与成本端承压。',
  },
  inflation_repricing: {
    label: '通胀重定价',
    description: '市场正在重新定价 higher-for-longer 利率路径，久期资产承压。',
  },
  geo_inflation_risk_off: {
    label: '地缘通胀避险',
    description: '地缘溢价叠加通胀预期推动系统性风险偏好收缩。',
  },
};

const ANALYSIS_MODE_META = {
  macro_outlook: {
    label: '宏观展望',
    description: '聚焦宏观状态、政策与大类资产方向。',
  },
  etf_rotation: {
    label: 'ETF轮动',
    description: '聚焦板块强弱、风格切换和配置方向。',
  },
  risk_alert: {
    label: '风险预警',
    description: '聚焦潜在风险触发器和链式冲击。',
  },
  cross_market_linkage: {
    label: '跨市场联动',
    description: '聚焦不同资产之间的传导关系与共振。',
  },
};

const ARCHIVE_CATEGORY_META = {
  macro_query: {
    label: '宏观检索',
    description: '来自宏观检索与摘要归纳的证据。',
  },
  event_cluster: {
    label: '事件聚类',
    description: '同一事件的多来源、多消息聚类结果。',
  },
  telegraph: {
    label: '快讯线索',
    description: '来自财联社等快讯源的实时线索。',
  },
  chain_alert: {
    label: '链式预警',
    description: '来自跨市场联动链条的异动提醒。',
  },
  sector_mover: {
    label: '板块异动',
    description: '来自板块先导资产波动的映射证据。',
  },
  market_driver: {
    label: '市场驱动',
    description: '来自核心驱动资产的价格与波动信号。',
  },
  quantitative_signal: {
    label: '量化信号',
    description: '基于真实市场数据计算的量化指标（VIX/信用利差/收益率/宽度等）。',
  },
};

const EVENT_TYPE_META = {
  liquidity: { label: '流动性', tone: 'sky' },
  rates: { label: '利率', tone: 'amber' },
  inflation: { label: '通胀', tone: 'rose' },
  growth: { label: '增长', tone: 'emerald' },
  policy: { label: '政策', tone: 'sky' },
  geopolitics: { label: '地缘', tone: 'rose' },
  currency: { label: '汇率', tone: 'amber' },
  commodity: { label: '商品', tone: 'amber' },
  credit: { label: '信用', tone: 'rose' },
  sentiment: { label: '情绪', tone: 'slate' },
  rotation: { label: '轮动', tone: 'emerald' },
  macro: { label: '宏观', tone: 'sky' },
};

const EVIDENCE_DIRECTION_META = {
  bullish: {
    label: '偏多证据',
    description: '这张证据更支持风险偏好扩张或资产走强。',
    tone: 'emerald',
  },
  bearish: {
    label: '偏空证据',
    description: '这张证据更支持风险偏好收缩或资产承压。',
    tone: 'rose',
  },
  mixed: {
    label: '多空交叉',
    description: '这张证据同时存在支撑与压制，方向不够单边。',
    tone: 'amber',
  },
  watch: {
    label: '观察信号',
    description: '这张证据更适合作为跟踪项，还不足以单独定方向。',
    tone: 'sky',
  },
};

const SOURCE_TYPE_META = {
  tavily_answer: '检索摘要',
  tavily_result: '网页结果',
  firecrawl_search_summary: 'Firecrawl摘要',
  firecrawl_search_result: 'Firecrawl结果',
  cls_telegraph: '财联社快讯',
  rss_feed: 'RSS 资讯',
};

const STATEMENT_TYPE_META = {
  fact: { label: '事实', tone: 'sky' },
  interpretation: { label: '解读', tone: 'amber' },
  sentiment: { label: '情绪', tone: 'rose' },
  rumor: { label: '传闻', tone: 'rose' },
  market_signal: { label: '市场信号', tone: 'emerald' },
};

const SOURCE_TIER_META = {
  official: { label: '官方源', tone: 'sky' },
  multi_source: { label: '多源共振', tone: 'emerald' },
  primary_media: { label: '一级媒体', tone: 'emerald' },
  secondary_media: { label: '二级媒体', tone: 'amber' },
  derived: { label: '衍生信号', tone: 'slate' },
  ai_search: { label: 'AI检索', tone: 'rose' },
};

const UNCERTAINTY_FLAG_LABELS = {
  ai_summary_only: '仅AI摘要',
  rumor_risk: '传闻风险',
  stale_signal: '信号偏旧',
  single_source_cluster: '单源聚类',
  derived_signal: '衍生信号',
  no_direct_source_mapping: '缺直接源映射',
  interpretation_bias: '解读偏差',
  no_timestamp: '缺时间戳',
};

function actionColor(action) {
  if (action?.toUpperCase() === 'BUY') return '#10b981';
  if (action?.toUpperCase() === 'SELL') return '#ef4444';
  return '#f59e0b';
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function normalizeTermKey(value) {
  return String(value || '').trim().toLowerCase().replace(/[\s-]+/g, '_');
}

function humanizeFallback(value, fallback = '-') {
  if (!value) return fallback;
  return String(value).replace(/_/g, ' ');
}

function getActionMeta(value) {
  const key = normalizeTermKey(value);
  return ACTION_META[key] || {
    label: humanizeFallback(value),
    short: humanizeFallback(value),
    description: '当前动作定义未命中内置词典。',
  };
}

function getRiskLevelMeta(value) {
  const key = normalizeTermKey(value);
  return RISK_LEVEL_META[key] || {
    label: humanizeFallback(value),
    short: humanizeFallback(value),
    description: '当前风险等级未命中内置词典。',
  };
}

function getRegimeMeta(value) {
  const key = normalizeTermKey(value);
  return REGIME_META[key] || {
    label: humanizeFallback(value),
    description: '当前市场状态未命中内置词典。',
  };
}

function getAnalysisModeMeta(value, fallbackLabel = '') {
  const key = normalizeTermKey(value);
  if (ANALYSIS_MODE_META[key]) return ANALYSIS_MODE_META[key];
  if (fallbackLabel) {
    return {
      label: fallbackLabel,
      description: '将自然语言目标拆解成可执行研究路径。',
    };
  }
  return {
    label: humanizeFallback(value),
    description: '研究模式未命中内置词典。',
  };
}

function getArchiveCategoryMeta(value) {
  const key = normalizeTermKey(String(value || '').split(':')[0]);
  return ARCHIVE_CATEGORY_META[key] || {
    label: humanizeFallback(value),
    description: '当前归档类别未命中内置词典。',
  };
}

function getEvidenceDirectionMeta(value) {
  const key = normalizeTermKey(value);
  return EVIDENCE_DIRECTION_META[key] || {
    label: humanizeFallback(value),
    description: '当前证据方向未命中内置词典。',
    tone: 'slate',
  };
}

function getEventTypeMeta(value) {
  const key = normalizeTermKey(value);
  return EVENT_TYPE_META[key] || {
    label: humanizeFallback(value, '未标注事件'),
    tone: 'slate',
  };
}

function getAssetScopeLabel(value) {
  return {
    us_equity: '美股',
    china_equity: 'A股',
    hk_equity: '港股',
    crypto: '加密',
    rates: '利率/债券',
    fx: '汇率',
    gold: '黄金',
    oil: '原油',
    commodity: '商品',
    etf: 'ETF',
  }[normalizeTermKey(value)] || humanizeFallback(value);
}

function getSourceTypeLabel(value) {
  const key = normalizeTermKey(value);
  return SOURCE_TYPE_META[key] || humanizeFallback(value);
}

function getStatementTypeMeta(value) {
  const key = normalizeTermKey(value);
  return STATEMENT_TYPE_META[key] || {
    label: humanizeFallback(value, '未标注'),
    tone: 'slate',
  };
}

function getSourceTierMeta(value) {
  const key = normalizeTermKey(value);
  return SOURCE_TIER_META[key] || {
    label: humanizeFallback(value, '未知来源层级'),
    tone: 'slate',
  };
}

function getUncertaintyFlagLabel(value) {
  return UNCERTAINTY_FLAG_LABELS[normalizeTermKey(value)] || humanizeFallback(value);
}

function formatDateTime(value, fallback = '-') {
  if (!value) return fallback;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return fallback;
  return date.toLocaleString();
}

function formatPctMaybe(value, suffix = '%') {
  const num = Number(value);
  if (!Number.isFinite(num)) return '-';
  return `${num > 0 ? '+' : ''}${num.toFixed(2)}${suffix}`;
}

function getAlignmentMeta(value) {
  const key = normalizeTermKey(value);
  return {
    aligned: { label: '验证一致', tone: 'emerald' },
    mixed: { label: '部分一致', tone: 'amber' },
    contradicted: { label: '验证冲突', tone: 'rose' },
    pending: { label: '等待窗口', tone: 'slate' },
  }[key] || { label: humanizeFallback(value), tone: 'slate' };
}

function sortEvidenceCards(cards) {
  return [...(cards || [])].sort((a, b) => {
    const feedbackA = Number(a?.feedback_rank_score ?? 1);
    const feedbackB = Number(b?.feedback_rank_score ?? 1);
    if (feedbackA !== feedbackB) return feedbackB - feedbackA;
    const credibilityA = Number(a?.credibility_score ?? 0);
    const credibilityB = Number(b?.credibility_score ?? 0);
    if (credibilityA !== credibilityB) return credibilityB - credibilityA;
    const freshnessA = Number(a?.freshness_score ?? 0);
    const freshnessB = Number(b?.freshness_score ?? 0);
    if (freshnessA !== freshnessB) return freshnessB - freshnessA;
    const scoreA = Number(a?.importance_score ?? a?.strength ?? 0);
    const scoreB = Number(b?.importance_score ?? b?.strength ?? 0);
    if (scoreA !== scoreB) return scoreB - scoreA;
    const confidenceA = Number(a?.confidence ?? 0);
    const confidenceB = Number(b?.confidence ?? 0);
    if (confidenceA !== confidenceB) return confidenceB - confidenceA;
    return String(a?.title || '').localeCompare(String(b?.title || ''));
  });
}

function sortEventClusters(clusters) {
  return [...(clusters || [])].sort((a, b) => {
    const feedbackA = Number(a?.feedback_rank_score ?? 1);
    const feedbackB = Number(b?.feedback_rank_score ?? 1);
    if (feedbackA !== feedbackB) return feedbackB - feedbackA;
    const sourceA = Number(a?.source_count ?? 0);
    const sourceB = Number(b?.source_count ?? 0);
    if (sourceA !== sourceB) return sourceB - sourceA;
    const messageA = Number(a?.message_count ?? 0);
    const messageB = Number(b?.message_count ?? 0);
    if (messageA !== messageB) return messageB - messageA;
    return String(a?.title || '').localeCompare(String(b?.title || ''));
  });
}

function formatDurationMs(ms) {
  if (!Number.isFinite(ms) || ms < 0) return '-';
  const totalSeconds = Math.max(0, Math.round(ms / 1000));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
  }
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}

function formatStatusLabel(status) {
  return {
    pending: '等待中',
    running: '进行中',
    done: '已完成',
    error: '异常',
  }[status] || status || '等待中';
}

function previewValue(value, limit = 180) {
  if (value == null) return '';
  let text = typeof value === 'string' ? value : JSON.stringify(value, null, 2);
  text = text.replace(/\n+/g, ' ').replace(/\s+/g, ' ').trim();
  if (!text) return '';
  if (text.length <= limit) return text;
  return `${text.slice(0, limit).trimEnd()}...`;
}

function formatSignedPct(value) {
  const num = Number(value || 0);
  return `${num > 0 ? '+' : ''}${num.toFixed(2)}%`;
}

function formatDriverPrice(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return '-';
  const abs = Math.abs(num);
  const options = abs >= 1000
    ? { maximumFractionDigits: 0 }
    : abs >= 100
      ? { maximumFractionDigits: 1 }
      : abs >= 1
        ? { maximumFractionDigits: 2 }
        : { maximumFractionDigits: 4 };
  return num.toLocaleString('en-US', options);
}

function syncRunIdToLocation(runId) {
  if (typeof window === 'undefined' || !runId) return;
  try {
    const url = new URL(window.location.href);
    url.searchParams.set('runId', String(runId));
    window.history.replaceState({}, '', url.toString());
  } catch {
    // ignore history update failures
  }
}

function buildSparklinePath(values, width = 120, height = 34) {
  const series = (values || []).map((item) => Number(item)).filter((item) => Number.isFinite(item));
  if (series.length < 2) return null;

  const min = Math.min(...series);
  const max = Math.max(...series);
  const span = max - min || 1;
  const points = series.map((value, index) => {
    const x = (index / (series.length - 1)) * width;
    const y = height - ((value - min) / span) * height;
    return [x, y];
  });

  const line = points.map(([x, y], index) => `${index === 0 ? 'M' : 'L'} ${x.toFixed(2)} ${y.toFixed(2)}`).join(' ');
  const area = `${line} L ${width} ${height} L 0 ${height} Z`;
  return { line, area, lastPoint: points[points.length - 1] };
}

function deriveRiskPulse(result) {
  const llm = result?.llm_view || {};
  const regime = String(llm.regime || 'mixed').toLowerCase();
  const action = String(llm.action || 'hold').toLowerCase();
  const riskLevel = String(llm.risk_level || 'medium').toLowerCase();
  const confidence = clamp(Math.round((Number(llm.confidence) || 0) * 100), 0, 100);
  const alerts = Array.isArray(result?.alert_chains) ? result.alert_chains.length : 0;
  const triggers = Array.isArray(result?.risk_triggers) ? result.risk_triggers.length : 0;

  let score = 52;
  if (regime.includes('geo_inflation')) score = 85;
  else if (regime.includes('risk_off')) score = 80;
  else if (regime.includes('risk_on')) score = 24;
  else if (regime.includes('policy_put')) score = 38;
  else if (regime.includes('inflation_repricing')) score = 72;
  else if (regime.includes('inflation')) score = 66;
  else if (regime.includes('liquidity_crunch')) score = 78;

  if (action === 'buy') score -= 8;
  if (action === 'sell') score += 10;
  if (riskLevel === 'high') score += 12;
  if (riskLevel === 'low') score -= 8;

  score += Math.min(alerts * 4, 16);
  score += Math.min(triggers * 2, 10);
  score += Math.max(0, (55 - confidence) * 0.12);
  score = clamp(Math.round(score), 0, 100);

  let band = 'mixed';
  if (score < 35) band = 'risk_on';
  else if (score > 65) band = 'risk_off';

  const bandText = {
    risk_on: 'Risk-on 偏强',
    mixed: '中性 / 等待确认',
    risk_off: 'Risk-off 升温',
  }[band];

  const subtitle = {
    risk_on: '风险偏好仍在扩张，成长和高beta资产更容易获得定价支持。',
    mixed: '宏观信号仍在交叉确认区，适合等趋势和链条预警进一步统一。',
    risk_off: '防御权重上升，流动性与避险资产的优先级正在抬高。',
  }[band];

  return {
    score,
    band,
    bandText,
    subtitle,
    confidence,
    alerts,
    triggers,
    regime,
  };
}

function deriveIntentProfile(plan, objective) {
  const mode = String(plan?.analysis_mode || 'macro_outlook');
  const modeMeta = getAnalysisModeMeta(mode, '宏观展望');
  const horizon = String(plan?.horizon || '-');
  const focusMarkets = Array.isArray(plan?.focus_markets) ? plan.focus_markets : [];
  const watchDimensions = Array.isArray(plan?.watch_dimensions) ? plan.watch_dimensions : [];
  const queryCount = plan?.search_queries && typeof plan.search_queries === 'object'
    ? Object.keys(plan.search_queries).length
    : 0;

  return {
    mode,
    modeLabel: modeMeta.label,
    modeDescription: modeMeta.description,
    horizon,
    focusMarkets,
    watchDimensions,
    queryCount,
    objective: String(objective || '').trim(),
    focusText: focusMarkets.length ? focusMarkets.join(' / ') : '-',
    dimensionText: watchDimensions.length ? watchDimensions.join(' / ') : '-',
  };
}

function deriveWorkflowStages(steps, loading, result, error, nowMs, flowMeta) {
  const stepMap = new Map((steps || []).map((step) => [step.step, step]));
  const stageIndex = new Map(WORKFLOW_STAGES.map((stage, index) => [stage.key, index]));
  const currentStep = [...(steps || [])].reverse().find((step) => step.status === 'running') || [...(steps || [])].slice(-1)[0] || null;
  const currentIndex = currentStep ? stageIndex.get(currentStep.step) : -1;
  const complete = Boolean(result);

  return WORKFLOW_STAGES.map((stage, index) => {
    const record = stepMap.get(stage.key);
    let status = 'pending';
    let summary = stage.hint;

    if (record) {
      status = record.status || 'pending';
      summary = record.summary || stage.hint;
    } else if (complete) {
      status = 'done';
    } else if (loading && currentIndex >= 0) {
      if (index < currentIndex) status = 'done';
      if (index === currentIndex) status = 'running';
    }

    if (error && !complete) {
      if (record?.status === 'running' || (currentIndex === index && !record?.status)) {
        status = 'error';
      }
    }

    const startedAt = record?.startedAt || (status !== 'pending' ? record?.receivedAt : null);
    const completedAt = record?.completedAt || (status === 'done' ? record?.receivedAt : null);
    const liveElapsedMs = startedAt ? (completedAt || nowMs || startedAt) - startedAt : null;
    const updatedAgoMs = record?.receivedAt ? Math.max(0, (nowMs || record.receivedAt) - record.receivedAt) : null;
    const detailPreview = previewValue(record?.detail, 220);

    return {
      ...stage,
      status,
      summary,
      active: Boolean(currentStep && currentStep.step === stage.key && currentStep.status === 'running'),
      statusLabel: formatStatusLabel(status),
      startedAt,
      completedAt,
      liveElapsedMs,
      elapsedText: formatDurationMs(liveElapsedMs),
      updatedAgoMs,
      updatedText: updatedAgoMs == null ? '-' : `${formatDurationMs(updatedAgoMs)} ago`,
      detailPreview,
      startedText: startedAt ? new Date(startedAt).toLocaleTimeString() : '-',
      completedText: completedAt ? new Date(completedAt).toLocaleTimeString() : '-',
      totalElapsedText: flowMeta?.startedAt ? formatDurationMs((flowMeta.completedAt || nowMs || flowMeta.startedAt) - flowMeta.startedAt) : '-',
    };
  });
}

function badgeTone(tone = 'slate') {
  return {
    slate: 'border-slate-700 bg-slate-800/80 text-slate-300',
    sky: 'border-sky-500/25 bg-sky-500/10 text-sky-300',
    emerald: 'border-emerald-500/25 bg-emerald-500/10 text-emerald-300',
    amber: 'border-amber-500/25 bg-amber-500/10 text-amber-300',
    rose: 'border-rose-500/25 bg-rose-500/10 text-rose-300',
  }[tone];
}

function Badge({ children, tone = 'slate' }) {
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[11px] font-semibold ${badgeTone(tone)}`}>
      {children}
    </span>
  );
}

function ChatBubble({ role, text }) {
  const user = role === 'user';
  return (
    <div className={`flex ${user ? 'justify-end' : 'justify-start'}`}>
      <div
        className={`max-w-[88%] rounded-[22px] border px-4 py-3 shadow-sm ${
          user
            ? 'border-sky-400/20 bg-sky-600 text-white rounded-br-md'
            : 'border-slate-800 bg-slate-950/95 text-slate-300 rounded-bl-md'
        }`}
      >
        <div className={`mb-1 text-[10px] font-black uppercase tracking-[0.2em] ${user ? 'text-sky-100/70' : 'text-slate-500'}`}>
          {user ? 'Objective' : 'Research Desk'}
        </div>
        <div className="whitespace-pre-wrap text-sm leading-relaxed">{text}</div>
      </div>
    </div>
  );
}

function StepCard({ title, summary, detail, status, accent = 'sky', expanded, onToggle, meta }) {
  const accentConfig = {
    sky: {
      dot: 'bg-sky-400',
      ring: 'border-sky-500/20',
      glow: 'from-sky-500/12',
    },
    emerald: {
      dot: 'bg-emerald-400',
      ring: 'border-emerald-500/20',
      glow: 'from-emerald-500/12',
    },
    amber: {
      dot: 'bg-amber-400',
      ring: 'border-amber-500/20',
      glow: 'from-amber-500/12',
    },
  }[accent];

  return (
    <div className={`overflow-hidden rounded-[24px] border ${accentConfig.ring} bg-gradient-to-br ${accentConfig.glow} to-slate-900/90 shadow-[0_24px_70px_-40px_rgba(15,23,42,0.95)]`}>
      <button
        onClick={onToggle}
        className="flex w-full items-start justify-between gap-3 p-3 text-left transition-colors hover:bg-slate-800/25 sm:items-center sm:p-4"
      >
        <div className="flex min-w-0 items-center gap-3">
          <span className={`h-2.5 w-2.5 rounded-full ${accentConfig.dot} ${status === 'running' ? 'animate-pulse' : ''}`} />
          <div className="min-w-0">
            <div className="truncate text-sm font-bold text-slate-100">{title}</div>
            <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">{formatStatusLabel(status)}</div>
          </div>
        </div>
        <div className="text-right">
          <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">耗时</div>
          <div className="text-sm font-black text-slate-100">{meta?.elapsedText || '--:--'}</div>
        </div>
      </button>
      {expanded && (
        <div className="px-3 pb-3 sm:px-4 sm:pb-4">
          <div className="mb-3 rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={status === 'done' ? 'emerald' : status === 'running' ? 'amber' : status === 'error' ? 'rose' : 'slate'}>
                {formatStatusLabel(status)}
              </Badge>
              <Badge tone="slate">{meta?.startedText || '待开始'}</Badge>
              <Badge tone="slate">{meta?.completedText || '未完成'}</Badge>
            </div>
            <div className="mt-3 text-sm font-medium leading-relaxed text-slate-200">{summary || '等待阶段输出'}</div>
            {meta?.detailPreview && (
              <div className="mt-3 rounded-2xl border border-slate-800 bg-slate-900/85 p-3 text-xs leading-6 text-slate-400">
                {meta.detailPreview}
              </div>
            )}
          </div>
          <div className="grid gap-2 sm:grid-cols-3">
            <div className="rounded-2xl border border-slate-800 bg-slate-950/90 p-3">
              <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">Started</div>
              <div className="mt-1 text-xs font-semibold text-slate-200">{meta?.startedText || '-'}</div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-950/90 p-3">
              <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">Updated</div>
              <div className="mt-1 text-xs font-semibold text-slate-200">{meta?.updatedText || '-'}</div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-950/90 p-3">
              <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">Elapsed</div>
              <div className="mt-1 text-xs font-semibold text-slate-200">{meta?.elapsedText || '--:--'}</div>
            </div>
          </div>
          {detail && (
            <pre className="mt-3 max-h-48 overflow-y-auto overflow-x-auto whitespace-pre-wrap rounded-2xl border border-slate-800 bg-slate-950/95 p-4 text-xs leading-6 text-slate-400 sm:max-h-64">
              {typeof detail === 'string' ? detail : JSON.stringify(detail, null, 2)}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}

function MetricCard({ label, value, sub, tone = 'sky' }) {
  const toneMap = {
    sky: 'from-sky-500/14 border-sky-500/20 text-sky-300',
    emerald: 'from-emerald-500/14 border-emerald-500/20 text-emerald-300',
    amber: 'from-amber-500/14 border-amber-500/20 text-amber-300',
    rose: 'from-rose-500/14 border-rose-500/20 text-rose-300',
  };
  return (
    <div className={`rounded-2xl border bg-gradient-to-br ${toneMap[tone]} to-slate-950/95 p-4`}>
      <div className="mb-2 text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">{label}</div>
      <div className="break-words text-base font-black text-slate-100 sm:text-lg">{value}</div>
      {sub && <div className="mt-1 text-xs leading-relaxed text-slate-500">{sub}</div>}
    </div>
  );
}

function RiskGauge({ pulse }) {
  if (!pulse) return null;

  const regimeMeta = getRegimeMeta(pulse.regime);
  const advice = pulse.band === 'risk_off'
    ? {
      title: '应对建议',
      text: '优先控制回撤，保留现金与防御仓位，等待风险信号缓和后再提高进攻性配置。',
    }
    : pulse.band === 'risk_on'
      ? {
        title: '应对建议',
        text: '可逐步提高进攻性仓位，优先关注趋势更强、弹性更高的资产方向。',
      }
      : {
        title: '应对建议',
        text: '当前更适合保持均衡配置，等待驱动信号进一步统一后再做明显倾斜。',
      };
  const detailedInsights = pulse.band === 'risk_off'
    ? [
      `压力分 ${pulse.score}，说明避险需求明显抬头，市场更重视防御和现金流质量。`,
      `当前有 ${pulse.alerts} 条预警、${pulse.triggers} 个触发器，意味着宏观扰动并非单点事件。`,
      `置信度 ${pulse.confidence}% ，结论已经偏清晰，但仍要继续盯住利率、美元和波动率链条。`,
    ]
    : pulse.band === 'risk_on'
      ? [
        `压力分 ${pulse.score}，说明风险偏好仍在扩张，资金更愿意拥抱进攻性资产。`,
        `当前有 ${pulse.alerts} 条预警、${pulse.triggers} 个触发器，整体扰动可控，没有形成系统性压制。`,
        `置信度 ${pulse.confidence}% ，更适合顺着趋势做配置，但仍需防止短线过热回撤。`,
      ]
      : [
        `压力分 ${pulse.score}，说明当前仍处在多空交叉区，方向没有完全统一。`,
        `当前有 ${pulse.alerts} 条预警、${pulse.triggers} 个触发器，部分链条在发酵，但还未形成单边主导。`,
        `置信度 ${pulse.confidence}% ，更适合维持均衡仓位，等关键信号继续确认。`,
      ];
  const tone = pulse.band === 'risk_on' ? 'emerald' : pulse.band === 'risk_off' ? 'rose' : 'amber';
  const gradient = {
    risk_on: '#10b981',
    mixed: '#f59e0b',
    risk_off: '#ef4444',
  }[pulse.band] || '#f59e0b';
  const angle = clamp((Number(pulse.score) || 0) * 3.6, 0, 360);
  const toneClass = {
    risk_on: 'text-emerald-300',
    mixed: 'text-amber-300',
    risk_off: 'text-rose-300',
  }[pulse.band];
  const activeTrack = {
    risk_on: 'from-emerald-400 via-emerald-300 to-amber-300',
    mixed: 'from-emerald-400 via-amber-300 to-rose-400',
    risk_off: 'from-amber-300 via-rose-300 to-rose-500',
  }[pulse.band];

  return (
    <div className="flex h-full flex-col rounded-[28px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.18em] text-slate-300 sm:text-sm">风险状态</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">把宏观状态压缩成一个可视化压力盘，方便快速判断风险偏好是在扩张还是收缩。</div>
        </div>
        <Badge tone={tone}>{pulse.bandText}</Badge>
      </div>
      <div className="flex flex-1 flex-col space-y-5">
        <div className="grid gap-4 xl:grid-cols-[220px_1fr] xl:items-center">
          <div className="relative mx-auto h-40 w-40 shrink-0 sm:h-48 sm:w-48">
            <div
              className="absolute inset-0 rounded-full"
              style={{
                background: `conic-gradient(from 215deg, #10b981 0deg, #f59e0b 135deg, #ef4444 270deg, ${gradient} ${angle}deg, rgba(15,23,42,0.96) ${angle}deg 360deg)`,
              }}
            />
            <div className="absolute inset-[15px] flex flex-col items-center justify-center rounded-full border border-slate-800 bg-slate-950 shadow-inner">
              <div className={`text-4xl font-black tracking-[-0.05em] sm:text-5xl ${toneClass}`}>{Math.round(pulse.score || 0)}</div>
              <div className="mt-2 text-[10px] font-black uppercase tracking-[0.22em] text-slate-500">Pressure</div>
            </div>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={tone}>{regimeMeta.label}</Badge>
              <span className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">置信度 {pulse.confidence}%</span>
              <span className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">预警 {pulse.alerts}</span>
            </div>
            <div className="mt-3 text-sm leading-relaxed text-slate-200">{regimeMeta.description}</div>
            <div className="mt-2 text-xs leading-relaxed text-slate-500">{pulse.subtitle}</div>
            <div className="mt-4 h-2 overflow-hidden rounded-full bg-slate-800">
              <div className={`h-full rounded-full bg-gradient-to-r ${activeTrack}`} style={{ width: `${pulse.score}%` }} />
            </div>
            <div className="mt-2 flex items-center justify-between text-[10px] uppercase tracking-[0.18em] text-slate-500">
              <span>风险扩张</span>
              <span>中性</span>
              <span>风险收缩</span>
            </div>
          </div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">关键信号解读</div>
          <div className="mt-3 space-y-3">
            {detailedInsights.map((item) => (
              <div key={item} className="flex items-start gap-3">
                <span className={`mt-1 h-2.5 w-2.5 rounded-full ${tone === 'emerald' ? 'bg-emerald-400' : tone === 'rose' ? 'bg-rose-400' : 'bg-amber-300'}`} />
                <div className="text-sm leading-relaxed text-slate-300">{item}</div>
              </div>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-3 gap-2 sm:gap-3">
          <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-3">
            <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">状态</div>
            <div className="mt-1 text-sm font-black text-slate-100">{regimeMeta.label}</div>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-3">
            <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">触发器</div>
            <div className="mt-1 text-sm font-black text-slate-100">{pulse.triggers}</div>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-3">
            <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">置信度</div>
            <div className="mt-1 text-sm font-black text-slate-100">{pulse.confidence}%</div>
          </div>
        </div>
        <div className="mt-auto rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">{advice.title}</div>
          <div className="mt-2 text-sm leading-relaxed text-slate-200">{advice.text}</div>
        </div>
      </div>
    </div>
  );
}

function WorkflowRail({ stages, loading, result, error, intent, flowMeta, nowMs }) {
  const currentLabel = loading
    ? (stages.find((stage) => stage.status === 'running') || stages.find((stage) => stage.status === 'pending') || stages[0])?.label
    : result
      ? '报告已生成'
      : error
        ? '流程异常'
        : '等待启动';
  const doneCount = stages.filter((stage) => stage.status === 'done').length;
  const progress = stages.length ? Math.round((doneCount / stages.length) * 100) : 0;
  const activeStage = stages.find((stage) => stage.status === 'running')
    || stages.find((stage) => stage.status === 'pending')
    || stages[0]
    || null;
  const totalElapsedMs = flowMeta?.startedAt
    ? ((flowMeta.completedAt || nowMs || flowMeta.startedAt) - flowMeta.startedAt)
    : null;
  const latestUpdateAt = stages.reduce((acc, stage) => Math.max(acc, stage?.receivedAt || 0), 0);

  return (
    <div className="overflow-hidden rounded-[28px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.18em] text-slate-300 sm:text-sm">Workflow Status</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">页面实时展示当前分析流转到哪一步。</div>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Badge tone={error ? 'rose' : result ? 'emerald' : loading ? 'amber' : 'slate'}>
            {doneCount}/{stages.length}
          </Badge>
          <Badge tone="slate">{totalElapsedMs == null ? '--:--' : formatDurationMs(totalElapsedMs)}</Badge>
        </div>
      </div>

      <div className="mb-4 h-2 overflow-hidden rounded-full bg-slate-800">
        <div
          className={`h-full rounded-full bg-gradient-to-r ${
            error
              ? 'from-rose-400 via-rose-500 to-amber-400'
              : result
                ? 'from-emerald-400 via-sky-400 to-emerald-300'
                : 'from-sky-400 via-amber-300 to-emerald-300'
          }`}
          style={{ width: `${progress}%` }}
        />
      </div>

      <div className="grid gap-3 xl:grid-cols-[1.1fr_0.9fr]">
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={error ? 'rose' : result ? 'emerald' : loading ? 'amber' : 'slate'}>{currentLabel}</Badge>
            {intent?.modeLabel && <Badge tone="sky">{intent.modeLabel}</Badge>}
            {intent?.horizon && <Badge tone="slate">{intent.horizon}</Badge>}
          </div>
          <div className="mt-3 text-base font-black text-slate-50 sm:text-lg">{activeStage?.label || '等待启动'}</div>
          <div className="mt-2 text-sm leading-relaxed text-slate-300">
            {activeStage?.summary || '正在等待第一个阶段输出。'}
          </div>
          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-3">
              <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">Total</div>
              <div className="mt-1 text-sm font-black text-slate-100">{totalElapsedMs == null ? '--:--' : formatDurationMs(totalElapsedMs)}</div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-3">
              <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">Updated</div>
              <div className="mt-1 text-sm font-black text-slate-100">
                {latestUpdateAt ? formatDurationMs(Math.max(0, (nowMs || latestUpdateAt) - latestUpdateAt)) : '--:--'}
              </div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-3">
              <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">Active</div>
              <div className="mt-1 text-sm font-black text-slate-100">{activeStage?.label || '-'}</div>
            </div>
          </div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">Live Snapshot</div>
          <div className="mt-2 max-h-44 space-y-2 overflow-y-auto pr-1 sm:max-h-36">
            {stages.map((stage) => (
              <div key={stage.key} className={`rounded-2xl border px-3 py-2 ${stage.status === 'running' ? 'border-sky-500/20 bg-sky-500/10' : stage.status === 'done' ? 'border-emerald-500/20 bg-emerald-500/10' : stage.status === 'error' ? 'border-rose-500/20 bg-rose-500/10' : 'border-slate-800 bg-slate-900/80'}`}>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-slate-100">{stage.label}</div>
                    <div className="mt-1 max-h-10 overflow-hidden text-xs leading-relaxed text-slate-400">{stage.summary}</div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge tone={stage.status === 'done' ? 'emerald' : stage.status === 'running' ? 'amber' : stage.status === 'error' ? 'rose' : 'slate'}>
                      {stage.statusLabel}
                    </Badge>
                    <span className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">
                      {stage.elapsedText}
                    </span>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="mt-4 max-h-[28rem] overflow-y-auto pr-1 sm:max-h-[36rem]">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          {stages.map((stage) => {
          const tone = stage.status === 'done'
            ? 'emerald'
            : stage.status === 'running'
              ? stage.tone
              : stage.status === 'error'
                ? 'rose'
                : 'slate';
          const line = stage.status === 'done'
            ? 'border-emerald-500/20 bg-emerald-500/10 text-emerald-300'
            : stage.status === 'running'
              ? 'border-sky-500/20 bg-sky-500/10 text-sky-300'
              : stage.status === 'error'
                ? 'border-rose-500/20 bg-rose-500/10 text-rose-300'
                : 'border-slate-800 bg-slate-950/90 text-slate-400';
          return (
            <div key={stage.key} className={`rounded-2xl border p-3 sm:p-4 ${line}`}>
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="text-sm font-black text-slate-50">{stage.label}</div>
                  <div className="mt-1 text-[10px] uppercase tracking-[0.18em] text-slate-500">{stage.key}</div>
                </div>
                <div className="text-right">
                  <Badge tone={tone}>{stage.statusLabel}</Badge>
                  <div className="mt-1 text-[10px] uppercase tracking-[0.16em] text-slate-500">{stage.elapsedText}</div>
                </div>
              </div>
              <div className="mt-3 text-xs leading-relaxed text-slate-400">{stage.summary}</div>
              {stage.detailPreview && (
                <div className="mt-3 rounded-2xl border border-slate-800 bg-slate-950/90 p-3 text-[11px] leading-5 text-slate-500">
                  {stage.detailPreview}
                </div>
              )}
              <div className="mt-3 grid grid-cols-2 gap-2 text-[10px] uppercase tracking-[0.16em] text-slate-500">
                <span>Start {stage.startedText}</span>
                <span className="text-right">Update {stage.completedText === '-' ? stage.startedText : stage.completedText}</span>
              </div>
            </div>
          );
          })}
        </div>
      </div>
    </div>
  );
}

function IntentPanel({ intent }) {
  if (!intent) return null;

  const summaryItems = [
    { label: '模式', value: intent.modeLabel },
    { label: '周期', value: intent.horizon },
    { label: '查询', value: `${intent.queryCount} 项` },
  ];

  return (
    <div className="rounded-[28px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.18em] text-slate-300 sm:text-sm">意图解析</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">把自然语言目标拆成可执行研究意图。</div>
        </div>
        <Badge tone="sky">{intent.modeLabel}</Badge>
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
        <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">Objective</div>
        <div className="mt-2 break-words text-sm leading-relaxed text-slate-200">{intent.objective || '等待输入目标'}</div>
      </div>

      <div className="mt-4 rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
        <div className="grid gap-3 sm:grid-cols-3">
          {summaryItems.map((item) => (
            <div key={item.label} className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">{item.label}</div>
              <div className="mt-2 break-words text-sm font-semibold text-slate-100">{item.value}</div>
            </div>
          ))}
        </div>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">覆盖</div>
          <div className="mt-2 break-words text-sm font-semibold leading-relaxed text-slate-100">{intent.focusText}</div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">维度</div>
          <div className="mt-2 break-words text-sm font-semibold leading-relaxed text-slate-100">{intent.dimensionText}</div>
        </div>
      </div>

      <div className="mt-4 rounded-2xl border border-dashed border-slate-800 bg-slate-950/80 p-4">
        <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">观察维度</div>
        <div className="mt-3 flex flex-wrap gap-2">
          {(intent.watchDimensions || []).length ? intent.watchDimensions.map((item) => (
            <Badge key={item} tone="amber">{item}</Badge>
          )) : <span className="text-xs text-slate-500">解析中</span>}
        </div>
      </div>
    </div>
  );
}

function DecisionFrame({ result, plan, pulse, intent }) {
  if (!result?.llm_view) return null;

  const actionMeta = getActionMeta(result.llm_view.action);
  const riskMeta = getRiskLevelMeta(result.llm_view.risk_level);
  const regimeMeta = getRegimeMeta(result.llm_view.regime);
  const modeMeta = getAnalysisModeMeta(plan?.analysis_mode, intent?.modeLabel || '-');
  const actionTone = result.llm_view.action === 'buy' ? 'emerald' : result.llm_view.action === 'sell' ? 'rose' : 'amber';
  const modeLabel = modeMeta.label;
  const horizonLabel = plan?.horizon || intent?.horizon || '-';
  const regimeLabel = regimeMeta.label;
  const riskLabel = riskMeta.label;
  const confidencePct = Math.round((result.llm_view.confidence || 0) * 100);

  return (
    <div className="rounded-[28px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.18em] text-slate-300 sm:text-sm">决策结论</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">把裁决、风格、风险与置信度压成一张最终结论卡。</div>
        </div>
        <Badge tone={actionTone}>{actionMeta.label}</Badge>
      </div>

      <div className="space-y-4">
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="sky">{regimeMeta.label}</Badge>
            <Badge tone={pulse?.band === 'risk_off' ? 'rose' : pulse?.band === 'risk_on' ? 'emerald' : 'amber'}>
              风险分 {pulse?.score ?? '-'}
            </Badge>
            <span className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">
              置信度 {confidencePct}%
            </span>
          </div>
          <div className="mt-3 text-sm leading-relaxed text-slate-200">{result.llm_view.narrative || '-'}</div>
          <div className="mt-3 rounded-2xl border border-slate-800 bg-slate-900/70 p-3 text-xs leading-6 text-slate-400">
            {regimeMeta.label}：{regimeMeta.description}
          </div>
          <div className="mt-4 h-2 overflow-hidden rounded-full bg-slate-800">
            <div
              className={`h-full rounded-full bg-gradient-to-r ${
                result.llm_view.action === 'buy'
                  ? 'from-emerald-400 via-sky-400 to-emerald-300'
                  : result.llm_view.action === 'sell'
                    ? 'from-amber-300 via-rose-400 to-rose-500'
                    : 'from-emerald-300 via-amber-300 to-slate-500'
              }`}
              style={{ width: `${clamp((Number(result.llm_view.confidence) || 0) * 100, 20, 100)}%` }}
            />
          </div>
          <div className="mt-2 flex items-center justify-between text-[10px] uppercase tracking-[0.18em] text-slate-500">
            <span>低置信</span>
            <span>中间区</span>
            <span>高置信</span>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-gradient-to-br from-slate-950 via-slate-950 to-slate-900/95 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">策略摘要</div>
              <div className="mt-2 text-lg font-black text-slate-50">{actionMeta.label}</div>
              <div className="mt-1 text-xs leading-relaxed text-slate-500">{actionMeta.description}</div>
            </div>
            <Badge tone={actionTone}>{confidencePct}% 置信度</Badge>
          </div>

          <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">模式</div>
              <div className="mt-2 break-words text-base font-black text-slate-100">{modeLabel}</div>
              <div className="mt-1 text-xs leading-relaxed text-slate-500">{modeMeta.description}</div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">周期</div>
              <div className="mt-2 text-base font-black text-slate-100">{horizonLabel}</div>
              <div className="mt-1 text-xs leading-relaxed text-slate-500">本次判断覆盖的观察窗口。</div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">市场状态</div>
              <div className="mt-2 break-words text-sm font-black text-slate-100">{regimeLabel}</div>
              <div className="mt-1 text-xs leading-relaxed text-slate-500">{regimeMeta.description}</div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">风险等级</div>
              <div className="mt-2 text-sm font-black text-slate-100">{riskLabel}</div>
              <div className="mt-1 text-xs leading-relaxed text-slate-500">{riskMeta.description}</div>
            </div>
          </div>

          <div className="mt-3 rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
            <div className="mb-3 flex items-center justify-between gap-3">
              <span className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">压力分</span>
              <span className="text-sm font-black text-slate-100">{pulse?.score ?? '-'} / 100</span>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-slate-800">
              <div
                className={`h-full rounded-full bg-gradient-to-r ${
                  pulse?.band === 'risk_on'
                    ? 'from-emerald-400 via-sky-400 to-emerald-300'
                    : pulse?.band === 'risk_off'
                      ? 'from-amber-300 via-rose-400 to-rose-500'
                      : 'from-emerald-300 via-amber-300 to-slate-500'
                }`}
                style={{ width: `${clamp(Number(pulse?.score) || 0, 12, 100)}%` }}
              />
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <Badge tone={pulse?.band === 'risk_off' ? 'rose' : pulse?.band === 'risk_on' ? 'emerald' : 'amber'}>
                {pulse?.bandText || '中性 / 等待确认'}
              </Badge>
              <Badge tone="slate">{confidencePct}% 置信度</Badge>
              <Badge tone="slate">{riskMeta.short}</Badge>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function DriverStrip({ drivers }) {
  const items = DRIVER_ORDER.map((key) => {
    const item = drivers?.[key];
    return {
      key,
      label: DRIVER_LABELS[key] || key,
      price: item?.price,
      change: item?.change,
      trend: item?.trend || [],
      hasData: item?.price != null,
    };
  });

  const supportCount = items.filter((item) => item.hasData && Number(item.change) > 0).length;
  const pressureCount = items.filter((item) => item.hasData && Number(item.change) < 0).length;
  const neutralCount = items.filter((item) => !item.hasData || Number(item.change) === 0).length;

  return (
    <div className="flex h-full flex-col rounded-[24px] border border-slate-800 bg-slate-900/90 p-4 shadow-[0_24px_60px_-40px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center gap-3">
        <div className="text-xs font-black uppercase tracking-[0.18em] text-slate-400 sm:text-sm">市场驱动</div>
        <div className="h-px flex-1 bg-slate-800" />
      </div>
      <div className="mb-4 rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500">驱动解读</div>
            <div className="mt-2 text-sm leading-relaxed text-slate-300">把主要资产的短线方向压成一张概览，方便快速判断当前市场偏向风险扩张还是风险压制。</div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Badge tone="emerald">偏强 {supportCount}</Badge>
            <Badge tone="rose">压制 {pressureCount}</Badge>
            <Badge tone="slate">中性 {neutralCount}</Badge>
          </div>
        </div>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {items.map((item) => {
          const positive = item.hasData && Number(item.change) > 0;
          const negative = item.hasData && Number(item.change) < 0;
          const path = buildSparklinePath(item.trend);
          const statusText = !item.hasData ? '暂无数据' : positive ? '偏强支撑' : negative ? '风险压制' : '中性';
          const changeClass = positive
            ? 'border-emerald-500/20 bg-emerald-500/10 text-emerald-300'
            : negative
              ? 'border-rose-500/20 bg-rose-500/10 text-rose-300'
              : 'border-slate-700 bg-slate-800/70 text-slate-400';
          const glowClass = positive
            ? 'from-emerald-500/10'
            : negative
              ? 'from-rose-500/10'
              : 'from-slate-500/8';

          return (
            <div
              key={item.key}
              className={`rounded-[22px] border border-slate-800 bg-gradient-to-br ${glowClass} to-slate-950/95 p-4 shadow-sm`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0 flex-1">
                  <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">{item.key}</div>
                  <div className="mt-1 truncate text-sm font-bold text-slate-200">{item.label}</div>
                </div>
                <div className={`shrink-0 rounded-full border px-2.5 py-1 text-[10px] font-black uppercase tracking-[0.14em] ${changeClass}`}>
                  {formatSignedPct(item.change)}
                </div>
              </div>

              <div className="mt-4 flex items-end justify-between gap-3">
                <div className="min-w-0">
                  <div className="truncate text-2xl font-black tracking-[-0.04em] text-slate-50">
                    {item.hasData ? formatDriverPrice(item.price) : '--'}
                  </div>
                  <div className="mt-1 text-[11px] text-slate-500">最新驱动价格</div>
                </div>
                <div className="shrink-0 text-right">
                  <div className={`max-w-[9rem] text-xs font-bold ${positive ? 'text-emerald-300' : negative ? 'text-rose-300' : 'text-slate-400'}`}>
                    {statusText}
                  </div>
                  <div className="mt-1 text-[10px] uppercase tracking-[0.16em] text-slate-600">5日信号</div>
                </div>
              </div>

              <div className="mt-4 rounded-2xl border border-slate-800 bg-slate-900/85 p-3">
                {path ? (
                  <svg viewBox="0 0 120 34" className="h-14 w-full">
                    <defs>
                      <linearGradient id={`spark-${item.key}`} x1="0" x2="1" y1="0" y2="0">
                        <stop offset="0%" stopColor={positive ? '#34d399' : negative ? '#f87171' : '#94a3b8'} stopOpacity="0.2" />
                        <stop offset="100%" stopColor={positive ? '#10b981' : negative ? '#ef4444' : '#64748b'} stopOpacity="0.9" />
                      </linearGradient>
                    </defs>
                    <path d={path.area} fill={`url(#spark-${item.key})`} opacity="0.18" />
                    <path d={path.line} fill="none" stroke={`url(#spark-${item.key})`} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
                    <circle
                      cx={path.lastPoint?.[0] ?? 120}
                      cy={path.lastPoint?.[1] ?? 17}
                      r="2.8"
                      fill={positive ? '#34d399' : negative ? '#f87171' : '#94a3b8'}
                    />
                  </svg>
                ) : (
                  <div className="flex h-14 items-center justify-center rounded-xl bg-slate-900/80 text-[11px] text-slate-600">
                    {item.hasData ? '暂无轨迹' : '等待数据'}
                  </div>
                )}
              </div>

              <div className="mt-3 flex items-center justify-between gap-3 text-[10px] uppercase tracking-[0.18em] text-slate-500">
                <span>5日轨迹</span>
                <span className="max-w-[11rem] truncate text-right">{statusText}</span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function AlertPanel({ alerts }) {
  return (
    <div className="rounded-[24px] border border-amber-500/18 bg-gradient-to-br from-amber-500/10 to-slate-900/95 p-4 shadow-[0_20px_60px_-40px_rgba(245,158,11,0.55)] sm:p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.18em] text-amber-300 sm:text-sm">Chain Alerts</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">跨市场联动预警信号，优先看源头资产的变化。</div>
        </div>
        <Badge tone="amber">{alerts?.length || 0} 条</Badge>
      </div>
      {alerts?.length ? (
        <div className="space-y-3">
          {alerts.map((item, idx) => (
            <div key={idx} className="rounded-2xl border border-amber-500/12 bg-slate-950/95 p-4">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="amber">{item.source}</Badge>
                <span className={`text-xs font-bold ${item.change > 0 ? 'text-emerald-300' : 'text-rose-300'}`}>
                  {item.change > 0 ? '+' : ''}{Number(item.change).toFixed(1)}%
                </span>
              </div>
              <div className="mt-3 text-sm leading-relaxed text-slate-200">{item.logic}</div>
              <div className="mt-3 flex flex-wrap gap-2">
                {(item.positive || []).map((value) => <Badge key={`${idx}-p-${value}`} tone="emerald">正向 {value}</Badge>)}
                {(item.negative || []).map((value) => <Badge key={`${idx}-n-${value}`} tone="rose">反向 {value}</Badge>)}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-950/90 p-4 text-sm text-slate-500">
          当前没有明显的连锁反应预警。
        </div>
      )}
    </div>
  );
}

function ThesisSpecPanel({ thesisSpec }) {
  if (!thesisSpec || typeof thesisSpec !== 'object') return null;

  const keyDrivers = Array.isArray(thesisSpec.key_drivers) ? thesisSpec.key_drivers : [];
  const invalidations = Array.isArray(thesisSpec.invalidations) ? thesisSpec.invalidations : [];
  const targetAssets = Array.isArray(thesisSpec.target_assets) ? thesisSpec.target_assets : [];
  const monitorSignals = Array.isArray(thesisSpec.monitor_signals) ? thesisSpec.monitor_signals : [];

  if (
    !thesisSpec.core_thesis
    && !thesisSpec.expected_path
    && !keyDrivers.length
    && !invalidations.length
    && !targetAssets.length
    && !monitorSignals.length
  ) {
    return null;
  }

  return (
    <div className="rounded-[24px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_24px_60px_-40px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.2em] text-sky-400">Thesis Spec</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">把结论压成结构化命题，便于后续 replay、critic 和事后验证。</div>
        </div>
        {thesisSpec.thesis_type ? <Badge tone="sky">{thesisSpec.thesis_type}</Badge> : null}
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4 sm:col-span-2">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">核心命题</div>
          <div className="mt-2 text-sm leading-relaxed text-slate-200">{thesisSpec.core_thesis || '-'}</div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">传导路径</div>
          <div className="mt-2 text-xs leading-6 text-slate-400">{thesisSpec.expected_path || '-'}</div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">观察窗口</div>
          <div className="mt-2 text-sm font-semibold text-slate-100">{thesisSpec.time_window || '-'}</div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">关键驱动</div>
          <div className="mt-2 flex flex-wrap gap-2">
            {keyDrivers.length ? keyDrivers.map((item) => <Badge key={item} tone="emerald">{item}</Badge>) : <span className="text-xs text-slate-500">-</span>}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">目标资产</div>
          <div className="mt-2 flex flex-wrap gap-2">
            {targetAssets.length ? targetAssets.map((item) => <Badge key={item} tone="sky">{item}</Badge>) : <span className="text-xs text-slate-500">-</span>}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">证伪条件</div>
          <div className="mt-2 space-y-2">
            {invalidations.length ? invalidations.map((item) => (
              <div key={item} className="text-xs leading-6 text-slate-400">{item}</div>
            )) : <span className="text-xs text-slate-500">-</span>}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">监控信号</div>
          <div className="mt-2 space-y-2">
            {monitorSignals.length ? monitorSignals.map((item) => (
              <div key={item} className="text-xs leading-6 text-slate-400">{item}</div>
            )) : <span className="text-xs text-slate-500">-</span>}
          </div>
        </div>
      </div>
    </div>
  );
}

function MacroPanel({ macro }) {
  const entries = Object.entries(macro || {}).filter(([, value]) => value);
  if (!entries.length) return null;

  return (
    <div className="rounded-[24px] border border-slate-800 bg-slate-900/90 p-4 shadow-[0_24px_60px_-40px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center justify-between">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.18em] text-slate-300 sm:text-sm">Macro Snapshots</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">核心情报压缩视图，快速看政策、流动性和外部扰动。</div>
        </div>
        <Badge tone="slate">{entries.length} 维</Badge>
      </div>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {entries.map(([key, value]) => (
          <div key={key} className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
            <div className="mb-2 text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">{key}</div>
            <div className="text-xs leading-6 text-slate-400">{String(value).slice(0, 280) || '无'}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function InsightList({ title, items, tone, emptyText, renderItem }) {
  return (
    <div className="rounded-[24px] border border-slate-800 bg-slate-900/90 p-4 shadow-[0_24px_60px_-40px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center justify-between">
        <div className={`text-sm font-black uppercase tracking-[0.18em] ${
          tone === 'sky' ? 'text-sky-300' : tone === 'amber' ? 'text-amber-300' : 'text-slate-300'
        }`}>
          {title}
        </div>
        <Badge tone={tone}>{items?.length || 0}</Badge>
      </div>
      {items?.length ? (
        <div className="space-y-3">
          {items.map(renderItem)}
        </div>
      ) : (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-950/90 p-4 text-sm text-slate-500">
          {emptyText}
        </div>
      )}
    </div>
  );
}

function EtfBucket({ title, items, tone }) {
  const titleTone = tone === 'good'
    ? 'text-emerald-400'
    : tone === 'warn'
      ? 'text-amber-400'
      : 'text-rose-400';
  const badgeToneName = tone === 'good' ? 'emerald' : tone === 'warn' ? 'amber' : 'rose';
  const borderClass = tone === 'good'
    ? 'border-emerald-500/18'
    : tone === 'warn'
      ? 'border-amber-500/18'
      : 'border-rose-500/18';
  const glow = tone === 'good'
    ? 'from-emerald-500/10'
    : tone === 'warn'
      ? 'from-amber-500/10'
      : 'from-rose-500/10';

  return (
    <div className={`rounded-[24px] border ${borderClass} bg-gradient-to-br ${glow} to-slate-900/95 p-4 shadow-[0_24px_60px_-40px_rgba(15,23,42,0.95)]`}>
      <div className="mb-4 flex items-center justify-between gap-3">
        <h3 className={`text-xs font-black uppercase tracking-[0.18em] ${titleTone}`}>{title}</h3>
        <Badge tone={badgeToneName}>{items?.length || 0} 项</Badge>
      </div>
      <div className="space-y-3">
        {items?.length ? items.map((item, i) => (
          <div key={i} className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4 shadow-sm">
            <div className="flex items-center justify-between gap-3">
              <div>
                <div className="text-base font-black text-slate-100">{item.symbol}</div>
                <div className="mt-1 text-xs font-semibold text-slate-300">{item.name}</div>
              </div>
              <Badge tone="slate">{item.market}</Badge>
            </div>
            <div className="mt-3 text-xs leading-relaxed text-slate-500">{item.reason}</div>
          </div>
        )) : <div className="text-xs text-slate-600">无结果</div>}
      </div>
    </div>
  );
}

function ArchiveSummaryPanel({ summary, evidenceCards, intelligenceMessages, eventClusters }) {
  const messageCount = summary?.message_count ?? intelligenceMessages.length;
  const evidenceCount = summary?.evidence_count ?? evidenceCards.length;
  const eventClusterCount = summary?.event_cluster_count ?? eventClusters.length;
  const multiSourceEventCount = summary?.multi_source_event_count ?? eventClusters.filter((item) => item?.is_multi_source).length;
  const newMessageCount = summary?.new_message_count;
  const newEvidenceCount = summary?.new_evidence_count;
  const categoryTags = Array.from(new Set(
    (summary?.top_categories?.length ? summary.top_categories : evidenceCards.map((item) => item.category))
      .map((item) => getArchiveCategoryMeta(item).label),
  )).slice(0, 6);

  if (!messageCount && !evidenceCount && !newMessageCount && !newEvidenceCount) {
    return null;
  }

  return (
    <div className="rounded-[24px] border border-slate-800 bg-gradient-to-br from-slate-950 via-slate-950 to-slate-900/95 p-4 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.2em] text-sky-400">Archive Snapshot</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">这次研究沉淀了多少条情报、多少张证据卡，以及归档覆盖了哪些类别。</div>
        </div>
        <div className="flex flex-wrap gap-2">
          {categoryTags.map((item) => <Badge key={item} tone="slate">{item}</Badge>)}
        </div>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">归档情报</div>
          <div className="mt-2 text-2xl font-black text-slate-50">{messageCount}</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">和本次 run 关联的情报消息总数</div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">证据卡</div>
          <div className="mt-2 text-2xl font-black text-slate-50">{evidenceCount}</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">压缩后的可解释证据单元</div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">新增消息</div>
          <div className="mt-2 text-2xl font-black text-emerald-300">{newMessageCount ?? '-'}</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">本次新写入 archive 的情报条数</div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">新增证据</div>
          <div className="mt-2 text-2xl font-black text-amber-300">{newEvidenceCount ?? '-'}</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">本次新增生成的证据卡数量</div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4">
          <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">事件簇</div>
          <div className="mt-2 text-2xl font-black text-sky-300">{eventClusterCount}</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">其中多来源交叉验证 {multiSourceEventCount}</div>
        </div>
      </div>
    </div>
  );
}

function EventClusterPanel({ clusters }) {
  const items = sortEventClusters(clusters).slice(0, 8);

  if (!items.length) {
    return null;
  }

  return (
    <div className="rounded-[24px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.2em] text-sky-300">Event Clusters</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">把重复消息压成事件簇，优先看“一个事件有多少来源、多少条消息”。</div>
        </div>
        <Badge tone="sky">{items.length}</Badge>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        {items.map((cluster) => {
          const categoryMeta = getArchiveCategoryMeta(cluster.category);
          const directionMeta = getEvidenceDirectionMeta(cluster.direction);
          const eventTypeMeta = getEventTypeMeta(cluster.event_type);
          return (
            <div key={cluster.cluster_key || cluster.title} className="rounded-[22px] border border-slate-800 bg-slate-950/95 p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="slate">{categoryMeta.label}</Badge>
                    <Badge tone={directionMeta.tone}>{directionMeta.label}</Badge>
                    {cluster.event_type ? <Badge tone={eventTypeMeta.tone}>{eventTypeMeta.label}</Badge> : null}
                    {cluster.feedback_rank_label ? <Badge tone="emerald">{cluster.feedback_rank_label}</Badge> : null}
                    {cluster.is_multi_source ? <Badge tone="amber">多来源共振</Badge> : <Badge tone="slate">单来源延展</Badge>}
                  </div>
                  <div className="mt-3 text-base font-black leading-snug text-slate-50">{cluster.title}</div>
                  <div className="mt-2 text-xs leading-6 text-slate-400">{cluster.summary || '暂无事件摘要'}</div>
                </div>
                <div className="grid gap-2 text-right">
                  <div className="rounded-2xl border border-slate-800 bg-slate-900/80 px-3 py-2">
                    <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">消息</div>
                    <div className="mt-1 text-sm font-black text-slate-100">{cluster.message_count || 0}</div>
                  </div>
                  <div className="rounded-2xl border border-slate-800 bg-slate-900/80 px-3 py-2">
                    <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">来源</div>
                    <div className="mt-1 text-sm font-black text-slate-100">{cluster.source_count || 0}</div>
                  </div>
                </div>
              </div>

              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                  <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">来源列表</div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {(cluster.sources || []).slice(0, 5).map((source) => (
                      <Badge key={`${cluster.cluster_key}-${source}`} tone="sky">{source}</Badge>
                    ))}
                  </div>
                </div>
                <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                  <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">关键词</div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {(cluster.sample_terms || []).slice(0, 6).map((term) => (
                      <Badge key={`${cluster.cluster_key}-${term}`} tone="slate">{term}</Badge>
                    ))}
                  </div>
                </div>
              </div>

              {(cluster.asset_scope?.length || cluster.regime_tags?.length) ? (
                <div className="mt-4 flex flex-wrap gap-2">
                  {(cluster.asset_scope || []).slice(0, 4).map((item) => (
                    <Badge key={`${cluster.cluster_key}-asset-${item}`} tone="emerald">{getAssetScopeLabel(item)}</Badge>
                  ))}
                  {(cluster.regime_tags || []).slice(0, 3).map((item) => (
                    <Badge key={`${cluster.cluster_key}-regime-${item}`} tone="rose">{getRegimeMeta(item).label}</Badge>
                  ))}
                </div>
              ) : null}

              {cluster.feedback_summary ? (
                <div className="mt-4 rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                  <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">历史排序偏置</div>
                  <div className="mt-2 text-xs leading-6 text-slate-400">
                    {cluster.feedback_summary} | 综合权重 x{Number(cluster.feedback_rank_score || 1).toFixed(2)}
                  </div>
                </div>
              ) : null}

              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-[11px] text-slate-500">
                <div>最新出现：{formatDateTime(cluster.latest_seen_at)}</div>
                <div>首次出现：{formatDateTime(cluster.first_seen_at)}</div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function EvidenceDeck({ evidenceCards }) {
  const cards = sortEvidenceCards(evidenceCards);

  return (
    <div className="rounded-[24px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.2em] text-emerald-400">Evidence Cards</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">把原始情报压成更容易给 Agent 和人同时消费的证据块。</div>
        </div>
        <Badge tone="emerald">{cards.length}</Badge>
      </div>

      {cards.length ? (
        <div className="max-h-[44rem] overflow-y-auto pr-1">
          <div className="grid gap-4 lg:grid-cols-2">
            {cards.map((card) => {
              const categoryMeta = getArchiveCategoryMeta(card.category);
              const directionMeta = getEvidenceDirectionMeta(card.direction);
              const eventTypeMeta = getEventTypeMeta(card.event_type);
              const statementTypeMeta = getStatementTypeMeta(card.statement_type);
              const sourceTierMeta = getSourceTierMeta(card.source_tier);
              const strengthPct = Math.round((Number(card.strength) || 0) * 100);
              const confidencePct = Math.round((Number(card.confidence) || 0) * 100);
              const credibilityPct = Math.round((Number(card.credibility_score) || 0) * 100);
              const freshnessPct = Math.round((Number(card.freshness_score) || 0) * 100);
              return (
                <div key={card.id || `${card.category}-${card.title}`} className="rounded-[22px] border border-slate-800 bg-slate-950/95 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone="slate">{categoryMeta.label}</Badge>
                        <Badge tone={directionMeta.tone}>{directionMeta.label}</Badge>
                        {card.event_type ? <Badge tone={eventTypeMeta.tone}>{eventTypeMeta.label}</Badge> : null}
                        {card.statement_type ? <Badge tone={statementTypeMeta.tone}>{statementTypeMeta.label}</Badge> : null}
                        {card.source_tier ? <Badge tone={sourceTierMeta.tone}>{sourceTierMeta.label}</Badge> : null}
                        {card.feedback_rank_label ? <Badge tone="emerald">{card.feedback_rank_label}</Badge> : null}
                      </div>
                      <div className="mt-3 text-base font-black leading-snug text-slate-50">{card.title}</div>
                      <div className="mt-2 text-sm leading-relaxed text-slate-300">{card.claim}</div>
                    </div>
                    <div className="grid shrink-0 gap-2 text-right">
                      <div className="rounded-2xl border border-slate-800 bg-slate-900/80 px-3 py-2">
                        <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">强度</div>
                        <div className="mt-1 text-sm font-black text-slate-100">{strengthPct}%</div>
                      </div>
                      <div className="rounded-2xl border border-slate-800 bg-slate-900/80 px-3 py-2">
                        <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">置信</div>
                        <div className="mt-1 text-sm font-black text-slate-100">{confidencePct}%</div>
                      </div>
                      <div className="rounded-2xl border border-slate-800 bg-slate-900/80 px-3 py-2">
                        <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">可信</div>
                        <div className="mt-1 text-sm font-black text-slate-100">{credibilityPct}%</div>
                      </div>
                      <div className="rounded-2xl border border-slate-800 bg-slate-900/80 px-3 py-2">
                        <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">新鲜</div>
                        <div className="mt-1 text-sm font-black text-slate-100">{freshnessPct}%</div>
                      </div>
                    </div>
                  </div>

                  <div className="mt-4 grid gap-3 sm:grid-cols-2">
                    <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                      <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">核心事实</div>
                      <div className="mt-2 text-xs leading-6 text-slate-300">{card.core_fact || card.claim || '暂无核心事实'}</div>
                    </div>
                    <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                      <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">市场解读</div>
                      <div className="mt-2 text-xs leading-6 text-slate-400">{card.market_interpretation || card.why_it_matters || categoryMeta.description}</div>
                    </div>
                    <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                      <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">为什么重要</div>
                      <div className="mt-2 text-xs leading-6 text-slate-400">{card.why_it_matters || categoryMeta.description}</div>
                    </div>
                    <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                      <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">证伪条件</div>
                      <div className="mt-2 text-xs leading-6 text-slate-400">{card.invalidation_hint || '暂无证伪条件说明'}</div>
                    </div>
                  </div>

                  <div className="mt-3 grid gap-3 xl:grid-cols-3">
                    <div className="rounded-2xl border border-slate-800 bg-slate-900/55 p-3">
                      <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">事实拆分</div>
                      <div className="mt-2 space-y-1">
                        {(card.fact_points || []).length ? card.fact_points.map((value) => (
                          <div key={`${card.id || card.title}-fact-${value}`} className="text-xs leading-6 text-slate-300">{value}</div>
                        )) : <div className="text-xs leading-6 text-slate-500">暂无单独事实点</div>}
                      </div>
                    </div>
                    <div className="rounded-2xl border border-slate-800 bg-slate-900/55 p-3">
                      <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">解读拆分</div>
                      <div className="mt-2 space-y-1">
                        {(card.interpretation_points || []).length ? card.interpretation_points.map((value) => (
                          <div key={`${card.id || card.title}-interpret-${value}`} className="text-xs leading-6 text-slate-400">{value}</div>
                        )) : <div className="text-xs leading-6 text-slate-500">暂无单独解读点</div>}
                      </div>
                    </div>
                    <div className="rounded-2xl border border-slate-800 bg-slate-900/55 p-3">
                      <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">情绪拆分</div>
                      <div className="mt-2 space-y-1">
                        {(card.sentiment_points || []).length ? card.sentiment_points.map((value) => (
                          <div key={`${card.id || card.title}-sentiment-${value}`} className="text-xs leading-6 text-slate-400">{value}</div>
                        )) : <div className="text-xs leading-6 text-slate-500">暂无明显情绪点</div>}
                      </div>
                    </div>
                  </div>

                  <div className="mt-4 flex flex-wrap items-center gap-2">
                    {card.feedback_summary ? (
                      <Badge tone="emerald">综合权重 x{Number(card.feedback_rank_score || 1).toFixed(2)}</Badge>
                    ) : null}
                    {(card.asset_scope || []).slice(0, 4).map((asset) => (
                      <Badge key={`${card.id || card.title}-scope-${asset}`} tone="emerald">{getAssetScopeLabel(asset)}</Badge>
                    ))}
                    {(card.regime_tags || []).slice(0, 3).map((item) => (
                      <Badge key={`${card.id || card.title}-regime-${item}`} tone="rose">{getRegimeMeta(item).label}</Badge>
                    ))}
                    {(card.impacted_assets || []).slice(0, 6).map((asset) => (
                      <Badge key={`${card.id || card.title}-${asset}`} tone="sky">{asset}</Badge>
                    ))}
                    {card.source_message_ids?.length ? (
                      <Badge tone="amber">关联消息 {card.source_message_ids.length}</Badge>
                    ) : (
                      <Badge tone="slate">暂无直接消息映射</Badge>
                    )}
                    {card.cross_source_count ? (
                      <Badge tone="emerald">交叉来源 {card.cross_source_count}</Badge>
                    ) : null}
                    {card.evidence_basis ? (
                      <Badge tone="slate">{({'quantitative_computation':'量化计算','price_action':'价格行为','causal_chain':'因果链','multi_source_cluster':'多源聚类','official_release':'官方发布','ai_summary':'AI摘要','media_report':'媒体报道','analysis_summary':'分析摘要'})[card.evidence_basis] || String(card.evidence_basis).replace(/_/g, ' ')}</Badge>
                    ) : null}
                  </div>
                  {card.uncertainty_flags?.length ? (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {card.uncertainty_flags.map((flag) => (
                        <Badge key={`${card.id || card.title}-flag-${flag}`} tone="amber">{getUncertaintyFlagLabel(flag)}</Badge>
                      ))}
                    </div>
                  ) : null}
                  {card.rumor_flags?.length ? (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {card.rumor_flags.map((flag) => (
                        <Badge key={`${card.id || card.title}-rumor-${flag}`} tone="rose">{flag}</Badge>
                      ))}
                    </div>
                  ) : null}
                  {card.category === 'quantitative_signal' && card.payload?.metrics ? (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {Object.entries(card.payload.metrics).filter(([, v]) => v != null).map(([k, v]) => (
                        <Badge key={`${card.id || card.title}-m-${k}`} tone="sky">{`${k}: ${typeof v === 'number' ? v.toFixed(2) : v}`}</Badge>
                      ))}
                    </div>
                  ) : null}
                  {card.sentiment_snapshot ? (
                    <div className="mt-3 text-[11px] leading-6 text-slate-400">{card.sentiment_snapshot}</div>
                  ) : null}
                  {card.feedback_summary ? (
                    <div className="mt-3 text-[11px] leading-6 text-slate-500">{card.feedback_summary}</div>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>
      ) : (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-950/90 p-4 text-sm text-slate-500">
          当前没有可展示的证据卡。
        </div>
      )}
    </div>
  );
}

function ArchivedIntelligenceFeed({ messages }) {
  const items = (messages || []).slice(0, 24);

  return (
    <div className="rounded-[24px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.2em] text-sky-400">Archived Intelligence</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">回看当前 run 关联到的原始消息，方便核查结论到底基于什么。</div>
        </div>
        <Badge tone="sky">{messages?.length || 0}</Badge>
      </div>

      {items.length ? (
        <div className="max-h-[44rem] space-y-3 overflow-y-auto pr-1">
          {items.map((message) => {
            const categoryMeta = getArchiveCategoryMeta(message.category);
            return (
              <div key={message.id || `${message.source_type}-${message.title}`} className="rounded-[22px] border border-slate-800 bg-slate-950/95 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="slate">{message.source_name || '未知来源'}</Badge>
                      <Badge tone="sky">{getSourceTypeLabel(message.source_type)}</Badge>
                      <Badge tone="amber">{categoryMeta.label}</Badge>
                    </div>
                    <div className="mt-3 text-sm font-black leading-snug text-slate-100">{message.title || '无标题消息'}</div>
                    {message.query_text && (
                      <div className="mt-2 text-[11px] leading-relaxed text-slate-500">查询词：{message.query_text}</div>
                    )}
                    <div className="mt-2 text-xs leading-6 text-slate-400">{message.summary || message.content || '暂无摘要'}</div>
                  </div>
                  <div className="text-right">
                    <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">抓取时间</div>
                    <div className="mt-1 text-xs font-semibold text-slate-300">{formatDateTime(message.fetched_at)}</div>
                    <div className="mt-2 text-[10px] uppercase tracking-[0.16em] text-slate-500">发布时间</div>
                    <div className="mt-1 text-xs font-semibold text-slate-300">{formatDateTime(message.published_at)}</div>
                  </div>
                </div>

                <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                  <div className="text-[11px] leading-relaxed text-slate-500">{categoryMeta.description}</div>
                  {message.url ? (
                    <a
                      href={message.url}
                      target="_blank"
                      rel="noreferrer"
                      className="rounded-full border border-slate-700 px-3 py-1.5 text-[11px] font-semibold text-slate-300 transition-colors hover:border-slate-500 hover:text-white"
                    >
                      查看原文
                    </a>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-950/90 p-4 text-sm text-slate-500">
          当前没有关联的归档情报消息。
        </div>
      )}
    </div>
  );
}

function HistoryComparisonPanel({ comparison }) {
  if (!comparison?.target) return null;

  return (
    <div className="rounded-[24px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.2em] text-sky-400">History Comparison</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">把当前 run 放回历史序列里看，避免每次都把结论当孤立事件。</div>
        </div>
        <Badge tone="sky">{comparison.distribution?.sample_size || 0} 样本</Badge>
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4 text-sm leading-relaxed text-slate-300">
        {comparison.summary || '暂无历史对比摘要'}
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-2">
        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">最近结论</div>
            <Badge tone="slate">{comparison.recent_runs?.length || 0}</Badge>
          </div>
          <div className="space-y-3">
            {(comparison.recent_runs || []).length ? comparison.recent_runs.map((item) => (
              <div key={item.id} className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm font-bold text-slate-100">#{item.id} {item.analysis_mode || '-'}</div>
                  <div className="flex flex-wrap gap-2">
                    <Badge tone={item.action === 'buy' ? 'emerald' : item.action === 'sell' ? 'rose' : 'amber'}>{getActionMeta(item.action).short}</Badge>
                    <Badge tone="slate">{getRegimeMeta(item.regime).label}</Badge>
                  </div>
                </div>
                <div className="mt-2 text-xs leading-relaxed text-slate-400">{item.summary || item.objective || '-'}</div>
                <div className="mt-2 text-[11px] text-slate-500">{formatDateTime(item.created_at)}</div>
              </div>
            )) : (
              <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/60 p-4 text-sm text-slate-500">暂无最近历史样本</div>
            )}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">相似案例</div>
            <Badge tone="amber">{comparison.similar_runs?.length || 0}</Badge>
          </div>
          <div className="space-y-3">
            {(comparison.similar_runs || []).length ? comparison.similar_runs.map((item) => (
              <div key={item.id} className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm font-bold text-slate-100">#{item.id} 相似度 {item.similarity_score}</div>
                  <div className="flex flex-wrap gap-2">
                    <Badge tone={item.action === 'buy' ? 'emerald' : item.action === 'sell' ? 'rose' : 'amber'}>{getActionMeta(item.action).short}</Badge>
                    <Badge tone="slate">{getRegimeMeta(item.regime).label}</Badge>
                  </div>
                </div>
                <div className="mt-2 text-xs leading-relaxed text-slate-400">{(item.similarity_reasons || []).join(' / ') || '无'}</div>
                <div className="mt-2 text-xs leading-relaxed text-slate-500">{item.summary || item.objective || '-'}</div>
              </div>
            )) : (
              <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/60 p-4 text-sm text-slate-500">暂无相似历史案例</div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function EvaluationPanel({ evaluations, evaluatingHorizon, evaluationError, onEvaluate, runCreatedAt }) {
  const runDate = runCreatedAt ? new Date(runCreatedAt) : null;
  const presets = [7, 14, 30];

  return (
    <div className="rounded-[24px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.95)] sm:p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.2em] text-emerald-400">Post-hoc Validation</div>
          <div className="mt-1 text-xs leading-relaxed text-slate-500">把当时的判断和后续市场表现对上，先做一个可缓存的验证骨架。</div>
        </div>
        <div className="flex flex-wrap gap-2">
          {presets.map((days) => {
            const mature = runDate ? (Date.now() - runDate.getTime()) >= days * 24 * 60 * 60 * 1000 : true;
            return (
              <button
                key={days}
                onClick={() => onEvaluate(days)}
                disabled={Boolean(evaluatingHorizon)}
                className={`rounded-full border px-3 py-1.5 text-[11px] font-semibold transition-colors ${
                  mature
                    ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:border-emerald-400/50'
                    : 'border-slate-700 bg-slate-900/80 text-slate-400 hover:border-slate-500'
                } disabled:cursor-not-allowed disabled:opacity-60`}
              >
                {evaluatingHorizon === days ? `验证中 ${days}d` : `${days}d 验证`}
              </button>
            );
          })}
        </div>
      </div>

      {evaluationError && (
        <div className="mb-4 rounded-2xl border border-rose-500/20 bg-rose-500/10 p-3 text-sm text-rose-300">
          {evaluationError}
        </div>
      )}

      {(evaluations || []).length ? (
        <div className="grid gap-4 xl:grid-cols-2">
          {evaluations.map((item) => {
            const actionMeta = getAlignmentMeta(item.action_alignment);
            const regimeMeta = getAlignmentMeta(item.regime_alignment);
            const thesisAssessment = item.payload?.thesis_assessment || null;
            const replay = item.payload?.replay || null;
            const critic = item.payload?.critic || null;
            return (
              <div key={`${item.id || item.eval_horizon_days}-${item.status}`} className="rounded-[22px] border border-slate-800 bg-slate-950/95 p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="text-sm font-black text-slate-100">{item.eval_horizon_days} 天验证</div>
                    <div className="mt-1 text-[11px] text-slate-500">{formatDateTime(item.evaluated_at, '未验证')}</div>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Badge tone={actionMeta.tone}>{actionMeta.label}</Badge>
                    <Badge tone={regimeMeta.tone}>{regimeMeta.label}</Badge>
                  </div>
                </div>

                <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                    <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">评分</div>
                    <div className="mt-1 text-sm font-black text-slate-100">{formatPctMaybe(item.validation_score, '')}</div>
                  </div>
                  <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                    <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">Spread</div>
                    <div className="mt-1 text-sm font-black text-slate-100">{formatPctMaybe(item.selection_edge_pct)}</div>
                  </div>
                  <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                    <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">Tradable</div>
                    <div className="mt-1 text-sm font-black text-slate-100">{formatPctMaybe(item.tradable_mean_return_pct)}</div>
                  </div>
                  <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-3">
                    <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">Growth-Defense</div>
                    <div className="mt-1 text-sm font-black text-slate-100">{formatPctMaybe(item.growth_vs_defense_pct)}</div>
                  </div>
                </div>

                <div className="mt-4 rounded-2xl border border-slate-800 bg-slate-900/75 p-4 text-sm leading-relaxed text-slate-300">
                  {item.summary || item.error_message || '暂无验证摘要'}
                </div>

                {thesisAssessment ? (
                  <div className="mt-4 rounded-2xl border border-slate-800 bg-slate-900/75 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">Thesis Assessment</div>
                      {thesisAssessment.verdict ? <Badge tone={thesisAssessment.verdict === 'aligned' ? 'emerald' : thesisAssessment.verdict === 'contradicted' ? 'rose' : thesisAssessment.verdict === 'insufficient_data' ? 'slate' : 'amber'}>{thesisAssessment.verdict === 'insufficient_data' ? '数据不足' : thesisAssessment.verdict}</Badge> : null}
                    </div>
                    <div className="mt-3 text-sm leading-relaxed text-slate-200">{thesisAssessment.core_thesis || '-'}</div>
                    {thesisAssessment.broken_links?.length ? (
                      <div className="mt-3 space-y-2">
                        {thesisAssessment.broken_links.map((value) => (
                          <div key={value} className="text-xs leading-6 text-rose-300">{value}</div>
                        ))}
                      </div>
                    ) : (
                      <div className="mt-3 text-xs leading-6 text-slate-500">当前没有明显断链。</div>
                    )}
                  </div>
                ) : null}

                {critic ? (
                  <div className="mt-4 grid gap-3 xl:grid-cols-2">
                    <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4">
                      <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">Critic</div>
                      <div className="mt-3 flex flex-wrap gap-2">
                        <Badge tone="sky">事实点 {critic.fact_point_total || 0}</Badge>
                        <Badge tone="amber">解读点 {critic.interpretation_point_total || 0}</Badge>
                        <Badge tone="rose">情绪点 {critic.sentiment_point_total || 0}</Badge>
                      </div>
                      <div className="mt-3 space-y-2">
                        {(critic.weak_patterns || []).length ? critic.weak_patterns.map((value) => (
                          <div key={value} className="text-xs leading-6 text-slate-300">{value}</div>
                        )) : <div className="text-xs text-slate-500">暂无 critic 结果</div>}
                      </div>
                      <div className="mt-3 flex flex-wrap gap-2">
                        {(critic.source_tier_breakdown || []).slice(0, 4).map((item) => (
                          <Badge key={`source-tier-${item.name}`} tone="slate">{`${getSourceTierMeta(item.name).label} ${item.count}`}</Badge>
                        ))}
                        {(critic.statement_type_breakdown || []).slice(0, 4).map((item) => (
                          <Badge key={`statement-type-${item.name}`} tone={getStatementTypeMeta(item.name).tone}>{`${getStatementTypeMeta(item.name).label} ${item.count}`}</Badge>
                        ))}
                      </div>
                    </div>
                    <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4">
                      <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">结构风险</div>
                      <div className="mt-3 flex flex-wrap gap-2">
                        {(critic.uncertainty_breakdown || []).slice(0, 6).map((item) => (
                          <Badge key={`${item.name}-${item.count}`} tone="amber">{`${getUncertaintyFlagLabel(item.name)} ${item.count}`}</Badge>
                        ))}
                      </div>
                      {(critic.rumor_flag_breakdown || []).length ? (
                        <div className="mt-3 flex flex-wrap gap-2">
                          {critic.rumor_flag_breakdown.slice(0, 4).map((item) => (
                            <Badge key={`rumor-${item.name}`} tone="rose">{`${item.name} ${item.count}`}</Badge>
                          ))}
                        </div>
                      ) : null}
                      {(critic.low_credibility_examples || []).length ? (
                        <div className="mt-3 text-xs leading-6 text-slate-400">
                          低可信样例：{critic.low_credibility_examples.join(' / ')}
                        </div>
                      ) : null}
                      {critic.data_completeness && Object.values(critic.data_completeness).some((v) => v === false) ? (
                        <div className="mt-3 text-xs leading-6 text-amber-400/80">
                          数据缺失：{Object.entries(critic.data_completeness).filter(([, v]) => v === false).map(([k]) => k).join(', ')}
                        </div>
                      ) : null}
                    </div>
                  </div>
                ) : null}

                {replay ? (
                  <div className="mt-4 rounded-2xl border border-slate-800 bg-slate-900/75 p-4">
                    <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">Replay</div>
                    <div className="mt-3 space-y-2">
                      {(replay.notes || []).map((value) => (
                        <div key={value} className="text-xs leading-6 text-slate-300">{value}</div>
                      ))}
                    </div>
                    <div className="mt-3 flex flex-wrap gap-2">
                      {(replay.key_drivers || []).map((value) => (
                        <Badge key={`driver-${value}`} tone="emerald">{value}</Badge>
                      ))}
                      {(replay.target_assets || []).map((value) => (
                        <Badge key={`asset-${value}`} tone="sky">{value}</Badge>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      ) : (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-950/90 p-4 text-sm text-slate-500">
          当前还没有缓存的事后验证结果，点上面的按钮就能生成。
        </div>
      )}
    </div>
  );
}

export default function GlobalHunterDashboard() {
  const [objective, setObjective] = useState(PRESET_OBJECTIVES[0].value);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [steps, setSteps] = useState([]);
  const [flowMeta, setFlowMeta] = useState(null);
  const [clockNow, setClockNow] = useState(Date.now());
  const [history, setHistory] = useState([]);
  const [showHistory, setShowHistory] = useState(false);
  const [evaluatingHorizon, setEvaluatingHorizon] = useState(null);
  const [evaluationError, setEvaluationError] = useState(null);
  const [diffData, setDiffData] = useState(null);
  const [diffLoading, setDiffLoading] = useState(false);
  const [timelineData, setTimelineData] = useState(null);
  const [showTimeline, setShowTimeline] = useState(false);
  const [briefingData, setBriefingData] = useState(null);
  const [briefingLoading, setBriefingLoading] = useState(false);
  const [showBriefing, setShowBriefing] = useState(false);
  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      text: '给我一个宏观、ETF轮动、跨市场联动或预警任务。我会先做研究规划，再输出一页结构化报告。',
    },
  ]);
  const [expanded, setExpanded] = useState({ planner: true, intel: true, judge: true, report: false });
  const cancelRef = useRef(null);
  const runPollRef = useRef(null);

  useEffect(() => {
    if (!showHistory) return undefined;

    loadHistory();
    const timer = window.setInterval(() => {
      loadHistory();
    }, 2000);

    return () => window.clearInterval(timer);
  }, [showHistory]);

  const stopRunPolling = () => {
    if (runPollRef.current) {
      window.clearInterval(runPollRef.current);
      runPollRef.current = null;
    }
  };

  const applyRunSnapshot = (data, { objectiveFallback = '', keepMessages = false } = {}) => {
    if (!data) return;
    const receivedAt = Date.now();
    const activeObjective = data.objective || objectiveFallback || '';
    const normalizedSteps = Array.isArray(data.steps) ? data.steps : [];
    const normalizedFlowMeta = data.flow_meta || null;
    if (activeObjective) {
      setObjective(activeObjective);
    }
    setSteps(normalizedSteps);
    setFlowMeta(normalizedFlowMeta);
    setError(data.status === 'error' ? (data.error_message || '任务执行失败') : null);
    setEvaluationError(null);
    setLoading(data.status === 'running');
    setResult(data.status === 'completed' ? data : (data.status === 'running' ? null : data));

    if (data.status === 'completed') {
      setMessages((prev) => {
        const narrative = data.llm_view?.narrative || '历史报告已恢复。';
        if (!keepMessages) {
          return [
            { role: 'assistant', text: '已恢复上次完成的报告。你可以继续追问新的宏观目标。' },
            { role: 'user', text: activeObjective },
            { role: 'assistant', text: narrative },
          ];
        }
        const lastMessage = prev[prev.length - 1];
        if (lastMessage?.role === 'assistant' && lastMessage?.text === narrative) {
          return prev;
        }
        return [...prev, { role: 'assistant', text: narrative }];
      });
      stopRunPolling();
      loadHistory();
      return;
    }

    if (data.status === 'running') {
      if (!keepMessages) {
        setMessages([
          { role: 'assistant', text: '已恢复一个仍在执行中的任务，页面会继续轮询最新进度。' },
          { role: 'user', text: activeObjective || '历史扫描' },
          { role: 'assistant', text: '当前先回填已完成阶段和流程状态，后续结果会自动续上。' },
        ]);
      }
      setFlowMeta((prev) => ({
        startedAt: normalizedFlowMeta?.startedAt || prev?.startedAt || receivedAt,
        lastUpdateAt: normalizedFlowMeta?.lastUpdateAt || receivedAt,
        completedAt: normalizedFlowMeta?.completedAt || null,
        currentStep: normalizedFlowMeta?.currentStep || prev?.currentStep || 'planner',
        runId: normalizedFlowMeta?.runId || prev?.runId || data.id || null,
      }));
      if (!runPollRef.current && (normalizedFlowMeta?.runId || data.id)) {
        const runId = normalizedFlowMeta?.runId || data.id;
        runPollRef.current = window.setInterval(async () => {
          try {
            const next = await fetchGlobalHunterDetail(runId);
            applyRunSnapshot(next, { objectiveFallback, keepMessages: true });
          } catch (err) {
            console.error('轮询任务状态失败', err);
          }
        }, 1500);
      }
      return;
    }

    if (data.status === 'error') {
      if (!keepMessages) {
        setMessages([
          { role: 'assistant', text: '已恢复一次异常结束的任务。' },
          { role: 'user', text: activeObjective || '历史扫描' },
          { role: 'assistant', text: data.error_message || '任务执行失败，请检查后端日志或重新运行。' },
        ]);
      }
      stopRunPolling();
      loadHistory();
    }
  };

  useEffect(() => {
    if (!loading) {
      setClockNow(Date.now());
      return undefined;
    }
    const timer = window.setInterval(() => setClockNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [loading]);

  useEffect(() => () => {
    if (runPollRef.current) {
      window.clearInterval(runPollRef.current);
      runPollRef.current = null;
    }
  }, []);

  const loadHistory = async () => {
    try {
      const data = await fetchGlobalHunterHistory();
      setHistory(data);
    } catch (err) {
      console.error(err);
    }
  };

  useEffect(() => {
    loadHistory();
    if (typeof window === 'undefined') return;
    const search = new URLSearchParams(window.location.search);
    const runId = Number(search.get('runId'));
    if (Number.isInteger(runId) && runId > 0) {
      loadHistoryDetail(runId);
    }
  }, []);

  const loadRunDiff = async (runA, runB) => {
    setDiffLoading(true);
    setDiffData(null);
    try {
      const data = await fetchGlobalHunterRunDiff(runA, runB);
      setDiffData(data);
    } catch (err) {
      console.error('Run diff failed', err);
    } finally {
      setDiffLoading(false);
    }
  };

  const loadTimeline = async () => {
    try {
      const data = await fetchGlobalHunterTimeline(30);
      setTimelineData(data);
      setShowTimeline(true);
    } catch (err) {
      console.error('Timeline fetch failed', err);
    }
  };

  const runBriefing = async () => {
    setBriefingLoading(true);
    setShowBriefing(true);
    setBriefingData(null);
    try {
      await triggerMacroBriefing();
      // 轮询结果
      const poll = setInterval(async () => {
        try {
          const data = await fetchMacroBriefing();
          if (data.status === 'completed' || data.status === 'error') {
            clearInterval(poll);
            setBriefingData(data);
            setBriefingLoading(false);
          }
        } catch (_) { /* keep polling */ }
      }, 3000);
      // 超时 3 分钟
      setTimeout(() => { clearInterval(poll); setBriefingLoading(false); }, 180000);
    } catch (err) {
      console.error('Briefing failed', err);
      setBriefingLoading(false);
    }
  };

  const loadHistoryDetail = async (id) => {
    stopRunPolling();
    syncRunIdToLocation(id);
    setLoading(true);
    setError(null);
    try {
      const data = await fetchGlobalHunterDetail(id);
      applyRunSnapshot(data, { objectiveFallback: data.objective || '历史扫描' });
      setShowHistory(false);
    } catch (_) {
      setError('历史详情加载失败');
    } finally {
      if (!runPollRef.current) {
        setLoading(false);
      }
    }
  };

  const runAnalysis = (nextObjective) => {
    const userObjective = (nextObjective || objective).trim();
    if (!userObjective || loading) return;

    if (cancelRef.current) cancelRef.current();
    stopRunPolling();

    const startedAt = Date.now();
    setLoading(true);
    setError(null);
    setResult(null);
    setSteps([]);
    setFlowMeta({
      startedAt,
      lastUpdateAt: startedAt,
      completedAt: null,
      currentStep: 'planner',
    });
    setClockNow(startedAt);
    setObjective(userObjective);
    setMessages((prev) => [...prev, { role: 'user', text: userObjective }]);

    runGlobalHunter(userObjective)
      .then(({ run_id: runId }) => {
        if (!runId) throw new Error('未获取到任务 ID');
        syncRunIdToLocation(runId);

        setFlowMeta({
          startedAt,
          lastUpdateAt: startedAt,
          completedAt: null,
          currentStep: 'planner',
          runId,
        });

        const syncFromServer = async () => {
          try {
            const data = await fetchGlobalHunterDetail(runId);
            applyRunSnapshot(data, { objectiveFallback: userObjective, keepMessages: true });
          } catch (err) {
            console.error('同步任务状态失败', err);
          }
        };

        syncFromServer();
        runPollRef.current = window.setInterval(syncFromServer, 1500);
        loadHistory();
        cancelRef.current = () => {
          if (runPollRef.current) {
            window.clearInterval(runPollRef.current);
            runPollRef.current = null;
          }
        };
      })
      .catch((msg) => {
        const errorMsg = msg instanceof Error ? msg.message : '生成任务启动失败';
        setError(errorMsg);
        setFlowMeta((prev) => ({
          startedAt: prev?.startedAt || startedAt,
          lastUpdateAt: Date.now(),
          completedAt: Date.now(),
          currentStep: 'error',
        }));
        setLoading(false);
      });
  };

  const plannerStep = steps.find((s) => s.step === 'planner');
  const intelStep = steps.find((s) => s.step === 'intel');
  const judgeStep = steps.find((s) => s.step === 'judge');
  const plan = result?.plan || plannerStep?.detail;
  const riskPulse = useMemo(() => deriveRiskPulse(result), [result]);
  const archiveSummary = result?.archive_summary || result?.archive?.summary || null;
  const evidenceCards = Array.isArray(result?.evidence_cards)
    ? result.evidence_cards
    : Array.isArray(result?.archive?.evidence_cards)
      ? result.archive.evidence_cards
      : [];
  const eventClusters = Array.isArray(result?.event_clusters)
    ? result.event_clusters
    : Array.isArray(result?.archive?.event_clusters)
      ? result.archive.event_clusters
      : [];
  const intelligenceMessages = Array.isArray(result?.intelligence_messages)
    ? result.intelligence_messages
    : Array.isArray(result?.archive?.messages)
      ? result.archive.messages
      : [];
  const comparison = result?.comparison || null;
  const evaluations = Array.isArray(result?.evaluations) ? result.evaluations : [];
  const intentProfile = useMemo(
    () => deriveIntentProfile(plan, objective),
    [plan, objective],
  );
  const workflowStages = useMemo(
    () => deriveWorkflowStages(steps, loading, result, error, clockNow, flowMeta),
    [steps, loading, result, error, clockNow, flowMeta],
  );
  const showWorkflowRail = loading || steps.length > 0 || Boolean(result) || Boolean(error);

  const headlineMetrics = useMemo(() => {
    if (!result?.llm_view) return [];
    const metrics = [
      {
        label: '策略动作',
        value: getActionMeta(result.llm_view.action).label,
        sub: getActionMeta(result.llm_view.action).description,
        tone: result.llm_view.action === 'buy' ? 'emerald' : result.llm_view.action === 'sell' ? 'rose' : 'amber',
      },
      {
        label: '市场状态',
        value: getRegimeMeta(result.llm_view.regime).label,
        sub: getRegimeMeta(result.llm_view.regime).description,
        tone: 'sky',
      },
      {
        label: '置信度',
        value: `${Math.round((result.llm_view.confidence || 0) * 100)}%`,
        sub: '研究结论置信度',
        tone: 'amber',
      },
      {
        label: '风险等级',
        value: getRiskLevelMeta(result.llm_view.risk_level).label,
        sub: getRiskLevelMeta(result.llm_view.risk_level).description,
        tone: result.llm_view.risk_level === 'high' ? 'rose' : result.llm_view.risk_level === 'low' ? 'emerald' : 'amber',
      },
    ];

    const messageCount = archiveSummary?.message_count ?? intelligenceMessages.length;
    const evidenceCount = archiveSummary?.evidence_count ?? evidenceCards.length;
    if (messageCount || evidenceCount) {
      metrics.push({
        label: '归档情报',
        value: `${messageCount} 条`,
        sub: archiveSummary?.new_message_count != null
          ? `新增 ${archiveSummary.new_message_count} / 复用 ${archiveSummary.touched_message_count ?? 0}`
          : '本次 run 关联到的情报消息数',
        tone: 'sky',
      });
      metrics.push({
        label: '证据卡',
        value: `${evidenceCount} 张`,
        sub: archiveSummary?.new_evidence_count != null
          ? `新增 ${archiveSummary.new_evidence_count} 张`
          : '压缩后的关键证据摘要',
        tone: 'emerald',
      });
    }

    return metrics;
  }, [result, archiveSummary, evidenceCards, intelligenceMessages]);

  const triggerEvaluation = async (horizonDays) => {
    if (!result?.id || evaluatingHorizon) return;
    setEvaluatingHorizon(horizonDays);
    setEvaluationError(null);
    try {
      await evaluateGlobalHunterRun(result.id, horizonDays);
      const next = await fetchGlobalHunterDetail(result.id);
      applyRunSnapshot(next, { objectiveFallback: next.objective || objective, keepMessages: true });
    } catch (err) {
      setEvaluationError(err instanceof Error ? err.message : '事后验证执行失败');
    } finally {
      setEvaluatingHorizon(null);
    }
  };

  return (
    <div className="relative min-h-screen overflow-x-hidden bg-slate-950 text-slate-200">
      <div className="pointer-events-none absolute inset-0">
        <div className="absolute -left-24 top-0 h-80 w-80 rounded-full bg-sky-500/10 blur-3xl" />
        <div className="absolute right-0 top-20 h-96 w-96 rounded-full bg-emerald-500/6 blur-3xl" />
        <div className="absolute bottom-0 left-1/3 h-[28rem] w-[28rem] rounded-full bg-amber-500/5 blur-3xl" />
      </div>

      {showHistory && (
        <div className="fixed inset-0 z-50 md:flex">
          <button
            type="button"
            aria-label="关闭历史报告"
            onClick={() => setShowHistory(false)}
            className="absolute inset-0 bg-black/55 backdrop-blur-sm md:hidden"
          />
          <div className="absolute inset-x-0 bottom-0 flex h-[86vh] w-full flex-col border-t border-slate-800 bg-slate-900/96 shadow-2xl backdrop-blur md:relative md:inset-auto md:h-full md:w-[26rem] md:border-b-0 md:border-r md:border-t-0">
            <div className="mx-auto mt-2 h-1.5 w-12 rounded-full bg-slate-700 md:hidden" />
            <div className="flex items-center justify-between border-b border-slate-800 p-4">
              <div>
                <div className="text-lg font-black text-sky-400">历史报告</div>
                <div className="text-xs uppercase tracking-[0.18em] text-slate-500">Research Archive</div>
              </div>
              <button onClick={() => setShowHistory(false)} className="text-slate-500 hover:text-slate-200">✕</button>
            </div>
            <div className="flex-1 overflow-y-auto overscroll-contain">
              {history.map((item) => (
                <div key={item.id} onClick={() => loadHistoryDetail(item.id)} className="cursor-pointer border-b border-slate-800/60 p-4 transition-colors hover:bg-slate-800/70">
                  <div className="mb-2 flex items-center justify-between gap-3">
                    <span className="text-[10px] text-slate-500">{new Date(item.created_at).toLocaleString()}</span>
                    <div className="flex items-center gap-2">
                      <span className="rounded-full border px-2 py-1 text-[10px] font-bold" style={{ backgroundColor: `${actionColor(item.action)}1a`, color: actionColor(item.action), borderColor: `${actionColor(item.action)}33` }}>
                        {item.action?.toUpperCase()}
                      </span>
                      <Badge tone={item.status === 'completed' ? 'emerald' : item.status === 'running' ? 'amber' : item.status === 'error' ? 'rose' : 'slate'}>
                        {formatStatusLabel(item.status)}
                      </Badge>
                    </div>
                  </div>
                  <div className="mb-1 text-[10px] uppercase tracking-[0.18em] text-sky-400">{item.regime || 'mixed'}</div>
                  <div className="text-sm font-bold leading-snug text-slate-200">{item.objective || '无目标记录'}</div>
                  <div className="mt-2 text-xs leading-relaxed text-slate-500">{item.summary || '无摘要'}</div>
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <Badge tone="slate">情报 {item.archive_summary?.message_count ?? 0}</Badge>
                    <Badge tone="slate">证据 {item.archive_summary?.evidence_count ?? 0}</Badge>
                    {result?.id && result.id !== item.id && (
                      <button
                        onClick={(e) => { e.stopPropagation(); loadRunDiff(result.id, item.id); }}
                        className="rounded-lg border border-sky-800 bg-sky-900/30 px-2 py-0.5 text-[10px] font-bold text-sky-400 hover:bg-sky-800/40"
                      >Diff vs current</button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
          <button
            type="button"
            aria-label="关闭历史报告"
            onClick={() => setShowHistory(false)}
            className="hidden flex-1 bg-black/55 backdrop-blur-sm md:block"
          />
        </div>
      )}

      {/* Run Diff Panel */}
      {diffData && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={() => setDiffData(null)}>
          <div className="relative max-h-[80vh] w-full max-w-2xl overflow-y-auto rounded-3xl border border-slate-700 bg-slate-900 p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <div className="text-lg font-black text-sky-400">Run Diff: #{diffData.run_a} vs #{diffData.run_b}</div>
              <button onClick={() => setDiffData(null)} className="text-slate-500 hover:text-white">&#10005;</button>
            </div>
            {/* Thesis diff */}
            <div className="mb-4 rounded-2xl border border-slate-800 bg-slate-950 p-4">
              <div className="mb-2 text-[10px] uppercase tracking-[0.16em] text-slate-500">Thesis</div>
              <div className="grid grid-cols-2 gap-3 text-xs">
                <div>
                  <div className="text-slate-500">#{diffData.run_a}</div>
                  <div className="text-slate-200">{diffData.thesis_diff?.core_thesis_a || '-'}</div>
                  <div className="mt-1 flex gap-1">
                    <Badge tone="sky">{diffData.thesis_diff?.action_a || '?'}</Badge>
                    <Badge tone="slate">{diffData.thesis_diff?.regime_a || '?'}</Badge>
                  </div>
                </div>
                <div>
                  <div className="text-slate-500">#{diffData.run_b}</div>
                  <div className="text-slate-200">{diffData.thesis_diff?.core_thesis_b || '-'}</div>
                  <div className="mt-1 flex gap-1">
                    <Badge tone="sky">{diffData.thesis_diff?.action_b || '?'}</Badge>
                    <Badge tone="slate">{diffData.thesis_diff?.regime_b || '?'}</Badge>
                  </div>
                </div>
              </div>
            </div>
            {/* Evidence diff */}
            <div className="space-y-3">
              {(diffData.evidence_diff?.added || []).length > 0 && (
                <div>
                  <div className="mb-1 text-[10px] font-bold uppercase tracking-[0.16em] text-emerald-400">+ Added ({diffData.evidence_diff.added.length})</div>
                  {diffData.evidence_diff.added.map((c) => (
                    <div key={c.title} className="mb-1 rounded-lg border border-emerald-900/40 bg-emerald-950/30 px-3 py-1.5 text-xs text-slate-300">
                      <span className="mr-2 text-emerald-400">{c.category}</span>{c.title}
                    </div>
                  ))}
                </div>
              )}
              {(diffData.evidence_diff?.removed || []).length > 0 && (
                <div>
                  <div className="mb-1 text-[10px] font-bold uppercase tracking-[0.16em] text-rose-400">- Removed ({diffData.evidence_diff.removed.length})</div>
                  {diffData.evidence_diff.removed.map((c) => (
                    <div key={c.title} className="mb-1 rounded-lg border border-rose-900/40 bg-rose-950/30 px-3 py-1.5 text-xs text-slate-300">
                      <span className="mr-2 text-rose-400">{c.category}</span>{c.title}
                    </div>
                  ))}
                </div>
              )}
              {(diffData.evidence_diff?.changed || []).length > 0 && (
                <div>
                  <div className="mb-1 text-[10px] font-bold uppercase tracking-[0.16em] text-amber-400">~ Changed ({diffData.evidence_diff.changed.length})</div>
                  {diffData.evidence_diff.changed.map((c) => (
                    <div key={c.title} className="mb-1 rounded-lg border border-amber-900/40 bg-amber-950/30 px-3 py-1.5 text-xs text-slate-300">
                      <span className="mr-2 text-amber-400">{c.category}</span>{c.title}
                      <span className="ml-2 text-slate-500">{c.direction_before} &rarr; {c.direction_after}</span>
                    </div>
                  ))}
                </div>
              )}
              {!(diffData.evidence_diff?.added?.length || diffData.evidence_diff?.removed?.length || diffData.evidence_diff?.changed?.length) && (
                <div className="text-xs text-slate-500">两个 run 的证据卡完全一致。</div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Critic Timeline Panel */}
      {showTimeline && timelineData && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={() => setShowTimeline(false)}>
          <div className="relative max-h-[85vh] w-full max-w-3xl overflow-y-auto rounded-3xl border border-slate-700 bg-slate-900 p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <div className="text-lg font-black text-sky-400">Critic Timeline</div>
              <button onClick={() => setShowTimeline(false)} className="text-slate-500 hover:text-white">&#10005;</button>
            </div>
            {/* Bias stats */}
            <div className="mb-4 flex flex-wrap gap-3">
              <div className="rounded-2xl border border-slate-800 bg-slate-950 px-4 py-3">
                <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">Bias</div>
                <div className={`mt-1 text-lg font-black ${timelineData.stats?.bias === 'bullish' ? 'text-emerald-400' : timelineData.stats?.bias === 'bearish' ? 'text-rose-400' : 'text-slate-300'}`}>
                  {timelineData.stats?.bias || 'neutral'}
                </div>
              </div>
              <div className="rounded-2xl border border-slate-800 bg-slate-950 px-4 py-3">
                <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">Buy aligned</div>
                <div className="mt-1 text-lg font-black text-emerald-400">
                  {timelineData.stats?.buy_rate != null ? `${Math.round(timelineData.stats.buy_rate * 100)}%` : 'N/A'}
                  <span className="ml-1 text-xs text-slate-500">({timelineData.stats?.buy_aligned}/{timelineData.stats?.buy_total})</span>
                </div>
              </div>
              <div className="rounded-2xl border border-slate-800 bg-slate-950 px-4 py-3">
                <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">Sell aligned</div>
                <div className="mt-1 text-lg font-black text-rose-400">
                  {timelineData.stats?.sell_rate != null ? `${Math.round(timelineData.stats.sell_rate * 100)}%` : 'N/A'}
                  <span className="ml-1 text-xs text-slate-500">({timelineData.stats?.sell_aligned}/{timelineData.stats?.sell_total})</span>
                </div>
              </div>
              {Object.entries(timelineData.stats?.verdict_counts || {}).map(([v, c]) => (
                <div key={v} className="rounded-2xl border border-slate-800 bg-slate-950 px-4 py-3">
                  <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">{v}</div>
                  <div className="mt-1 text-lg font-black text-slate-300">{c}</div>
                </div>
              ))}
            </div>
            {/* Timeline entries */}
            <div className="space-y-1">
              {(timelineData.timeline || []).map((item) => (
                <div key={item.id} className="flex items-center gap-3 rounded-lg border border-slate-800/50 bg-slate-950/50 px-3 py-2 text-xs">
                  <span className="w-28 shrink-0 text-slate-500">{item.evaluated_at ? new Date(item.evaluated_at).toLocaleDateString() : '?'}</span>
                  <span className={`w-8 text-center font-bold ${item.action === 'buy' ? 'text-emerald-400' : item.action === 'sell' ? 'text-rose-400' : 'text-slate-400'}`}>
                    {(item.action || '?').toUpperCase()}
                  </span>
                  <span className={`w-16 text-center font-bold ${item.verdict === 'aligned' ? 'text-emerald-400' : item.verdict === 'contradicted' ? 'text-rose-400' : item.verdict === 'insufficient_data' ? 'text-slate-500' : 'text-amber-400'}`}>
                    {item.verdict === 'insufficient_data' ? 'no data' : item.verdict}
                  </span>
                  <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-800">
                    <div
                      className={`h-full rounded-full ${(item.validation_score || 0) >= 60 ? 'bg-emerald-500' : (item.validation_score || 0) >= 30 ? 'bg-amber-500' : 'bg-rose-500'}`}
                      style={{ width: `${Math.max(4, item.validation_score || 0)}%` }}
                    />
                  </div>
                  <span className="w-10 text-right font-mono text-slate-400">{item.validation_score ?? '-'}</span>
                  <span className="w-16 text-right text-slate-500">{item.tradable_mean != null ? `${item.tradable_mean > 0 ? '+' : ''}${item.tradable_mean.toFixed(1)}%` : '-'}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Macro Briefing Panel */}
      {showBriefing && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={() => setShowBriefing(false)}>
          <div className="relative max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-3xl border border-slate-700 bg-slate-900 p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <div>
                <div className="text-xl font-black text-sky-400">Macro Briefing</div>
                <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">{briefingData?.created_at ? new Date(briefingData.created_at).toLocaleString() : 'loading...'}</div>
              </div>
              <button onClick={() => setShowBriefing(false)} className="text-slate-500 hover:text-white text-xl">&#10005;</button>
            </div>

            {briefingLoading && !briefingData ? (
              <div className="flex flex-col items-center justify-center py-16 text-slate-400">
                <div className="mb-4 h-8 w-8 animate-spin rounded-full border-2 border-sky-500 border-t-transparent" />
                <div className="text-sm">Collecting market data & generating briefing...</div>
              </div>
            ) : briefingData?.status === 'error' ? (
              <div className="rounded-2xl border border-rose-800 bg-rose-950/30 p-4 text-sm text-rose-300">{briefingData.error}</div>
            ) : briefingData?.status === 'completed' ? (
              <div className="space-y-5">
                {/* 量化信号仪表盘 */}
                <div>
                  <div className="mb-3 text-xs font-black uppercase tracking-[0.2em] text-sky-400">Quantitative Signals</div>
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {(briefingData.quant_signals || []).map((s) => (
                      <div key={s.signal_id} className={`rounded-xl border p-3 ${s.direction === 'bearish' ? 'border-rose-800/50 bg-rose-950/30' : s.direction === 'bullish' ? 'border-emerald-800/50 bg-emerald-950/30' : 'border-slate-800 bg-slate-950/50'}`}>
                        <div className="flex items-center gap-1.5">
                          <div className={`h-2.5 w-2.5 rounded-full ${s.direction === 'bearish' ? 'bg-rose-500' : s.direction === 'bullish' ? 'bg-emerald-500' : 'bg-slate-500'}`} />
                          <div className="text-[10px] font-bold uppercase tracking-wide text-slate-400">{s.signal_id.replace(/_/g, ' ')}</div>
                        </div>
                        <div className={`mt-1 text-sm font-bold ${s.direction === 'bearish' ? 'text-rose-300' : s.direction === 'bullish' ? 'text-emerald-300' : 'text-slate-300'}`}>
                          {s.direction === 'neutral' ? 'NEUTRAL' : s.direction.toUpperCase()}
                        </div>
                        <div className="mt-1 text-[11px] leading-snug text-slate-400">{(s.claim || '').slice(0, 60)}</div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Briefing 正文 */}
                <div>
                  <div className="mb-3 text-xs font-black uppercase tracking-[0.2em] text-sky-400">Strategy Briefing</div>
                  <div className="whitespace-pre-wrap rounded-2xl border border-slate-800 bg-slate-950/90 p-5 text-sm leading-7 text-slate-200">
                    {briefingData.briefing_text || 'No briefing generated.'}
                  </div>
                </div>

                {/* 驱动资产表 */}
                <div>
                  <div className="mb-3 text-xs font-black uppercase tracking-[0.2em] text-slate-500">Core Drivers</div>
                  <div className="flex flex-wrap gap-2">
                    {(briefingData.drivers || []).map((d) => (
                      <div key={d.symbol} className="rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-1.5 text-xs">
                        <span className="font-bold text-slate-300">{d.symbol}</span>
                        <span className="ml-1.5 text-slate-500">{d.price}</span>
                        <span className={`ml-1.5 font-mono font-bold ${d.change > 0 ? 'text-emerald-400' : d.change < 0 ? 'text-rose-400' : 'text-slate-400'}`}>
                          {d.change > 0 ? '+' : ''}{d.change?.toFixed(2)}%
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                {/* 联动预警 + 快讯 */}
                <div className="grid gap-4 md:grid-cols-2">
                  <div>
                    <div className="mb-2 text-xs font-black uppercase tracking-[0.2em] text-amber-400">Chain Alerts</div>
                    {(briefingData.alert_chains || []).length ? briefingData.alert_chains.map((a, i) => (
                      <div key={i} className="mb-1.5 rounded-lg border border-amber-900/30 bg-amber-950/20 px-3 py-2 text-xs text-slate-300">
                        <span className="font-bold text-amber-400">{a.source} {a.change > 0 ? '+' : ''}{a.change?.toFixed(1)}%</span>
                        <span className="ml-1.5">{a.logic}</span>
                      </div>
                    )) : <div className="text-xs text-slate-500">No alerts triggered.</div>}
                  </div>
                  <div>
                    <div className="mb-2 text-xs font-black uppercase tracking-[0.2em] text-slate-500">Top Telegraphs</div>
                    {(briefingData.telegraphs || []).slice(0, 5).map((t, i) => (
                      <div key={i} className="mb-1.5 rounded-lg border border-slate-800/50 bg-slate-950/50 px-3 py-2 text-xs text-slate-300">
                        <span className="text-slate-500">{t.time || ''}</span>
                        <span className="ml-1.5">{(t.title || t.content || '').slice(0, 80)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        </div>
      )}

      <div className="relative mx-auto max-w-[1500px] p-3 sm:p-4 md:p-8">
        <header className="mb-6 flex flex-col gap-5 border-b border-slate-800/80 pb-5 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <Badge tone="sky">Macro</Badge>
              <Badge tone="emerald">ETF Rotation</Badge>
              <Badge tone="amber">Risk Alerts</Badge>
            </div>
            <h1 className="text-2xl font-black tracking-[-0.04em] text-sky-400 sm:text-3xl md:text-5xl">GLOBAL HUNTER</h1>
            <p className="mt-2 text-[10px] font-bold uppercase tracking-[0.28em] text-slate-500 sm:text-xs">
              Macro · ETF Rotation · Cross-Market Alerts
            </p>
          </div>
          <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <button
              onClick={runBriefing}
              disabled={briefingLoading}
              className="w-full rounded-2xl border border-sky-700 bg-sky-900/40 px-4 py-2.5 text-sm font-semibold text-sky-300 transition-all hover:border-sky-500 hover:text-white disabled:opacity-50 sm:w-auto"
            >{briefingLoading ? 'Briefing...' : 'Macro Briefing'}</button>
            <button
              onClick={loadTimeline}
              className="w-full rounded-2xl border border-slate-700 bg-slate-900/80 px-4 py-2.5 text-sm font-semibold text-slate-300 transition-all hover:border-slate-500 hover:text-white sm:w-auto"
            >Critic Timeline</button>
            <button
              onClick={() => setShowHistory(true)}
              className="w-full rounded-2xl border border-slate-700 bg-slate-900/80 px-4 py-2.5 text-sm font-semibold text-slate-300 transition-all hover:border-slate-500 hover:text-white sm:w-auto"
            >
              历史报告
            </button>
            {loading ? (
              <button
                onClick={() => {
                  if (cancelRef.current) cancelRef.current();
                  setLoading(false);
                }}
                className="w-full rounded-2xl bg-rose-600 px-5 py-2.5 text-sm font-black text-white shadow-lg shadow-rose-900/30 transition-all hover:bg-rose-500 sm:w-auto"
              >
                暂停查看
              </button>
            ) : (
              <button
                onClick={() => runAnalysis()}
                className="w-full rounded-2xl bg-sky-500 px-5 py-2.5 text-sm font-black text-slate-950 shadow-lg shadow-sky-500/20 transition-all hover:bg-sky-400 sm:w-auto"
              >
                生成报告
              </button>
            )}
          </div>
        </header>

        {error && (
          <div className="mb-6 rounded-2xl border border-rose-500/30 bg-rose-950/30 p-4 text-sm text-rose-300">
            {error}
          </div>
        )}

        <div className="space-y-6">
          <section className="rounded-[28px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_26px_80px_-50px_rgba(15,23,42,0.95)] backdrop-blur sm:p-5">
            <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.05fr)_minmax(320px,0.95fr)]">
              <div>
                <div className="rounded-[24px] border border-slate-800 bg-gradient-to-br from-slate-950 to-slate-900 p-4">
                  <div className="mb-4 flex items-start justify-between gap-4">
                    <div>
                      <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500 sm:text-xs">Research Objective</div>
                      <div className="mt-1 text-sm leading-relaxed text-slate-300">
                        用自然语言描述你的宏观判断、ETF轮动、跨市场联动或预警任务。
                      </div>
                    </div>
                    <Badge tone={loading ? 'amber' : 'sky'}>{loading ? 'Running' : 'Ready'}</Badge>
                  </div>
                  <textarea
                    value={objective}
                    onChange={(e) => setObjective(e.target.value)}
                    placeholder="例如：判断未来2-6周是否进入risk-off，并给出A股、港股、美股ETF的应对方案和预警清单"
                    rows={5}
                    className="min-h-[10rem] w-full resize-none rounded-[22px] border border-slate-800 bg-slate-950/95 px-4 py-3 text-sm leading-relaxed text-slate-200 outline-none transition-colors focus:border-sky-500 sm:min-h-[11.5rem]"
                  />
                  <div className="mt-3 flex items-center justify-between gap-3">
                    <div className="text-[11px] leading-relaxed text-slate-500">建议写明：时间范围、市场范围、你想得到的结论。</div>
                    <button
                      onClick={() => runAnalysis()}
                      disabled={loading}
                      className="rounded-2xl bg-slate-100 px-4 py-2 text-sm font-black text-slate-950 transition-all hover:bg-white disabled:opacity-50"
                    >
                      {loading ? '分析中' : '提交目标'}
                    </button>
                  </div>
                </div>

                <div className="mt-5">
                  <div className="mb-3 text-[11px] font-black uppercase tracking-[0.2em] text-slate-500">Mission Presets</div>
                  <div className="grid gap-3 sm:grid-cols-2 2xl:grid-cols-4">
                    {PRESET_OBJECTIVES.map((preset) => (
                      <button
                        key={preset.title}
                        onClick={() => setObjective(preset.value)}
                        className="rounded-[22px] border border-slate-800 bg-slate-950/90 p-4 text-left transition-all hover:border-sky-500/40 hover:bg-slate-950"
                      >
                        <div className="text-sm font-black text-slate-100">{preset.title}</div>
                        <div className="mt-1 text-xs leading-relaxed text-slate-500">{preset.description}</div>
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div className="rounded-[24px] border border-slate-800 bg-slate-950/80 p-4 sm:p-5">
                <div className="mb-3 flex items-center justify-between">
                  <div className="text-[11px] font-black uppercase tracking-[0.2em] text-slate-500">Dialogue Log</div>
                  <Badge tone="slate">{messages.length} 条</Badge>
                </div>
                <div className="max-h-[30rem] space-y-3 overflow-y-auto pr-1 2xl:max-h-[34rem]">
                  {messages.map((msg, idx) => (
                    <ChatBubble key={idx} role={msg.role} text={msg.text} />
                  ))}
                  {loading && <ChatBubble role="assistant" text="正在规划、抓取情报并生成宏观/ETF报告..." />}
                </div>
              </div>
            </div>
          </section>

          <section className="space-y-6">
            {showWorkflowRail && (
              <WorkflowRail
                stages={workflowStages}
                loading={loading}
                result={result}
                error={error}
                intent={intentProfile}
                flowMeta={flowMeta}
                nowMs={clockNow}
              />
            )}

            {steps.length > 0 && (
              <div className="overflow-hidden rounded-[28px] border border-slate-800 bg-slate-900/92 p-4 shadow-[0_24px_70px_-50px_rgba(15,23,42,0.95)] sm:p-5">
                <div className="mb-4 flex items-center justify-between gap-3">
                  <div>
                    <div className="text-xs font-black uppercase tracking-[0.2em] text-slate-400 sm:text-sm">Research Flow</div>
                    <div className="mt-1 text-xs leading-relaxed text-slate-500">阶段卡片会显示摘要、时间和详情预览，避免整页无限拉长。</div>
                  </div>
                  <Badge tone={loading ? 'amber' : result ? 'emerald' : 'slate'}>
                    {flowMeta?.startedAt ? formatDurationMs((flowMeta.completedAt || clockNow) - flowMeta.startedAt) : '--:--'}
                  </Badge>
                </div>
                <div className="max-h-[26rem] overflow-y-auto pr-1 sm:max-h-[34rem]">
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3">
                  <StepCard
                    title="研究规划"
                    summary={plannerStep?.summary}
                    detail={plannerStep?.detail}
                    status={plannerStep?.status}
                    accent="sky"
                    expanded={expanded.planner}
                    onToggle={() => setExpanded((p) => ({ ...p, planner: !p.planner }))}
                    meta={plannerStep}
                  />
                  <StepCard
                    title="情报采集"
                    summary={intelStep?.summary}
                    detail={intelStep?.detail}
                    status={intelStep?.status}
                    accent="emerald"
                    expanded={expanded.intel}
                    onToggle={() => setExpanded((p) => ({ ...p, intel: !p.intel }))}
                    meta={intelStep}
                  />
                  <StepCard
                    title="裁决输出"
                    summary={judgeStep?.summary}
                    detail={judgeStep?.detail}
                    status={judgeStep?.status}
                    accent="amber"
                    expanded={expanded.judge}
                    onToggle={() => setExpanded((p) => ({ ...p, judge: !p.judge }))}
                    meta={judgeStep}
                  />
                </div>
                </div>
              </div>
            )}

            {result && (
              <>
                <div className="overflow-hidden rounded-[32px] border shadow-[0_40px_120px_-70px_rgba(14,165,233,0.35)]" style={{ borderColor: `${actionColor(result.llm_view?.action)}44` }}>
                  <div className="bg-[radial-gradient(circle_at_top_right,rgba(56,189,248,0.18),transparent_28%),radial-gradient(circle_at_bottom_left,rgba(16,185,129,0.12),transparent_24%)] bg-slate-900 p-6 md:p-8">
                    <div className="flex flex-col gap-6 xl:flex-row xl:items-start xl:justify-between">
                      <div className="max-w-4xl">
                        <div className="text-[10px] font-black uppercase tracking-[0.2em] text-slate-500 sm:text-[11px]">研究目标</div>
                        <div className="mt-3 text-xl font-black leading-tight tracking-[-0.04em] text-slate-50 sm:text-2xl md:text-4xl">
                          {result.objective}
                        </div>
                      </div>
                      <div className="rounded-2xl border border-slate-800 bg-slate-950/70 p-4 text-right">
                        <div className="text-[10px] font-black uppercase tracking-[0.18em] text-slate-500">生成时间</div>
                        <div className="mt-2 text-xs text-slate-300">{new Date(result.created_at || Date.now()).toLocaleString()}</div>
                      </div>
                    </div>

                    <div className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-6">
                      {headlineMetrics.map((item) => (
                        <MetricCard key={item.label} {...item} />
                      ))}
                    </div>

                    <div className="mt-6 grid grid-cols-1 items-start gap-6 xl:grid-cols-[0.98fr_1.02fr]">
                      <DecisionFrame result={result} plan={plan} pulse={riskPulse} intent={intentProfile} />
                      <IntentPanel intent={intentProfile} />
                    </div>

                    {plan && (
                      <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-3">
                        <MetricCard label="研究模式" value={intentProfile.modeLabel} sub={plan.horizon} tone="sky" />
                        <MetricCard label="重点市场" value={intentProfile.focusText} sub="本次研究覆盖市场" tone="emerald" />
                        <MetricCard label="核心维度" value={intentProfile.dimensionText} sub="本次重点跟踪的变量" tone="amber" />
                      </div>
                    )}
                  </div>
                </div>

                <div className="grid grid-cols-1 items-stretch gap-6 xl:grid-cols-[0.76fr_1.24fr]">
                  <RiskGauge pulse={riskPulse} />
                  <DriverStrip drivers={result.drivers} />
                </div>

                <div className="grid grid-cols-1 gap-6 2xl:grid-cols-[1.05fr_0.95fr]">
                  <AlertPanel alerts={result.alert_chains} />
                  <MacroPanel macro={result.macro} />
                </div>

                <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                  <InsightList
                    title="监控项"
                    tone="sky"
                    items={result.watch_items}
                    emptyText="暂无监控项"
                    renderItem={(item, idx) => (
                      <div key={idx} className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
                        <div className="flex items-start gap-3">
                          <div className="mt-1 h-2.5 w-2.5 rounded-full bg-sky-400" />
                          <div>
                            <div className="text-sm font-bold text-slate-100">{item.item || item}</div>
                            {item.why && <div className="mt-2 text-xs leading-relaxed text-slate-500">{item.why}</div>}
                          </div>
                        </div>
                      </div>
                    )}
                  />
                  <InsightList
                    title="预警触发器"
                    tone="amber"
                    items={result.risk_triggers}
                    emptyText="暂无预警定义"
                    renderItem={(item, idx) => (
                      <div key={idx} className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4">
                        <div className="flex items-start justify-between gap-3">
                          <div>
                            <div className="text-sm font-bold text-slate-100">{item.signal || 'Trigger'}</div>
                            {item.meaning && <div className="mt-2 text-xs leading-relaxed text-slate-500">{item.meaning}</div>}
                          </div>
                          {item.threshold && <Badge tone="amber">{item.threshold}</Badge>}
                        </div>
                      </div>
                    )}
                  />
                </div>

                <div className="grid grid-cols-1 gap-6 2xl:grid-cols-[1.05fr_0.95fr]">
                  <HistoryComparisonPanel comparison={comparison} />
                  <EvaluationPanel
                    evaluations={evaluations}
                    evaluatingHorizon={evaluatingHorizon}
                    evaluationError={evaluationError}
                    onEvaluate={triggerEvaluation}
                    runCreatedAt={result.created_at}
                  />
                </div>

                <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
                  <EtfBucket title="可交易 ETF" items={result.tradable} tone="good" />
                  <EtfBucket title="观望 ETF" items={result.caution} tone="warn" />
                  <EtfBucket title="回避 ETF" items={result.avoid} tone="bad" />
                </div>

                <div className="overflow-hidden rounded-[30px] border border-slate-800 bg-slate-900/92 shadow-[0_24px_70px_-45px_rgba(15,23,42,0.95)]">
                  <div className="flex items-center justify-between gap-3 border-b border-slate-800/80 bg-slate-900/80 p-4">
                    <div>
                      <div className="text-xs font-black uppercase tracking-[0.2em] text-sky-400 sm:text-sm">Research Dossier</div>
                      <div className="mt-1 text-xs leading-relaxed text-slate-500">多空论证、裁决逻辑与原始情报底稿</div>
                    </div>
                    <button onClick={() => setExpanded((p) => ({ ...p, report: !p.report }))} className="text-xs text-slate-500 hover:text-slate-300">
                      {expanded.report ? '收起' : '展开'}
                    </button>
                  </div>
                  {expanded.report && (
                    <div className="space-y-6 p-4 sm:p-5 md:p-6">
                      <ArchiveSummaryPanel
                        summary={archiveSummary}
                        evidenceCards={evidenceCards}
                        intelligenceMessages={intelligenceMessages}
                        eventClusters={eventClusters}
                      />

                      <EventClusterPanel clusters={eventClusters} />

                      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                        <div>
                          <div className="mb-3 text-xs font-black uppercase tracking-[0.2em] text-emerald-400">上行论据</div>
                          <div className="space-y-3">
                            {result.bull_case?.arguments?.map((arg, i) => (
                              <div key={i} className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4 text-sm leading-relaxed text-slate-400">
                                <span className="font-bold text-emerald-400">[{arg.dimension}]</span> {arg.point}
                              </div>
                            ))}
                          </div>
                        </div>
                        <div>
                          <div className="mb-3 text-xs font-black uppercase tracking-[0.2em] text-rose-400">下行论据</div>
                          <div className="space-y-3">
                            {result.bear_case?.arguments?.map((arg, i) => (
                              <div key={i} className="rounded-2xl border border-slate-800 bg-slate-950/95 p-4 text-sm leading-relaxed text-slate-400">
                                <span className="font-bold text-rose-400">[{arg.dimension}]</span> {arg.point}
                              </div>
                            ))}
                          </div>
                        </div>
                      </div>

                      <div className="grid grid-cols-1 gap-6 2xl:grid-cols-[1.05fr_0.95fr]">
                        <EvidenceDeck evidenceCards={evidenceCards} />
                        <ArchivedIntelligenceFeed messages={intelligenceMessages} />
                      </div>

                      <ThesisSpecPanel thesisSpec={result.llm_view?.thesis_spec} />

                      <div>
                        <div className="mb-3 text-xs font-black uppercase tracking-[0.2em] text-sky-400">Reasoning</div>
                        <div className="max-h-[16rem] overflow-y-auto whitespace-pre-wrap rounded-2xl border border-slate-800 bg-slate-950/95 p-4 text-sm leading-7 text-slate-300 sm:max-h-[20rem] sm:p-5">
                          {result.llm_view?.reasoning || '-'}
                        </div>
                      </div>

                      <div>
                        <div className="mb-3 text-xs font-black uppercase tracking-[0.2em] text-slate-500">Raw Intelligence Feed</div>
                        <pre className="max-h-[18rem] overflow-x-auto overflow-y-auto whitespace-pre-wrap rounded-2xl border border-slate-800 bg-black p-4 font-mono text-[11px] leading-6 text-slate-500 sm:max-h-[28rem] sm:p-5">
                          {result.market_report || '-'}
                        </pre>
                      </div>
                    </div>
                  )}
                </div>
              </>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
