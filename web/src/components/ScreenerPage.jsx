import React, { useState, useCallback } from 'react';
import Pagination from './Pagination';
import { runScreener, fetchScreenerHistory, fetchScreenerDetail } from '../api/client';

const fmt = (v) => v != null ? Number(v).toLocaleString() : '-';

export default function ScreenerPage() {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [results, setResults] = useState(null);
  const [history, setHistory] = useState({ items: [], total: 0, page: 1, page_size: 10 });
  const [viewMode, setViewMode] = useState('run'); // 'run' | 'history' | 'detail'
  const [detailData, setDetailData] = useState(null);

  // Screener params
  const [topN, setTopN] = useState(20);
  const [minCap, setMinCap] = useState(10);
  const [maxPe, setMaxPe] = useState(50);
  const [minVol, setMinVol] = useState(1000000);

  const handleRun = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await runScreener({
        top_n: topN,
        min_market_cap: minCap * 1e9,
        max_pe: maxPe,
        min_volume: minVol,
      });
      setResults(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const loadHistory = useCallback(async (page = 1) => {
    try {
      const data = await fetchScreenerHistory(page, 10);
      setHistory(data);
    } catch (_) {}
  }, []);

  const handleViewHistory = () => {
    setViewMode('history');
    loadHistory();
  };

  const handleViewDetail = async (runId) => {
    try {
      const data = await fetchScreenerDetail(runId);
      setDetailData(data);
      setViewMode('detail');
    } catch (_) {}
  };

  if (viewMode === 'detail' && detailData) {
    return (
      <div className="screener-section">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16 }}>
          <button className="dp-back" onClick={() => setViewMode('history')}>Back</button>
          <h3 style={{ fontSize: 15, color: '#d1d4dc', margin: 0 }}>
            Screener #{detailData.id} — {new Date(detailData.created_at).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' })}
          </h3>
          <span style={{ color: '#888', fontSize: 12 }}>
            {detailData.total_passed}/{detailData.total_screened} passed
          </span>
        </div>
        <ResultsTable results={detailData.results} />
      </div>
    );
  }

  if (viewMode === 'history') {
    return (
      <div className="screener-section">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16 }}>
          <button className="dp-back" onClick={() => setViewMode('run')}>Back</button>
          <h3 style={{ fontSize: 15, color: '#d1d4dc', margin: 0 }}>Screener History</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>Time</th>
                <th>Screened</th>
                <th>Passed</th>
                <th>Top Picks</th>
              </tr>
            </thead>
            <tbody>
              {history.items.map((r) => (
                <tr key={r.id} className="clickable-row" onClick={() => handleViewDetail(r.id)}>
                  <td>#{r.id}</td>
                  <td>{new Date(r.created_at).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })}</td>
                  <td>{r.total_screened}</td>
                  <td>{r.total_passed}</td>
                  <td style={{ color: '#4a90d9' }}>{(r.top_picks || []).slice(0, 5).join(', ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pagination page={history.page} pageSize={history.page_size} total={history.total} onPageChange={(p) => loadHistory(p)} />
      </div>
    );
  }

  return (
    <div className="screener-section">
      <div className="screener-toolbar">
        <label>Top N</label>
        <input type="number" value={topN} onChange={(e) => setTopN(Number(e.target.value))} min={1} max={50} />
        <label>Min Cap ($B)</label>
        <input type="number" value={minCap} onChange={(e) => setMinCap(Number(e.target.value))} min={0} />
        <label>Max PE</label>
        <input type="number" value={maxPe} onChange={(e) => setMaxPe(Number(e.target.value))} min={0} />
        <label>Min Volume</label>
        <input type="number" value={minVol} onChange={(e) => setMinVol(Number(e.target.value))} min={0} />
        <button className="screener-run-btn" onClick={handleRun} disabled={loading}>
          {loading ? 'Screening...' : 'Run Screener'}
        </button>
        <button className="dp-back" onClick={handleViewHistory} style={{ marginLeft: 'auto' }}>History</button>
      </div>
      {error && <p className="error-msg" style={{ marginBottom: 12 }}>{error}</p>}
      {results && (
        <>
          <p style={{ fontSize: 12, color: '#888', marginBottom: 10 }}>
            {results.total_passed}/{results.total_screened} passed filters
          </p>
          <ResultsTable results={results.results} />
        </>
      )}
      {!results && !loading && (
        <p className="panel-hint">Configure filters and run the screener to find top stocks</p>
      )}
    </div>
  );
}

function ResultsTable({ results }) {
  if (!results || results.length === 0) return <p className="panel-hint">No results</p>;

  const maxScore = Math.max(...results.map(r => r.score || 0), 1);

  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>Symbol</th>
            <th>Score</th>
            <th>Price</th>
            <th>PE</th>
            <th>PEG</th>
            <th>RSI</th>
            <th>Trend</th>
            <th>1M%</th>
            <th>Sector</th>
            <th>Analyst</th>
          </tr>
        </thead>
        <tbody>
          {results.map((r, i) => (
            <tr key={r.symbol}>
              <td>{i + 1}</td>
              <td style={{ fontWeight: 600, color: '#4a90d9' }}>{r.symbol}</td>
              <td>
                <span className="score-bar" style={{ width: `${(r.score / maxScore) * 40}px` }} />
                {r.score?.toFixed(1)}
              </td>
              <td>${fmt(r.price)}</td>
              <td>{r.pe_ratio != null ? r.pe_ratio.toFixed(1) : '-'}</td>
              <td>{r.peg_ratio != null ? r.peg_ratio.toFixed(2) : '-'}</td>
              <td style={{ color: r.rsi < 30 ? '#26a69a' : r.rsi > 70 ? '#ef5350' : '#d1d4dc' }}>
                {r.rsi?.toFixed(1)}
              </td>
              <td style={{ color: r.trend === 'up' ? '#26a69a' : r.trend === 'down' ? '#ef5350' : '#999' }}>
                {r.trend}
              </td>
              <td style={{ color: r.change_1m > 0 ? '#26a69a' : r.change_1m < 0 ? '#ef5350' : '#999' }}>
                {r.change_1m != null ? `${r.change_1m >= 0 ? '+' : ''}${r.change_1m}%` : '-'}
              </td>
              <td style={{ fontSize: 11, color: '#aaa' }}>{r.sector || '-'}</td>
              <td style={{ color: r.analyst_consensus === 'buy' ? '#26a69a' : r.analyst_consensus === 'sell' ? '#ef5350' : '#999' }}>
                {r.analyst_consensus || '-'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
