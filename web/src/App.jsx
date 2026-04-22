import React, { useState, useCallback, useEffect, useRef } from 'react';
import ScreenerPanel from './components/ScreenerPanel';
import AnalysisPanel from './components/AnalysisPanel';
import HistoryTable from './components/HistoryTable';
import AnalysisDetailPage from './components/AnalysisDetailPage';
import SectorOverview from './components/SectorOverview';
import GlobalHunterDashboard from './components/GlobalHunterDashboard';
import { runAnalysisStream, fetchHistory } from './api/client';

const TIMEFRAMES = ['1d', '1wk', '1mo'];

export default function App() {
  const [symbol, setSymbol] = useState('');
  const [timeframe, setTimeframe] = useState('1d');
  const [detailId, setDetailId] = useState(null);
  const [analysisData, setAnalysisData] = useState(null);
  const [history, setHistory] = useState({ items: [], total: 0, page: 1, page_size: 20 });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [view, setView] = useState('global'); // 'analysis' | 'sectors' | 'history' | 'global'
  const [steps, setSteps] = useState([]);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const cancelRef = useRef(null);

  const loadHistory = useCallback(async (page = 1) => {
    try {
      const data = await fetchHistory(null, page, 20);
      setHistory(data);
    } catch (_) {}
  }, []);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const handleAnalysis = useCallback((sym, tf) => {
    const s = (sym || symbol).toUpperCase().trim();
    const t = tf || timeframe;
    if (!s) return;

    // 取消上一次 SSE
    if (cancelRef.current) cancelRef.current();

    setSymbol(s);
    setDetailId(null);
    setView('analysis');
    setLoading(true);
    setError(null);
    setSteps([]);
    setAnalysisData(null);

    const startTime = Date.now();

    const cancel = runAnalysisStream(
      s, t,
      (progress) => {
        const now = Date.now();
        setSteps((prev) => {
          const idx = prev.findIndex((x) => x.step === progress.step);
          if (idx >= 0) {
            const next = [...prev];
            const old = next[idx];
            next[idx] = {
              ...old,
              ...progress,
              // 当从 running → done 时记录完成时间
              doneAt: progress.status === 'done' ? now : old.doneAt,
              elapsed: progress.status === 'done' && old.startAt
                ? ((now - old.startAt) / 1000).toFixed(1)
                : old.elapsed,
            };
            return next;
          }
          return [...prev, {
            ...progress,
            startAt: now,
            doneAt: progress.status === 'done' ? now : undefined,
            elapsed: progress.status === 'done' ? '0.0' : undefined,
          }];
        });
      },
      (result) => {
        setAnalysisData(result);
        setLoading(false);
        loadHistory();
      },
      (errMsg) => {
        setError(errMsg);
        setLoading(false);
      },
    );
    cancelRef.current = cancel;
  }, [symbol, timeframe, loadHistory]);

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !loading) handleAnalysis();
  };

  const handleScreenerSelect = (sym) => {
    setSidebarOpen(false);
    handleAnalysis(sym, timeframe);
  };

  const handleSectorSelect = (sym) => {
    setSymbol(sym);
    setView('analysis');
    handleAnalysis(sym, timeframe);
  };

  return (
    <div className="app-layout">
      {/* Mobile sidebar overlay */}
      {sidebarOpen && <div className="sidebar-overlay" onClick={() => setSidebarOpen(false)} />}

      {/* Left: Screener Panel - 只在非 global 视图显示 */}
      {view !== 'global' && (
        <aside className={`left-panel ${sidebarOpen ? 'open' : ''}`}>
          <ScreenerPanel
            onSelectSymbol={handleScreenerSelect}
            onViewAnalysis={(id) => { setDetailId(id); setView('analysis'); setSidebarOpen(false); }}
            activeSymbol={symbol}
          />
        </aside>
      )}

      {/* Right: Main Area */}
      <main className={`right-panel ${view === 'global' ? 'full-width' : ''}`}>
        {detailId ? (
          <AnalysisDetailPage
            recordId={detailId}
            onBack={() => setDetailId(null)}
            onLabelSaved={() => loadHistory(history.page)}
          />
        ) : view === 'global' ? (
          <GlobalHunterDashboard onNavigate={(v) => setView(v)} />
        ) : (
          <>
            <header className="toolbar">
              <button className="sidebar-toggle" onClick={() => setSidebarOpen(!sidebarOpen)}>☰</button>
              <div className="view-tabs">
                <button
                  className={`view-tab ${view === 'global' ? 'active' : ''}`}
                  onClick={() => setView('global')}
                >
                  Global Hunter
                </button>
                <button
                  className={`view-tab ${view === 'analysis' ? 'active' : ''}`}
                  onClick={() => setView('analysis')}
                >
                  Analysis
                </button>
                <button
                  className={`view-tab ${view === 'sectors' ? 'active' : ''}`}
                  onClick={() => setView('sectors')}
                >
                  Sectors
                </button>
                <button
                  className={`view-tab ${view === 'history' ? 'active' : ''}`}
                  onClick={() => { setView('history'); loadHistory(); }}
                >
                  History
                </button>
              </div>
              {view === 'analysis' && (
                <>
                  <input
                    className="symbol-input"
                    value={symbol}
                    onChange={(e) => setSymbol(e.target.value)}
                    onKeyDown={handleKeyDown}
                    placeholder="AAPL"
                  />
                  <div className="timeframe-group">
                    {TIMEFRAMES.map((tf) => (
                      <button
                        key={tf}
                        className={`tf-btn ${timeframe === tf ? 'active' : ''}`}
                        onClick={() => setTimeframe(tf)}
                      >
                        {tf}
                      </button>
                    ))}
                  </div>
                  <button className="run-btn" onClick={() => handleAnalysis()} disabled={loading}>
                    {loading ? 'Analyzing...' : 'Analyze'}
                  </button>
                  {error && <span className="error-msg">{error}</span>}
                </>
              )}
            </header>

            {view === 'sectors' ? (
              <SectorOverview onSelectSymbol={handleSectorSelect} />
            ) : view === 'history' ? (
              <HistoryTable
                records={history.items}
                total={history.total}
                page={history.page}
                pageSize={history.page_size}
                onPageChange={(p) => loadHistory(p)}
                onViewDetail={(id) => { setDetailId(id); setView('analysis'); }}
                onLabelSaved={() => loadHistory(history.page)}
              />
            ) : (
              <AnalysisPanel data={analysisData} loading={loading} steps={steps} error={error} symbol={symbol} />
            )}
          </>
        )}
      </main>
    </div>
  );
}
