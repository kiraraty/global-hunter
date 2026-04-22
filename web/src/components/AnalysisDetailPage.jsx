import React, { useEffect, useState } from 'react';
import { fetchAnalysisDetail, saveHumanLabel } from '../api/client';

/* ── tiny helpers ─────────────────────────────────────────── */

const sigColor = (v) =>
  v === 'buy' || v === 'bullish' || v === 'long' ? '#26a69a' :
  v === 'sell' || v === 'bearish' || v === 'short' ? '#ef5350' : '#999';

const riskColor = (v) =>
  v === 'high' ? '#ef5350' : v === 'low' ? '#26a69a' : '#ff9800';

const pctSpan = (v) => {
  if (v == null) return <span style={{ color: '#666' }}>-</span>;
  const c = v > 0.5 ? '#26a69a' : v < -0.5 ? '#ef5350' : '#999';
  return <span style={{ color: c, fontWeight: 600 }}>{v >= 0 ? '+' : ''}{Number(v).toFixed(2)}%</span>;
};

const fmt = (v) => v != null ? Number(v).toLocaleString() : '-';

const Row = ({ label, children }) => (
  <div className="detail-meta-row">
    <span className="detail-label">{label}</span>
    <span>{children}</span>
  </div>
);

const Card = ({ title, children }) => (
  <div className="dp-card">
    <h4 className="dp-card-title">{title}</h4>
    {children}
  </div>
);

const MiniTable = ({ columns, rows }) => {
  if (!rows || rows.length === 0) return <p className="panel-hint">No data</p>;
  return (
    <div className="table-wrap">
      <table className="dp-table">
        <thead>
          <tr>{columns.map((c, i) => <th key={i}>{c.label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {columns.map((c, j) => <td key={j}>{c.render ? c.render(r) : r[c.key]}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};

const LABELS = [
  { value: 'correct', text: 'Correct', icon: '\u2713', color: '#26a69a', bg: 'rgba(38,166,154,0.10)' },
  { value: 'wrong', text: 'Wrong', icon: '\u2717', color: '#ef5350', bg: 'rgba(239,83,80,0.10)' },
  { value: 'neutral', text: 'Neutral', icon: '\u2014', color: '#ff9800', bg: 'rgba(255,152,0,0.10)' },
];

/* ── Section: Overview ────────────────────────────────────── */

function OverviewSection({ d }) {
  return (
    <Card title="Overview">
      <Row label="Rule Signal">
        <span style={{ color: sigColor(d.rule_signal), fontWeight: 600 }}>
          {(d.rule_signal || d.signal || '-').toUpperCase()}
        </span>
      </Row>
      <Row label="LLM Action">
        <span style={{ color: sigColor(d.llm_action), fontWeight: 600 }}>
          {(d.llm_action || '-').toUpperCase()}
        </span>
      </Row>
      <Row label="Final Signal">
        <span style={{ color: sigColor(d.signal), fontWeight: 600 }}>
          {(d.signal || '-').toUpperCase()}
        </span>
      </Row>
      <Row label="Confidence">{d.llm_confidence != null ? d.llm_confidence.toFixed(2) : '-'}</Row>
      <Row label="Risk">
        <span style={{ color: riskColor(d.llm_risk_level) }}>{d.llm_risk_level || '-'}</span>
      </Row>
      <Row label="Allow Trade">{d.allow_trade != null ? (d.allow_trade ? 'YES' : 'NO') : '-'}</Row>
      <Row label="Sentiment">{d.llm_sentiment || '-'}</Row>
      {d.llm_narrative && (
        <div className="dp-narrative">
          <span className="detail-label">Narrative</span>
          <p>{d.llm_narrative}</p>
        </div>
      )}
    </Card>
  );
}

/* ── Section: Debate (bull / bear) ────────────────────────── */

function DebateSection({ title, data }) {
  if (!data) return <Card title={title}><p className="panel-hint">No data</p></Card>;

  const strengthColor = (s) =>
    s === 'strong' ? '#26a69a' : s === 'moderate' ? '#ff9800' : '#ef5350';

  const effectColor = (e) =>
    e === 'strong' ? '#26a69a' : e === 'moderate' ? '#ff9800' : '#ef5350';

  const argColumns = [
    { label: 'Dimension', key: 'dimension' },
    { label: 'Argument', key: 'point', render: (r) => <span className="dp-wrap-cell">{r.point}</span> },
    { label: 'Strength', render: (r) => (
      <span style={{ color: strengthColor(r.strength), fontWeight: 600 }}>{r.strength}</span>
    )},
    { label: 'Data', key: 'data', render: (r) => <span className="dp-wrap-cell dp-muted">{r.data}</span> },
  ];

  const hasRound2 = !!data.round1;

  if (!hasRound2) {
    return (
      <Card title={title}>
        <MiniTable columns={argColumns} rows={data.arguments} />
        <div className="dp-debate-footer">
          <Row label="Biggest Risk"><span className="dp-wrap-cell">{data.biggest_risk || '-'}</span></Row>
          <Row label="Confidence">{data.confidence != null ? data.confidence.toFixed(2) : '-'}</Row>
          <Row label="Suggested">{data.suggested_action || '-'}</Row>
        </div>
      </Card>
    );
  }

  const r1 = data.round1;
  const r2 = data.round2 || {};
  const rebuttals = r2.rebuttals || [];
  const concessions = r2.concessions || [];
  const newArgs = r2.new_arguments || [];
  const confChanged = r1.confidence != null && r2.revised_confidence != null
    && r1.confidence !== r2.revised_confidence;

  return (
    <Card title={title}>
      <h5 className="dp-sub-title">Round 1</h5>
      <MiniTable columns={argColumns} rows={r1.arguments} />
      <div className="dp-debate-footer" style={{ marginBottom: 12 }}>
        <Row label="Biggest Risk"><span className="dp-wrap-cell">{r1.biggest_risk || '-'}</span></Row>
        <Row label="R1 Confidence">{r1.confidence != null ? r1.confidence.toFixed(2) : '-'}</Row>
        <Row label="R1 Suggested">{r1.suggested_action || '-'}</Row>
      </div>

      <h5 className="dp-sub-title">Round 2 — Cross-Examination</h5>
      {rebuttals.length > 0 && (
        <div style={{ marginBottom: 8 }}>
          <span className="detail-label" style={{ fontSize: 11 }}>Rebuttals</span>
          {rebuttals.map((rb, i) => (
            <div key={i} className="rebuttal-item">
              <div className="rebuttal-target">{rb.target}</div>
              <div className="rebuttal-text">{rb.rebuttal}</div>
              <span style={{ color: effectColor(rb.effectiveness), fontSize: 11, fontWeight: 600 }}>{rb.effectiveness}</span>
            </div>
          ))}
        </div>
      )}
      {concessions.length > 0 && (
        <div style={{ marginBottom: 8 }}>
          <span className="detail-label" style={{ fontSize: 11 }}>Concessions</span>
          <ul className="verdict-list verdict-rebuttal">
            {concessions.map((c, i) => <li key={i}>{c}</li>)}
          </ul>
        </div>
      )}
      {newArgs.length > 0 && (
        <div style={{ marginBottom: 8 }}>
          <span className="detail-label" style={{ fontSize: 11 }}>New Arguments</span>
          <MiniTable columns={argColumns} rows={newArgs} />
        </div>
      )}
      <div className="dp-debate-footer">
        <Row label="R2 Confidence">
          <span style={{ fontWeight: 600 }}>
            {r2.revised_confidence != null ? r2.revised_confidence.toFixed(2) : '-'}
          </span>
          {confChanged && (
            <span style={{
              color: r2.revised_confidence > r1.confidence ? '#26a69a' : '#ef5350',
              fontSize: 11, marginLeft: 6,
            }}>
              ({r2.revised_confidence > r1.confidence ? '+' : ''}{(r2.revised_confidence - r1.confidence).toFixed(2)})
            </span>
          )}
        </Row>
        <Row label="R2 Action">{r2.revised_action || '-'}</Row>
        {r2.confidence_change_reason && (
          <Row label="Change Reason"><span className="dp-wrap-cell dp-muted">{r2.confidence_change_reason}</span></Row>
        )}
      </div>
    </Card>
  );
}

/* ── Section: Verdict ─────────────────────────────────────── */

function VerdictSection({ verdict, reasoning }) {
  if (!verdict) return <Card title="Judge Verdict"><p className="panel-hint">No data</p></Card>;

  const bullW = verdict.bull_score || 0;
  const bearW = verdict.bear_score || 0;
  const winColor = bullW >= bearW ? '#26a69a' : '#ef5350';

  return (
    <Card title="Judge Verdict">
      <div className="dp-verdict-bar">
        <div className="dp-vb-bull" style={{ flex: bullW }}><span>Bull {bullW}</span></div>
        <div className="dp-vb-bear" style={{ flex: bearW }}><span>Bear {bearW}</span></div>
      </div>
      <Row label="Winner"><span style={{ color: winColor, fontWeight: 700 }}>{bullW >= bearW ? 'BULL' : 'BEAR'}</span></Row>
      <Row label="Key Factor"><span className="dp-wrap-cell">{verdict.key_factor || '-'}</span></Row>

      {(verdict.bull_highlights || []).length > 0 && (
        <div style={{ marginTop: 10 }}>
          <h5 className="dp-sub-title" style={{ color: '#26a69a' }}>Adopted Bull Arguments</h5>
          <ul className="verdict-list verdict-bull">
            {verdict.bull_highlights.map((h, i) => <li key={i}>{h}</li>)}
          </ul>
        </div>
      )}
      {(verdict.bear_highlights || []).length > 0 && (
        <div style={{ marginTop: 8 }}>
          <h5 className="dp-sub-title" style={{ color: '#ef5350' }}>Adopted Bear Arguments</h5>
          <ul className="verdict-list verdict-bear">
            {verdict.bear_highlights.map((h, i) => <li key={i}>{h}</li>)}
          </ul>
        </div>
      )}
      {verdict.cross_exam_summary && (
        <div className="dp-narrative" style={{ marginTop: 10 }}>
          <span className="detail-label">Cross-Examination Summary</span>
          <p>{verdict.cross_exam_summary}</p>
        </div>
      )}
      {reasoning && (
        <div className="dp-narrative" style={{ marginTop: 10 }}>
          <span className="detail-label">Reasoning</span>
          <p>{reasoning}</p>
        </div>
      )}
    </Card>
  );
}

/* ── Section: Price Verification ──────────────────────────── */

function PriceVerificationSection({ d }) {
  const items = [
    { label: '1D', price: d.price_after_1d, change: d.price_change_1d },
    { label: '1W', price: d.price_after_1w, change: d.price_change_1w },
  ];
  const hasAny = items.some(i => i.price != null);

  return (
    <Card title="Price Verification">
      <Row label="Analysis Price">${fmt(d.price)}</Row>
      {!hasAny ? (
        <p className="panel-hint" style={{ margin: '8px 0 0' }}>Pending (auto backfill)</p>
      ) : (
        items.map(({ label, price, change }) => (
          <Row key={label} label={`After ${label}`}>
            {price == null ? (
              <span style={{ color: '#666' }}>pending...</span>
            ) : (
              <span>${fmt(price)} {pctSpan(change)}</span>
            )}
          </Row>
        ))
      )}
    </Card>
  );
}

/* ── Section: Label ───────────────────────────────────────── */

function LabelSection({ detail, onLabelSaved }) {
  const [label, setLabel] = useState(detail.human_label || '');
  const [note, setNote] = useState(detail.human_note || '');
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  const handleSave = async () => {
    if (!label) return;
    setSaving(true);
    try {
      await saveHumanLabel(detail.id, label, note || null);
      setSaved(true);
      onLabelSaved && onLabelSaved(detail.id, label);
      setTimeout(() => setSaved(false), 2000);
    } catch (_) {}
    setSaving(false);
  };

  const dirty = label !== (detail.human_label || '') || note !== (detail.human_note || '');

  return (
    <Card title="Human Label">
      <div className="label-btns">
        {LABELS.map(l => (
          <button
            key={l.value}
            className={`label-btn ${label === l.value ? 'active' : ''}`}
            style={label === l.value ? { background: l.bg, borderColor: l.color, color: l.color } : {}}
            onClick={() => { setLabel(l.value); setSaved(false); }}
          >
            <span className="label-btn-icon">{l.icon}</span>
            <span>{l.text}</span>
          </button>
        ))}
      </div>
      <textarea
        className="label-note"
        placeholder="Add a note about this decision..."
        value={note}
        onChange={e => { setNote(e.target.value); setSaved(false); }}
        rows={2}
      />
      <div className="label-footer">
        <button
          className={`label-save-btn ${saved ? 'saved' : ''}`}
          onClick={handleSave}
          disabled={!label || saving || (!dirty && saved)}
        >
          {saving ? 'Saving...' : saved ? 'Saved' : 'Save'}
        </button>
        {saved && <span className="label-saved-hint">Label saved</span>}
      </div>
    </Card>
  );
}

/* ── Section: Technical ───────────────────────────────────── */

function TechSection({ d }) {
  const ts = d.tech_summary;
  return (
    <Card title="Technical">
      <Row label="Signal">
        <span style={{ color: sigColor(d.signal), fontWeight: 600 }}>{(d.signal || '-').toUpperCase()}</span>
      </Row>
      <Row label="Trend">{d.trend || ts?.trend || '-'}</Row>
      <Row label="RSI">{d.rsi != null ? d.rsi.toFixed(1) : '-'}</Row>
      <Row label="Volatility">{d.volatility || '-'}</Row>
      <Row label="Volume Trend">{d.volume_trend || '-'}</Row>
      <Row label="Breakout">{d.breakout != null ? (d.breakout ? 'YES' : 'NO') : '-'}</Row>
      <Row label="Strength">{d.strength_score != null ? d.strength_score.toFixed(2) : '-'}</Row>
      <Row label="Price">${fmt(d.price)}</Row>
      <Row label="1D Change">{pctSpan(d.change_1d)}</Row>
      <Row label="Volume">{fmt(d.volume)}</Row>
    </Card>
  );
}

/* ── Section: Fundamental ─────────────────────────────────── */

function FundamentalSection({ fundamental }) {
  if (!fundamental) return <Card title="Fundamental"><p className="panel-hint">No data</p></Card>;

  const val = fundamental.valuation || {};
  const analyst = fundamental.analyst || {};
  const ratings = analyst.ratings || [];

  return (
    <Card title="Fundamental">
      {Object.keys(val).length > 0 && (
        <>
          <h5 className="dp-sub-title">Valuation</h5>
          {val.pe_trailing != null && <Row label="PE (TTM)">{val.pe_trailing.toFixed(1)}</Row>}
          {val.pe_forward != null && <Row label="PE (Fwd)">{val.pe_forward.toFixed(1)}</Row>}
          {val.peg != null && <Row label="PEG">{val.peg.toFixed(2)}</Row>}
          {val.pb != null && <Row label="P/B">{val.pb.toFixed(2)}</Row>}
          {val.ps != null && <Row label="P/S">{val.ps.toFixed(2)}</Row>}
          {val.dividend_yield != null && <Row label="Div Yield">{(val.dividend_yield * 100).toFixed(2)}%</Row>}
          {val.market_cap != null && <Row label="Market Cap">${(val.market_cap / 1e9).toFixed(1)}B</Row>}
        </>
      )}
      {Object.keys(analyst).length > 0 && (
        <>
          <h5 className="dp-sub-title">Analyst Consensus</h5>
          {analyst.consensus && <Row label="Consensus"><span style={{ color: sigColor(analyst.consensus), fontWeight: 600 }}>{analyst.consensus.toUpperCase()}</span></Row>}
          {analyst.target_price != null && <Row label="Target Price">${fmt(analyst.target_price)}</Row>}
          {analyst.num_analysts != null && <Row label="# Analysts">{analyst.num_analysts}</Row>}
          {ratings.length > 0 && (
            <MiniTable
              columns={[
                { label: 'Firm', key: 'firm' },
                { label: 'Rating', key: 'rating', render: (r) => <span style={{ color: sigColor(r.rating) }}>{r.rating}</span> },
                { label: 'Target', key: 'target', render: (r) => r.target ? `$${r.target}` : '-' },
              ]}
              rows={ratings.slice(0, 5)}
            />
          )}
        </>
      )}
      {fundamental.earnings_growth != null && <Row label="Earnings Growth">{(fundamental.earnings_growth * 100).toFixed(1)}%</Row>}
      {fundamental.revenue_growth != null && <Row label="Revenue Growth">{(fundamental.revenue_growth * 100).toFixed(1)}%</Row>}
      {fundamental.fundamental_signal && (
        <Row label="Signal">
          <span style={{ color: sigColor(fundamental.fundamental_signal), fontWeight: 600 }}>
            {fundamental.fundamental_signal.toUpperCase()}
          </span>
        </Row>
      )}
      {fundamental.fundamental_summary && (
        <div className="dp-narrative">
          <span className="detail-label">Summary</span>
          <p>{fundamental.fundamental_summary}</p>
        </div>
      )}
    </Card>
  );
}

/* ── Section: Sector ──────────────────────────────────────── */

function SectorSection({ sector }) {
  if (!sector) return <Card title="Sector"><p className="panel-hint">No data</p></Card>;

  const perf = sector.sector_performance || {};
  const peers = sector.industry_peers || [];

  return (
    <Card title="Sector">
      <Row label="Sector">{sector.sector || '-'}</Row>
      <Row label="Industry">{sector.industry || '-'}</Row>
      {sector.sector_etf && <Row label="Sector ETF">{sector.sector_etf}</Row>}
      {Object.keys(perf).length > 0 && (
        <>
          <h5 className="dp-sub-title">ETF Performance</h5>
          {perf['1d'] != null && <Row label="1D">{pctSpan(perf['1d'])}</Row>}
          {perf['1w'] != null && <Row label="1W">{pctSpan(perf['1w'])}</Row>}
          {perf['1m'] != null && <Row label="1M">{pctSpan(perf['1m'])}</Row>}
          {perf['3m'] != null && <Row label="3M">{pctSpan(perf['3m'])}</Row>}
        </>
      )}
      {sector.sector_vs_spy != null && (
        <Row label="vs SPY">{pctSpan(sector.sector_vs_spy)}</Row>
      )}
      {sector.sector_rank != null && (
        <Row label="Sector Rank">#{sector.sector_rank} / 11</Row>
      )}
      {peers.length > 0 && (
        <>
          <h5 className="dp-sub-title">Industry Peers</h5>
          <MiniTable
            columns={[
              { label: 'Symbol', key: 'symbol', render: (r) => <span style={{ fontWeight: 600 }}>{r.symbol || r}</span> },
              { label: 'Price', key: 'price', render: (r) => r.price ? `$${fmt(r.price)}` : '-' },
              { label: '1M%', key: 'change_1m', render: (r) => r.change_1m != null ? pctSpan(r.change_1m) : '-' },
            ]}
            rows={peers.map(p => typeof p === 'string' ? { symbol: p } : p)}
          />
        </>
      )}
      {sector.sector_signal && (
        <Row label="Signal">
          <span style={{ color: sigColor(sector.sector_signal), fontWeight: 600 }}>
            {sector.sector_signal.toUpperCase()}
          </span>
        </Row>
      )}
      {sector.sector_summary && (
        <div className="dp-narrative">
          <span className="detail-label">Summary</span>
          <p>{sector.sector_summary}</p>
        </div>
      )}
    </Card>
  );
}

/* ── Section: Macro ───────────────────────────────────────── */

function MacroSection({ macro }) {
  if (!macro) return <Card title="Macro"><p className="panel-hint">No data</p></Card>;

  const etfKeys = ['spy', 'qqq', 'gld', 'tlt', 'uup'];
  const etfRows = etfKeys
    .filter(k => macro[k])
    .map(k => ({ ticker: k.toUpperCase(), ...macro[k] }));

  const events = macro.upcoming_events || [];

  return (
    <Card title="Macro">
      {etfRows.length > 0 && (
        <MiniTable
          columns={[
            { label: 'ETF', key: 'ticker' },
            { label: 'Price', render: (r) => `$${fmt(r.price)}` },
            { label: 'Change', render: (r) => pctSpan(r.change_pct) },
            { label: 'Signal', render: (r) => <span style={{ color: sigColor(r.signal) }}>{r.signal || '-'}</span> },
          ]}
          rows={etfRows}
        />
      )}
      {events.length > 0 && (
        <>
          <h5 className="dp-sub-title">Economic Calendar</h5>
          <MiniTable
            columns={[
              { label: 'Event', key: 'event', render: (r) => <span className="dp-wrap-cell">{r.event}</span> },
              { label: 'Impact', key: 'impact' },
              { label: 'Days', key: 'days_away' },
            ]}
            rows={events}
          />
        </>
      )}
      <div style={{ marginTop: 8 }}>
        <Row label="Macro Bias">
          <span style={{ color: sigColor(macro.macro_bias), fontWeight: 600 }}>
            {(macro.macro_bias || '-').toUpperCase()}
          </span>
        </Row>
        {macro.macro_summary && (
          <div className="dp-narrative">
            <span className="detail-label">Summary</span>
            <p>{macro.macro_summary}</p>
          </div>
        )}
      </div>
    </Card>
  );
}

/* ── Section: News ────────────────────────────────────────── */

function NewsSection({ news }) {
  if (!news) return <Card title="News"><p className="panel-hint">No data</p></Card>;

  const newsList = Array.isArray(news) ? news : (news?.top_news || news?.company_news || []);
  const newsSummary = !Array.isArray(news) ? (news?.summary || news?.news_summary) : null;
  const trump = (!Array.isArray(news) && news?.trump) || null;

  return (
    <Card title="News">
      {newsSummary && (
        <div className="dp-narrative" style={{ marginBottom: 8 }}>
          <span className="detail-label">Summary</span>
          <p>{newsSummary}</p>
        </div>
      )}
      {newsList.length > 0 ? (
        <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
          {newsList.slice(0, 10).map((n, i) => {
            if (typeof n === 'string') return <li key={i} style={{ fontSize: 12, color: '#aaa', padding: '3px 0', borderBottom: '1px solid #16213e', lineHeight: 1.4 }}>{n}</li>;
            return (
              <li key={i} style={{ fontSize: 12, color: '#aaa', padding: '3px 0', borderBottom: '1px solid #16213e', lineHeight: 1.4 }}>
                {n.source && <span style={{ color: '#4a90d9', fontSize: 11 }}>[{n.source}] </span>}
                {n.headline || n.title || n.summary}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="panel-hint">No news</p>
      )}
      {trump && trump.daily_summary && trump.daily_summary.items && trump.daily_summary.items.length > 0 && (
        <div style={{ marginTop: 10 }}>
          <h5 className="dp-sub-title">Political Dynamics</h5>
          <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
            {trump.daily_summary.items.slice(0, 5).map((item, i) => (
              <li key={i} style={{ fontSize: 12, color: '#aaa', padding: '3px 0', borderBottom: '1px solid #16213e' }}>{item}</li>
            ))}
          </ul>
          {trump.signal && <Row label="Signal"><span className="dp-wrap-cell">{trump.signal}</span></Row>}
        </div>
      )}
    </Card>
  );
}

/* ── Section: LLM Trace ──────────────────────────────────── */

function LLMTraceSection({ detail }) {
  const hasRound2 = !!detail.bull_case?.round1;
  const [activeAgent, setActiveAgent] = useState(hasRound2 ? 'bull_r1' : 'bull');

  const agents = hasRound2
    ? [
        { key: 'bull_r1', label: 'Bull R1', color: '#26a69a' },
        { key: 'bear_r1', label: 'Bear R1', color: '#ef5350' },
        { key: 'bull_r2', label: 'Bull R2', color: '#26a69a' },
        { key: 'bear_r2', label: 'Bear R2', color: '#ef5350' },
        { key: 'judge', label: 'Judge', color: '#4a90d9' },
      ]
    : [
        { key: 'bull', label: 'Bull', color: '#26a69a' },
        { key: 'bear', label: 'Bear', color: '#ef5350' },
        { key: 'judge', label: 'Judge', color: '#4a90d9' },
      ];

  const getPrompt = () => {
    if (activeAgent === 'bull') return detail.bull_case?._prompt || '';
    if (activeAgent === 'bear') return detail.bear_case?._prompt || '';
    if (activeAgent === 'bull_r1') return detail.bull_case?.round1?._prompt || '';
    if (activeAgent === 'bear_r1') return detail.bear_case?.round1?._prompt || '';
    if (activeAgent === 'bull_r2') return detail.bull_case?.round2?._prompt || '';
    if (activeAgent === 'bear_r2') return detail.bear_case?.round2?._prompt || '';
    return detail.llm_prompt || '';
  };

  const getResponse = () => {
    if (activeAgent === 'bull') return detail.bull_case?._response || '';
    if (activeAgent === 'bear') return detail.bear_case?._response || '';
    if (activeAgent === 'bull_r1') return detail.bull_case?.round1?._response || '';
    if (activeAgent === 'bear_r1') return detail.bear_case?.round1?._response || '';
    if (activeAgent === 'bull_r2') return detail.bull_case?.round2?._response || '';
    if (activeAgent === 'bear_r2') return detail.bear_case?.round2?._response || '';
    return detail.llm_response || '';
  };

  const prompt = getPrompt();
  const response = getResponse();

  return (
    <div className="llm-trace">
      <div className="llm-trace-tabs">
        {agents.map(a => (
          <button
            key={a.key}
            className={`llm-trace-tab ${activeAgent === a.key ? 'active' : ''}`}
            style={activeAgent === a.key ? { borderBottomColor: a.color, color: a.color } : {}}
            onClick={() => setActiveAgent(a.key)}
          >
            {a.label}
          </button>
        ))}
        {detail.llm_model && (
          <span className="llm-trace-model">Model: {detail.llm_model}</span>
        )}
      </div>
      <div className="llm-trace-body">
        <div className="llm-trace-block">
          <div className="llm-trace-label">
            <span className="llm-trace-tag input">INPUT</span>
            Prompt
            {prompt && <span className="llm-trace-len">{prompt.length.toLocaleString()} chars</span>}
          </div>
          <pre className="llm-trace-pre">{prompt || 'No prompt data'}</pre>
        </div>
        <div className="llm-trace-block">
          <div className="llm-trace-label">
            <span className="llm-trace-tag output">OUTPUT</span>
            Response
            {response && <span className="llm-trace-len">{response.length.toLocaleString()} chars</span>}
          </div>
          <pre className="llm-trace-pre">{response || 'No response data'}</pre>
        </div>
      </div>
    </div>
  );
}

/* ── Main Page Component ──────────────────────────────────── */

export default function AnalysisDetailPage({ recordId, onBack, onLabelSaved }) {
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState('analysis');

  useEffect(() => {
    setLoading(true);
    fetchAnalysisDetail(recordId)
      .then(setDetail)
      .catch(() => setDetail(null))
      .finally(() => setLoading(false));
  }, [recordId]);

  if (loading) {
    return (
      <div className="dp-page">
        <div className="dp-header">
          <button className="dp-back" onClick={onBack}>Back</button>
        </div>
        <p className="panel-hint" style={{ padding: 40 }}>Loading...</p>
      </div>
    );
  }

  if (!detail) {
    return (
      <div className="dp-page">
        <div className="dp-header">
          <button className="dp-back" onClick={onBack}>Back</button>
        </div>
        <p className="panel-hint" style={{ padding: 40 }}>Failed to load record #{recordId}</p>
      </div>
    );
  }

  const time = new Date(detail.created_at).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' });
  const lblInfo = detail.human_label ? LABELS.find(l => l.value === detail.human_label) : null;

  return (
    <div className="dp-page">
      <div className="dp-header">
        <button className="dp-back" onClick={onBack}>Back</button>
        <div className="dp-header-info">
          <span className="dp-title">Analysis #{detail.id}</span>
          <span className="dp-meta">{detail.symbol} · {detail.timeframe} · {time}</span>
        </div>
        {lblInfo && (
          <span className="dp-header-label" style={{ color: lblInfo.color }}>{lblInfo.text}</span>
        )}
      </div>

      <div className="dp-tabs">
        <button className={`dp-tab ${activeTab === 'analysis' ? 'active' : ''}`} onClick={() => setActiveTab('analysis')}>Analysis</button>
        <button className={`dp-tab ${activeTab === 'llm' ? 'active' : ''}`} onClick={() => setActiveTab('llm')}>LLM Trace</button>
      </div>

      {activeTab === 'analysis' ? (
        <div className="dp-columns">
          <div className="dp-col-left">
            <OverviewSection d={detail} />
            <DebateSection title="Bull Case" data={detail.bull_case} />
            <DebateSection title="Bear Case" data={detail.bear_case} />
            <VerdictSection verdict={detail.verdict} reasoning={detail.llm_reasoning} />
            <PriceVerificationSection d={detail} />
            <LabelSection detail={detail} onLabelSaved={(id, label) => {
              setDetail(prev => ({ ...prev, human_label: label }));
              onLabelSaved && onLabelSaved(id, label);
            }} />
          </div>
          <div className="dp-col-right">
            <TechSection d={detail} />
            <FundamentalSection fundamental={detail.fundamental} />
            <SectorSection sector={detail.sector} />
            <MacroSection macro={detail.macro} />
            <NewsSection news={detail.news} />
          </div>
        </div>
      ) : (
        <LLMTraceSection detail={detail} />
      )}
    </div>
  );
}
