import React, { useState, useEffect } from 'react';

const sigColor = (v) =>
  v === 'buy' || v === 'bullish' ? '#26a69a' :
  v === 'sell' || v === 'bearish' ? '#ef5350' : '#999';

const fmt = (v) => v != null ? Number(v).toLocaleString() : '-';

const STEP_GROUPS = [
  {
    title: '数据采集',
    steps: [
      { key: 'tech_analysis', label: '技术分析', icon: '📊' },
      { key: 'news_agent', label: '新闻采集', icon: '📰' },
      { key: 'fundamental_agent', label: '基本面', icon: '📋' },
      { key: 'macro_agent', label: '宏观数据', icon: '🌍' },
      { key: 'sector_agent', label: '板块数据', icon: '🏭' },
    ],
  },
  {
    title: '场景识别',
    steps: [
      { key: 'scene', label: '场景分析', icon: '🎯' },
    ],
  },
  {
    title: 'AI 辩论',
    steps: [
      { key: 'bull_r1', label: '多头立论', icon: '🟢' },
      { key: 'bear_r1', label: '空头立论', icon: '🔴' },
      { key: 'bull_r2', label: '多头反驳', icon: '🟢' },
      { key: 'bear_r2', label: '空头反驳', icon: '🔴' },
    ],
  },
  {
    title: '决策',
    steps: [
      { key: 'judge', label: '裁判裁决', icon: '⚖️' },
      { key: 'risk_gate', label: '风控检查', icon: '🛡️' },
    ],
  },
];

function ProgressTimeline({ steps, error, symbol, result }) {
  const [expanded, setExpanded] = useState({});
  const [now, setNow] = useState(Date.now());

  // 每秒刷新一次，用于 running 步骤的实时计时
  const hasRunning = steps?.some((s) => s.status === 'running');
  useEffect(() => {
    if (!hasRunning) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [hasRunning]);

  const toggle = (key) => {
    setExpanded((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const doneCount = steps ? steps.filter((s) => s.status === 'done').length : 0;
  const totalSteps = STEP_GROUPS.reduce((n, g) => n + g.steps.length, 0);
  const hasError = !!error;

  return (
    <div className="tl-wrap">
      <div className="tl-header">
        <span className="tl-header-title">{symbol ? `${symbol} 分析进度` : '分析进度'}</span>
        <span className="tl-header-count">{doneCount} / {totalSteps}</span>
      </div>
      <div className="tl-bar-track">
        <div className={`tl-bar-fill ${hasError ? 'error' : ''}`} style={{ width: `${(doneCount / totalSteps) * 100}%` }} />
      </div>
      {hasError && (
        <div className="tl-error">{error}</div>
      )}
      {(() => {
        const flat = [];
        STEP_GROUPS.forEach((g) => g.steps.forEach((s) => flat.push({ ...s, group: g.title })));
        let prevGroup = '';
        return flat.map((s, idx) => {
          const st = steps?.find((x) => x.step === s.key);
          const status = st?.status || 'pending';
          const hasDetail = st?.detail || st?.msg;
          const isExpanded = expanded[s.key];
          const isLast = idx === flat.length - 1;
          const showGroupTitle = s.group !== prevGroup;
          if (showGroupTitle) prevGroup = s.group;
          const groupSteps = STEP_GROUPS.find((g) => g.title === s.group).steps;
          const groupDone = groupSteps.every((gs) => steps?.find((x) => x.step === gs.key)?.status === 'done');
          const groupRunning = groupSteps.some((gs) => steps?.find((x) => x.step === gs.key)?.status === 'running');
          return (
            <React.Fragment key={s.key}>
              {showGroupTitle && (
                <div className={`tl-group-title ${groupDone ? 'done' : groupRunning ? 'running' : ''}`}>
                  {s.group}
                </div>
              )}
              <div className={`tl-step-wrap ${!isLast ? (status === 'done' ? 'has-line done' : 'has-line') : ''}`}>
                <div
                  className={`tl-step ${status} ${hasDetail ? 'clickable' : ''}`}
                  onClick={() => hasDetail && toggle(s.key)}
                >
                  <div className="tl-node-col">
                    <div className={`tl-node ${status}`}>
                      {status === 'done' && <span className="tl-check">&#10003;</span>}
                      {status === 'running' && <span className="tl-spin" />}
                    </div>
                  </div>
                  <div className="tl-content">
                    <div className="tl-row">
                      <span className="tl-icon">{s.icon}</span>
                      <span className="tl-label">{s.label}</span>
                      {status === 'done' && st?.elapsed && (
                        <span className="tl-time">{st.elapsed}s</span>
                      )}
                      {status === 'running' && st?.startAt && (
                        <span className="tl-time tl-time-running">
                          {((now - st.startAt) / 1000).toFixed(0)}s
                        </span>
                      )}
                      {hasDetail && (
                        <span className={`tl-expand-arrow ${isExpanded ? 'open' : ''}`}>&#9656;</span>
                      )}
                    </div>
                    {status === 'done' && st?.msg && (
                      <div className="tl-summary">{st.msg}</div>
                    )}
                  </div>
                </div>
                {isExpanded && hasDetail && (
                  <div className="tl-detail">
                    <div className="tl-detail-inner">{st.detail || st.msg}</div>
                  </div>
                )}
              </div>
            </React.Fragment>
          );
        });
      })()}
      {/* 最终结论 */}
      {result && !hasError && doneCount === totalSteps && (
        <div className="tl-conclusion">
          <div className="tl-conclusion-header">
            <span
              className="tl-conclusion-action"
              style={{ background: result.llm_action === 'buy' ? '#26a69a' : result.llm_action === 'sell' ? '#ef5350' : '#ff9800' }}
            >
              {(result.llm_action || result.signal || '-').toUpperCase()}
            </span>
            {result.llm_confidence != null && (
              <span className="tl-conclusion-tag">置信度 {(result.llm_confidence * 100).toFixed(0)}%</span>
            )}
            {result.llm_risk_level && (
              <span className={`tl-conclusion-tag risk-${result.llm_risk_level}`}>
                风险 {result.llm_risk_level}
              </span>
            )}
            {result.llm_sentiment && (
              <span className="tl-conclusion-tag" style={{ color: sigColor(result.llm_sentiment) }}>
                {result.llm_sentiment}
              </span>
            )}
            {result.allow_trade != null && (
              <span className="tl-conclusion-tag" style={{ color: result.allow_trade ? '#26a69a' : '#ef5350' }}>
                {result.allow_trade ? '允许交易' : '禁止交易'}
              </span>
            )}
          </div>
          <div className="tl-conclusion-price">
            ${Number(result.price).toLocaleString(undefined, { minimumFractionDigits: 2 })}
            <span style={{ color: result.change_1d > 0 ? '#26a69a' : result.change_1d < 0 ? '#ef5350' : '#999', marginLeft: 8, fontSize: 13 }}>
              {result.change_1d > 0 ? '+' : ''}{result.change_1d?.toFixed(2)}%
            </span>
          </div>
          {result.llm_narrative && (
            <div className="tl-conclusion-narrative" style={{ fontWeight: 600, color: '#d1d4dc', fontSize: 13 }}>{result.llm_narrative}</div>
          )}

          {/* 决定性因素 */}
          {result.verdict?.key_factor && (
            <div className="tl-conclusion-keyfactor">
              <span className="tl-conclusion-keyfactor-label">决定性因素</span>
              <span className="tl-conclusion-keyfactor-text">{result.verdict.key_factor}</span>
            </div>
          )}

          {/* 多空得分条 */}
          {result.verdict && (result.verdict.bull_score || result.verdict.bear_score) && (
            <div className="tl-conclusion-scorebar">
              <div className="tl-csb-bull" style={{ flex: result.verdict.bull_score || 1 }}>
                多 {result.verdict.bull_score}
              </div>
              <div className="tl-csb-bear" style={{ flex: result.verdict.bear_score || 1 }}>
                空 {result.verdict.bear_score}
              </div>
            </div>
          )}

          {/* 采纳的关键论据 */}
          {result.verdict?.bull_highlights?.length > 0 && (
            <div className="tl-conclusion-args">
              <div className="tl-conclusion-args-title" style={{ color: '#26a69a' }}>采纳的多头论据</div>
              {result.verdict.bull_highlights.map((h, i) => (
                <div key={i} className="tl-conclusion-arg bull">+ {h}</div>
              ))}
            </div>
          )}
          {result.verdict?.bear_highlights?.length > 0 && (
            <div className="tl-conclusion-args">
              <div className="tl-conclusion-args-title" style={{ color: '#ef5350' }}>采纳的空头论据</div>
              {result.verdict.bear_highlights.map((h, i) => (
                <div key={i} className="tl-conclusion-arg bear">- {h}</div>
              ))}
            </div>
          )}

          {/* 交叉反驳总结 */}
          {result.verdict?.cross_exam_summary && (
            <div className="tl-conclusion-crossexam">
              <span className="tl-conclusion-crossexam-label">交叉反驳</span>
              <p>{result.verdict.cross_exam_summary}</p>
            </div>
          )}

          {/* 独立分析推理 */}
          {result.llm_reasoning && (
            <div className="tl-conclusion-reasoning">
              <span className="tl-conclusion-reasoning-label">分析师独立推理</span>
              <p>{result.llm_reasoning}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function AnalysisPanel({ data, loading, steps, error, symbol }) {
  const showTimeline = steps && steps.length > 0;

  // 纯 loading 无 steps
  if (loading && !showTimeline) {
    return <div className="panel-area"><p className="panel-hint">Analyzing...</p></div>;
  }

  // 无任何内容
  if (!data && !showTimeline) {
    return <div className="panel-area"><p className="panel-hint">Enter a stock symbol and run analysis</p></div>;
  }

  const sigBg = data?.signal === 'buy' ? '#26a69a' : data?.signal === 'sell' ? '#ef5350' : '#ff9800';

  return (
    <>
      {/* 进度时间线：loading 中或完成后都显示 */}
      {showTimeline && (
        <div className="panel-area">
          <ProgressTimeline steps={steps} error={error} symbol={symbol} result={data} />
        </div>
      )}

      {/* 分析结果 */}
      {data && (
        <div className="panel-area">
          <div className="signal-row">
            <span className="signal-badge" style={{ background: sigBg }}>
              {(data.signal || '-').toUpperCase()}
            </span>
            <span className="strength">{data.strength_score?.toFixed(2)}</span>
            {data.llm_action && (
              <span style={{ color: sigColor(data.llm_action), fontWeight: 600, fontSize: 13, marginLeft: 8 }}>
                LLM: {data.llm_action.toUpperCase()}
              </span>
            )}
            {data.allow_trade != null && (
              <span style={{
                color: data.allow_trade ? '#26a69a' : '#ef5350',
                fontSize: 12, marginLeft: 8,
              }}>
                {data.allow_trade ? 'TRADE OK' : 'NO TRADE'}
              </span>
            )}
          </div>
          <div className="panel-grid">
            <div className="panel-item"><span className="label">Symbol</span><span className="value">{data.symbol}</span></div>
            <div className="panel-item"><span className="label">Price</span><span className="value">${fmt(data.price)}</span></div>
            <div className="panel-item"><span className="label">Trend</span><span className="value">{data.trend}</span></div>
            <div className="panel-item"><span className="label">RSI</span><span className="value">{data.rsi?.toFixed(1)}</span></div>
            <div className="panel-item"><span className="label">Volatility</span><span className="value">{data.volatility}</span></div>
            <div className="panel-item"><span className="label">Volume</span><span className="value">{data.volume_trend}</span></div>
            <div className="panel-item"><span className="label">Breakout</span><span className="value">{data.breakout ? 'YES' : 'NO'}</span></div>
            <div className="panel-item"><span className="label">1D Change</span><span className="value" style={{ color: data.change_1d > 0 ? '#26a69a' : data.change_1d < 0 ? '#ef5350' : '#999' }}>{data.change_1d?.toFixed(2)}%</span></div>
            {data.llm_confidence != null && (
              <div className="panel-item"><span className="label">Confidence</span><span className="value">{data.llm_confidence.toFixed(2)}</span></div>
            )}
            {data.llm_risk_level && (
              <div className="panel-item"><span className="label">Risk</span><span className="value">{data.llm_risk_level}</span></div>
            )}
          </div>
          {data.llm_narrative && (
            <p style={{ marginTop: 12, fontSize: 13, color: '#d1d4dc', lineHeight: 1.5, fontWeight: 600 }}>{data.llm_narrative}</p>
          )}
          {data.verdict?.key_factor && (
            <div style={{ marginTop: 8, fontSize: 12, color: '#aaa', lineHeight: 1.5 }}>
              <span style={{ color: '#ff9800', marginRight: 6 }}>决定性因素</span>{data.verdict.key_factor}
            </div>
          )}
          {data.llm_reasoning && (
            <p style={{ marginTop: 8, fontSize: 12, color: '#999', lineHeight: 1.6, whiteSpace: 'pre-line' }}>{data.llm_reasoning}</p>
          )}
        </div>
      )}
    </>
  );
}
