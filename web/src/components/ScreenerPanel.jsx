import React, { useState, useCallback, useEffect, useRef } from 'react';
import {
  runScreener, fetchScreenerHistory, fetchScreenerDetail,
  triggerBatchAnalysis, pollBatchStatus,
  runPicker, linkPickerBatch, searchStocks,
} from '../api/client';

const fmt = (v) => v != null ? Number(v).toLocaleString() : '-';

/* ── Sector definitions ─────────────────────────────────── */

const GICS_SECTORS = [
  { key: 'tech', label: 'Tech' },
  { key: 'finance', label: 'Finance' },
  { key: 'healthcare', label: 'Health' },
  { key: 'energy', label: 'Energy' },
  { key: 'industrials', label: 'Industrial' },
  { key: 'consumer_cyclical', label: 'Cyclical' },
  { key: 'consumer_defensive', label: 'Staples' },
  { key: 'communication', label: 'Comms' },
  { key: 'real_estate', label: 'Real Est.' },
  { key: 'utilities', label: 'Utilities' },
  { key: 'materials', label: 'Materials' },
];

const THEME_SECTORS = [
  { key: 'sp500', label: 'S&P 500', desc: '标普500' },
  { key: 'nasdaq100', label: 'NDX 100', desc: '纳斯达克100' },
  { key: 'semiconductor', label: 'Semis', desc: '半导体' },
  { key: 'ai', label: 'AI', desc: '人工智能' },
  { key: 'crypto', label: 'Crypto', desc: '加密货币' },
  { key: 'china', label: 'China', desc: '中概股' },
  { key: 'defense', label: 'Defense', desc: '国防军工' },
  { key: 'clean_energy', label: 'Clean Energy', desc: '清洁能源' },
  { key: 'cybersecurity', label: 'Cyber', desc: '网络安全' },
  { key: 'cloud', label: 'Cloud', desc: '云计算' },
  { key: 'biotech', label: 'Biotech', desc: '生物科技' },
  { key: 'ev', label: 'EV', desc: '电动车' },
  { key: 'space', label: 'Space', desc: '太空航天' },
  { key: 'gold_miners', label: 'Gold', desc: '黄金矿业' },
  { key: 'robotics', label: 'Robotics', desc: '机器人' },
  { key: 'nuclear', label: 'Nuclear', desc: '核能铀矿' },
  { key: 'lithium', label: 'Lithium', desc: '锂电池' },
  { key: 'fintech', label: 'Fintech', desc: '金融科技' },
];

/* ── Sub-components ─────────────────────────────────────── */

function AnalysisBadge({ info }) {
  if (!info) return null;
  const { status, llm_action, llm_confidence } = info;
  if (status === 'pending') return <span className="sp-badge queued">Queued</span>;
  if (status === 'running') return <span className="sp-badge analyzing">Analyzing...</span>;
  if (status === 'failed') return <span className="sp-badge failed">Failed</span>;
  if (status === 'done' && llm_action) {
    const cls = llm_action === 'buy' ? 'buy' : llm_action === 'sell' ? 'sell' : 'hold';
    const conf = llm_confidence != null ? ` ${Math.round(llm_confidence * 100)}%` : '';
    return <span className={`sp-badge ${cls}`}>{llm_action.toUpperCase()}{conf}</span>;
  }
  return null;
}

function SearchBox({ onSelect }) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState([]);
  const [open, setOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const timerRef = useRef(null);
  const boxRef = useRef(null);

  useEffect(() => {
    const handler = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  const doSearch = useCallback(async (q) => {
    if (!q || q.length < 1) { setResults([]); setOpen(false); return; }
    setSearching(true);
    try {
      const data = await searchStocks(q, 12);
      setResults(data.results || []);
      setOpen(true);
    } catch (_) {
      setResults([]);
    } finally {
      setSearching(false);
    }
  }, []);

  const handleChange = (e) => {
    const v = e.target.value;
    setQuery(v);
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => doSearch(v.trim()), 300);
  };

  const handleSelect = (sym) => {
    setQuery('');
    setResults([]);
    setOpen(false);
    onSelect(sym);
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && query.trim()) {
      onSelect(query.trim().toUpperCase());
      setQuery('');
      setResults([]);
      setOpen(false);
    }
  };

  return (
    <div className="sp-search" ref={boxRef}>
      <input
        className="sp-search-input"
        value={query}
        onChange={handleChange}
        onKeyDown={handleKeyDown}
        onFocus={() => results.length > 0 && setOpen(true)}
        placeholder="Search symbol or name..."
      />
      {searching && <span className="sp-search-spinner" />}
      {open && results.length > 0 && (
        <div className="sp-search-dropdown">
          {results.map((r) => (
            <div key={r.symbol} className="sp-search-item" onClick={() => handleSelect(r.symbol)}>
              <span className="sp-search-sym">{r.symbol}</span>
              <span className="sp-search-name">{r.description}</span>
              <span className="sp-search-sector">{r.gsector || ''}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/* ── Main Panel ─────────────────────────────────────────── */

export default function ScreenerPanel({ onSelectSymbol, onViewAnalysis, activeSymbol }) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [results, setResults] = useState(null);
  const [showFilters, setShowFilters] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [history, setHistory] = useState({ items: [], total: 0, page: 1, page_size: 10 });
  const [sector, setSector] = useState('sp500');
  const [sectorGroup, setSectorGroup] = useState('theme'); // 'theme' | 'gics'
  const [sectorsExpanded, setSectorsExpanded] = useState(false);

  // Screener params
  const [topN, setTopN] = useState(20);
  const [minCap, setMinCap] = useState(10);
  const [maxPe, setMaxPe] = useState(50);
  const [minVol, setMinVol] = useState(1000000);

  // Batch analysis state
  const [batchJobId, setBatchJobId] = useState(null);
  const [batchStatus, setBatchStatus] = useState(null);
  const pollRef = useRef(null);

  // Picker state
  const [mode, setMode] = useState('screener');
  const [pickerLoading, setPickerLoading] = useState(false);
  const [pickerResult, setPickerResult] = useState(null);

  const handleRun = async () => {
    setLoading(true);
    setError(null);
    setShowHistory(false);
    setBatchJobId(null);
    setBatchStatus(null);
    setMode('screener');
    setPickerResult(null);
    try {
      const data = await runScreener({
        top_n: topN,
        min_market_cap: minCap * 1e9,
        max_pe: maxPe,
        min_volume: minVol,
        sector,
      });
      setResults(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handlePicker = async () => {
    setPickerLoading(true);
    setError(null);
    setShowHistory(false);
    setBatchJobId(null);
    setBatchStatus(null);
    setResults(null);
    setMode('picker');
    try {
      const data = await runPicker(sector !== 'sp500' ? sector : null, 10);
      setPickerResult(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setPickerLoading(false);
    }
  };

  // Poll batch progress
  useEffect(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
    if (!batchJobId) return;

    const poll = async () => {
      try {
        const status = await pollBatchStatus(batchJobId);
        setBatchStatus(status);
        if (status.status !== 'running') {
          clearInterval(pollRef.current);
          pollRef.current = null;
        }
      } catch (e) {
        console.error('Poll failed:', e);
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };

    poll();
    pollRef.current = setInterval(poll, 5000);

    return () => {
      if (pollRef.current) {
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };
  }, [batchJobId]);

  const loadHistory = useCallback(async () => {
    try {
      const data = await fetchScreenerHistory(1, 10);
      setHistory(data);
      setShowHistory(true);
    } catch (_) {}
  }, []);

  const loadHistoryDetail = async (runId) => {
    try {
      const data = await fetchScreenerDetail(runId);
      setResults(data);
      setShowHistory(false);
    } catch (_) {}
  };

  const handleRowClick = (r) => {
    onSelectSymbol(r.symbol);
  };

  const handleSearchSelect = (sym) => {
    onSelectSymbol(sym);
  };

  const handleSectorGroupSwitch = (group) => {
    setSectorGroup(group);
    // Auto-select first sector in the new group
    if (group === 'gics') setSector('tech');
    else setSector('sp500');
  };

  const pickerPicks = pickerResult?.picks || [];
  const displayResults = results?.results || [];
  const maxScore = Math.max(...displayResults.map(r => r.score || 0), 1);
  const isLoading = loading || pickerLoading;

  const batchSummary = batchStatus
    ? `${batchStatus.completed + batchStatus.failed}/${batchStatus.total}`
    : null;

  const activeSectors = sectorGroup === 'gics' ? GICS_SECTORS : THEME_SECTORS;

  return (
    <div className="sp">
      {/* Header + Search */}
      <div className="sp-header">
        <h3 className="sp-title">Screener</h3>
        <button className="sp-filter-toggle" onClick={() => setShowFilters(!showFilters)}>
          {showFilters ? 'Hide' : 'Filters'}
        </button>
      </div>

      <SearchBox onSelect={handleSearchSelect} />

      {/* Sector group toggle */}
      <div className="sp-sector-tabs">
        <button
          className={`sp-sector-tab ${sectorGroup === 'theme' ? 'active' : ''}`}
          onClick={() => handleSectorGroupSwitch('theme')}
        >
          Themes
        </button>
        <button
          className={`sp-sector-tab ${sectorGroup === 'gics' ? 'active' : ''}`}
          onClick={() => handleSectorGroupSwitch('gics')}
        >
          GICS Sectors
        </button>
      </div>

      {/* Sector buttons */}
      <div className={`sp-sectors ${!sectorsExpanded ? 'sp-sectors-collapsed' : ''}`}>
        {activeSectors.map((s) => (
          <div key={s.key} className="sp-sector-btn-wrap">
            <button
              className={`sp-sector-btn ${sector === s.key ? 'active' : ''}`}
              onClick={() => setSector(s.key)}
            >
              {s.label}
            </button>
            {s.desc && <span className="sp-sector-tooltip">{s.desc}</span>}
          </div>
        ))}
      </div>
      {activeSectors.length > 8 && (
        <button className="sp-sectors-toggle" onClick={() => setSectorsExpanded(!sectorsExpanded)}>
          {sectorsExpanded ? '收起 ▲' : `展开全部 (${activeSectors.length}) ▼`}
        </button>
      )}

      {/* Filters */}
      {showFilters && (
        <div className="sp-filters">
          <div className="sp-filter-row">
            <label>Top N</label>
            <input type="number" value={topN} onChange={(e) => setTopN(Number(e.target.value))} min={1} max={50} />
          </div>
          <div className="sp-filter-row">
            <label>Min Cap ($B)</label>
            <input type="number" value={minCap} onChange={(e) => setMinCap(Number(e.target.value))} min={0} />
          </div>
          <div className="sp-filter-row">
            <label>Max PE</label>
            <input type="number" value={maxPe} onChange={(e) => setMaxPe(Number(e.target.value))} min={0} />
          </div>
          <div className="sp-filter-row">
            <label>Min Volume</label>
            <input type="number" value={minVol} onChange={(e) => setMinVol(Number(e.target.value))} min={0} step={100000} />
          </div>
        </div>
      )}

      {/* Action buttons */}
      <div className="sp-actions">
        <button className="sp-run-btn" onClick={handleRun} disabled={isLoading}>
          {loading ? 'Screening...' : 'Screen'}
        </button>
        <button className="sp-picker-btn" onClick={handlePicker} disabled={isLoading}>
          {pickerLoading ? 'Picking...' : 'AI Pick'}
        </button>
        <button className="sp-history-btn" onClick={loadHistory}>History</button>
      </div>

      {error && <p className="error-msg" style={{ padding: '0 12px', fontSize: 11 }}>{error}</p>}

      {/* Batch progress */}
      {batchSummary && batchStatus?.status === 'running' && (
        <div className="sp-batch-progress">
          <span className="sp-batch-text">Analyzing {batchSummary}</span>
          {batchStatus.current_symbol && (
            <span className="sp-batch-current">{batchStatus.current_symbol}</span>
          )}
        </div>
      )}

      {/* Picker macro summary */}
      {mode === 'picker' && pickerResult?.macro_summary && (
        <div className="sp-macro-summary">
          <div className="sp-macro-label">Macro</div>
          <div className="sp-macro-text">{pickerResult.macro_summary}</div>
          {pickerResult.sector_rationale && (
            <div className="sp-macro-text" style={{ marginTop: 4 }}>{pickerResult.sector_rationale}</div>
          )}
        </div>
      )}

      {/* Results area */}
      {showHistory ? (
        <div className="sp-history">
          <div className="sp-section-title">Screener History</div>
          {history.items.map((r) => (
            <div key={r.id} className="sp-history-item" onClick={() => loadHistoryDetail(r.id)}>
              <span className="sp-history-time">
                {new Date(r.created_at).toLocaleString('en-US', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })}
              </span>
              <span className="sp-history-stat">{r.total_passed}/{r.total_screened}</span>
              <span className="sp-history-picks">{(r.top_picks || []).slice(0, 3).join(', ')}</span>
            </div>
          ))}
          {history.items.length === 0 && <p className="sp-empty">No history</p>}
        </div>
      ) : mode === 'picker' && pickerPicks.length > 0 ? (
        <div className="sp-results">
          <div className="sp-section-title">
            AI Picks: {pickerPicks.length} stocks
            {pickerResult?.total_candidates > 0 && ` (from ${pickerResult.total_candidates})`}
          </div>
          <div className="sp-list">
            {pickerPicks.map((p, i) => {
              const batchInfo = batchStatus?.stocks?.[p.symbol];
              return (
                <div
                  key={p.symbol}
                  className={`sp-stock-row ${activeSymbol === p.symbol ? 'active' : ''}`}
                  onClick={() => handleRowClick(p)}
                >
                  <span className="sp-rank">{i + 1}</span>
                  <div className="sp-stock-info">
                    <span className="sp-symbol">{p.symbol}</span>
                    <span className="sp-sector">{p.sector || ''}</span>
                  </div>
                  <div className="sp-stock-metrics">
                    <span className="sp-price">${fmt(p.price)}</span>
                    <span className="sp-pick-score">{p.score != null ? p.score.toFixed(1) : ''}</span>
                  </div>
                  {batchInfo ? (
                    <AnalysisBadge info={batchInfo} />
                  ) : (
                    <div className="sp-pick-reason" title={p.reason}>{p.reason}</div>
                  )}
                </div>
              );
            })}
          </div>
          {pickerResult?.risk_factors?.length > 0 && (
            <div className="sp-risk-factors">
              <div className="sp-risk-label">Risks</div>
              {pickerResult.risk_factors.map((r, i) => (
                <div key={i} className="sp-risk-item">{r}</div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="sp-results">
          {results && (
            <div className="sp-section-title">
              {results.total_passed}/{results.total_screened} passed
            </div>
          )}
          {displayResults.length > 0 ? (
            <div className="sp-list">
              {displayResults.map((r, i) => {
                const batchInfo = batchStatus?.stocks?.[r.symbol];
                return (
                  <div
                    key={r.symbol}
                    className={`sp-stock-row ${activeSymbol === r.symbol ? 'active' : ''}`}
                    onClick={() => handleRowClick(r)}
                  >
                    <span className="sp-rank">{i + 1}</span>
                    <div className="sp-stock-info">
                      <span className="sp-symbol">{r.symbol}</span>
                      <span className="sp-sector">{r.sector || ''}</span>
                    </div>
                    <div className="sp-stock-metrics">
                      <span className="sp-price">${fmt(r.price)}</span>
                      <span className={`sp-change ${r.change_1m > 0 ? 'up' : r.change_1m < 0 ? 'down' : ''}`}>
                        {r.change_1m != null ? `${r.change_1m >= 0 ? '+' : ''}${r.change_1m}%` : '-'}
                      </span>
                    </div>
                    {batchInfo ? (
                      <AnalysisBadge info={batchInfo} />
                    ) : (
                      <div className="sp-score-wrap">
                        <div className="sp-score-bar" style={{ width: `${(r.score / maxScore) * 100}%` }} />
                        <span className="sp-score-val">{r.score?.toFixed(1)}</span>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            !isLoading && <p className="sp-empty">Select a sector and run screener</p>
          )}
        </div>
      )}
    </div>
  );
}
