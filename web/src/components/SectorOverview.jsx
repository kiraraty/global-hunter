import React, { useState, useEffect, useCallback } from 'react';
import { fetchSectors, fetchSectorDetail } from '../api/client';

const fmt = (v, d = 2) => v != null ? Number(v).toFixed(d) : '-';
const chgClass = (v) => v > 0 ? 'up' : v < 0 ? 'down' : '';

export default function SectorOverview({ onSelectSymbol }) {
  const [sectors, setSectors] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  // Detail view
  const [detail, setDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailPage, setDetailPage] = useState(1);

  const loadSectors = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchSectors();
      setSectors(data.sectors || []);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadSectors();
  }, [loadSectors]);

  const openDetail = async (sectorName, page = 1) => {
    setDetailLoading(true);
    try {
      const data = await fetchSectorDetail(sectorName, page, 50);
      setDetail(data);
      setDetailPage(page);
    } catch (e) {
      setError(e.message);
    } finally {
      setDetailLoading(false);
    }
  };

  const handleBack = () => {
    setDetail(null);
    setDetailPage(1);
  };

  // Detail view
  if (detail) {
    const totalPages = Math.ceil(detail.total / detail.page_size);
    const perf = detail.etf_performance || {};
    return (
      <div className="sector-detail">
        <div className="sector-detail-header">
          <button className="dp-back" onClick={handleBack}>Back</button>
          <div className="sector-detail-info">
            <span className="sector-detail-name">{detail.sector}</span>
            {detail.etf && <span className="sector-detail-etf">{detail.etf}</span>}
            {perf.price > 0 && (
              <span className={`sector-detail-price ${chgClass(perf.change_1d)}`}>
                ${fmt(perf.price)} ({perf.change_1d >= 0 ? '+' : ''}{fmt(perf.change_1d)}%)
              </span>
            )}
          </div>
          <span className="sector-detail-count">{detail.total} stocks</span>
        </div>

        {detailLoading && <p className="panel-hint">Loading...</p>}

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>Symbol</th>
                <th>Company</th>
                <th>Industry Group</th>
                <th>Industry</th>
              </tr>
            </thead>
            <tbody>
              {(detail.stocks || []).map((s, i) => (
                <tr
                  key={s.symbol}
                  className="clickable-row"
                  onClick={() => onSelectSymbol && onSelectSymbol(s.symbol)}
                >
                  <td>{(detailPage - 1) * detail.page_size + i + 1}</td>
                  <td style={{ fontWeight: 600, color: '#4a90d9' }}>{s.symbol}</td>
                  <td className="narrative-cell" title={s.description}>{s.description}</td>
                  <td style={{ fontSize: 11, color: '#aaa' }}>{s.ggroup || '-'}</td>
                  <td style={{ fontSize: 11, color: '#aaa' }}>{s.gind || '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {totalPages > 1 && (
          <div className="pagination">
            <button disabled={detailPage <= 1} onClick={() => openDetail(detail.sector, detailPage - 1)}>Prev</button>
            <span className="page-info">{detailPage} / {totalPages}</span>
            <button disabled={detailPage >= totalPages} onClick={() => openDetail(detail.sector, detailPage + 1)}>Next</button>
            <span className="page-total">{detail.total} total</span>
          </div>
        )}
      </div>
    );
  }

  // Overview
  return (
    <div className="sector-overview">
      <div className="sector-overview-header">
        <h3 className="sector-overview-title">Sector Overview</h3>
        <button className="sector-refresh-btn" onClick={loadSectors} disabled={loading}>
          {loading ? 'Loading...' : 'Refresh'}
        </button>
      </div>

      {error && <p className="error-msg" style={{ padding: '0 16px', fontSize: 12 }}>{error}</p>}

      <div className="sector-grid">
        {sectors.map((s) => (
          <div key={s.sector} className="sector-card" onClick={() => openDetail(s.sector)}>
            <div className="sector-card-top">
              <span className="sector-card-name">{s.sector}</span>
              <span className="sector-card-etf">{s.etf}</span>
            </div>
            <div className="sector-card-metrics">
              <div className="sector-card-metric">
                <span className="sector-metric-label">1D</span>
                <span className={`sector-metric-value ${chgClass(s.change_1d)}`}>
                  {s.change_1d >= 0 ? '+' : ''}{fmt(s.change_1d)}%
                </span>
              </div>
              <div className="sector-card-metric">
                <span className="sector-metric-label">1W</span>
                <span className={`sector-metric-value ${chgClass(s.change_1w)}`}>
                  {s.change_1w >= 0 ? '+' : ''}{fmt(s.change_1w)}%
                </span>
              </div>
              <div className="sector-card-metric">
                <span className="sector-metric-label">1M</span>
                <span className={`sector-metric-value ${chgClass(s.change_1m)}`}>
                  {s.change_1m >= 0 ? '+' : ''}{fmt(s.change_1m)}%
                </span>
              </div>
              <div className="sector-card-metric">
                <span className="sector-metric-label">3M</span>
                <span className={`sector-metric-value ${chgClass(s.change_3m)}`}>
                  {s.change_3m >= 0 ? '+' : ''}{fmt(s.change_3m)}%
                </span>
              </div>
            </div>
            <div className="sector-card-bottom">
              <span className="sector-card-price">${fmt(s.price)}</span>
              {s.stock_count > 0 && (
                <span className="sector-card-count">{s.stock_count} stocks</span>
              )}
            </div>
          </div>
        ))}
      </div>

      {!loading && sectors.length === 0 && (
        <p className="panel-hint">No sector data available. Check Finnhub API key.</p>
      )}
    </div>
  );
}
