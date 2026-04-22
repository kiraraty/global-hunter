const BASE = '';

export async function runAnalysis(symbol, timeframe) {
  const res = await fetch(`${BASE}/api/analysis`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ symbol, timeframe }),
  });
  if (!res.ok) throw new Error(`Analysis failed: ${res.status}`);
  return res.json();
}

export function runAnalysisStream(symbol, timeframe, onProgress, onComplete, onError) {
  const params = new URLSearchParams({ symbol, timeframe });
  const es = new EventSource(`${BASE}/api/analysis/stream?${params}`);

  es.onmessage = (e) => {
    try {
      const data = JSON.parse(e.data);
      if (data.step === 'complete') {
        onComplete(data.result);
        es.close();
      } else if (data.step === 'error') {
        onError(data.msg || 'Analysis failed');
        es.close();
      } else {
        onProgress(data);
      }
    } catch (err) {
      // ignore parse errors for heartbeats
    }
  };

  es.onerror = () => {
    onError('Connection lost');
    es.close();
  };

  return () => es.close();
}

export async function fetchHistory(symbol, page = 1, pageSize = 20) {
  const params = new URLSearchParams({ page, page_size: pageSize });
  if (symbol) params.set('symbol', symbol);
  const res = await fetch(`${BASE}/api/analysis/history?${params}`);
  if (!res.ok) throw new Error(`History fetch failed: ${res.status}`);
  return res.json();
}

export async function fetchAnalysisDetail(recordId) {
  const res = await fetch(`${BASE}/api/analysis/${recordId}`);
  if (!res.ok) throw new Error(`Detail fetch failed: ${res.status}`);
  return res.json();
}

export async function saveHumanLabel(recordId, label, note) {
  const res = await fetch(`${BASE}/api/analysis/${recordId}/label`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ label, note }),
  });
  if (!res.ok) throw new Error(`Label save failed: ${res.status}`);
  return res.json();
}

export async function runScreener({ top_n, min_market_cap, max_pe, min_volume, sector } = {}) {
  const params = new URLSearchParams();
  if (top_n) params.set('top_n', top_n);
  if (min_market_cap) params.set('min_market_cap', min_market_cap);
  if (max_pe) params.set('max_pe', max_pe);
  if (min_volume) params.set('min_volume', min_volume);
  if (sector) params.set('sector', sector);
  const res = await fetch(`${BASE}/api/screener?${params}`, { method: 'POST' });
  if (!res.ok) throw new Error(`Screener failed: ${res.status}`);
  return res.json();
}

export async function fetchScreenerHistory(page = 1, pageSize = 10) {
  const params = new URLSearchParams({ page, page_size: pageSize });
  const res = await fetch(`${BASE}/api/screener/history?${params}`);
  if (!res.ok) throw new Error(`Screener history failed: ${res.status}`);
  return res.json();
}

export async function fetchScreenerDetail(runId) {
  const res = await fetch(`${BASE}/api/screener/${runId}`);
  if (!res.ok) throw new Error(`Screener detail failed: ${res.status}`);
  return res.json();
}

export async function triggerBatchAnalysis(screenerRunId, symbols, timeframe = '1d') {
  const params = new URLSearchParams({
    screener_run_id: screenerRunId,
    symbols: symbols.join(','),
    timeframe,
  });
  const res = await fetch(`${BASE}/api/batch-analysis?${params}`, { method: 'POST' });
  if (!res.ok) throw new Error(`Batch trigger failed: ${res.status}`);
  return res.json();
}

export async function pollBatchStatus(jobId) {
  const res = await fetch(`${BASE}/api/batch-analysis/${jobId}`);
  if (!res.ok) throw new Error(`Batch poll failed: ${res.status}`);
  return res.json();
}

export async function runPicker(sectors, topN = 10) {
  const params = new URLSearchParams({ top_n: topN });
  if (sectors) params.set('sectors', sectors);
  const res = await fetch(`${BASE}/api/picker?${params}`, { method: 'POST' });
  if (!res.ok) throw new Error(`Picker failed: ${res.status}`);
  return res.json();
}

export async function fetchPickerHistory(page = 1, pageSize = 10) {
  const params = new URLSearchParams({ page, page_size: pageSize });
  const res = await fetch(`${BASE}/api/picker/history?${params}`);
  if (!res.ok) throw new Error(`Picker history failed: ${res.status}`);
  return res.json();
}

export async function fetchPickerDetail(runId) {
  const res = await fetch(`${BASE}/api/picker/${runId}`);
  if (!res.ok) throw new Error(`Picker detail failed: ${res.status}`);
  return res.json();
}

export async function linkPickerBatch(runId, batchJobId) {
  const params = new URLSearchParams({ batch_job_id: batchJobId });
  const res = await fetch(`${BASE}/api/picker/${runId}/batch?${params}`, { method: 'PUT' });
  if (!res.ok) throw new Error(`Link batch failed: ${res.status}`);
  return res.json();
}

export async function searchStocks(query, limit = 20) {
  const params = new URLSearchParams({ q: query, limit });
  const res = await fetch(`${BASE}/api/universe/search?${params}`);
  if (!res.ok) throw new Error(`Search failed: ${res.status}`);
  return res.json();
}

export async function fetchSectors() {
  const res = await fetch(`${BASE}/api/sectors`);
  if (!res.ok) throw new Error(`Sectors fetch failed: ${res.status}`);
  return res.json();
}

export async function fetchSectorDetail(sectorName, page = 1, pageSize = 50) {
  const params = new URLSearchParams({ page, page_size: pageSize });
  const res = await fetch(`${BASE}/api/sectors/${encodeURIComponent(sectorName)}?${params}`);
  if (!res.ok) throw new Error(`Sector detail failed: ${res.status}`);
  return res.json();
}

export async function runGlobalHunter(objective) {
  const params = new URLSearchParams();
  if (objective) params.set('objective', objective);
  const suffix = params.toString() ? `?${params}` : '';
  const res = await fetch(`${BASE}/api/global-hunter/run${suffix}`, { method: 'POST' });
  if (!res.ok) throw new Error(`Global Hunter failed: ${res.status}`);
  return res.json();
}

export function runGlobalHunterStream(objective, onProgress, onComplete, onError) {
  const params = new URLSearchParams();
  if (objective) params.set('objective', objective);
  const es = new EventSource(`${BASE}/api/global-hunter/stream?${params}`);

  es.onmessage = (e) => {
    try {
      const data = JSON.parse(e.data);
      if (data.step === 'complete') {
        onComplete(data.result);
        es.close();
      } else if (data.step === 'error') {
        onError(data.msg || 'Global Hunter failed');
        es.close();
      } else {
        onProgress(data);
      }
    } catch (_) {
      // ignore
    }
  };

  es.onerror = () => {
    onError('Connection lost');
    es.close();
  };

  return () => es.close();
}

export async function fetchGlobalHunterHistory() {
  const res = await fetch(`${BASE}/api/global-hunter/history`, { cache: 'no-store' });
  if (!res.ok) throw new Error(`Global Hunter history failed: ${res.status}`);
  return res.json();
}

export async function fetchGlobalHunterDetail(id) {
  const res = await fetch(`${BASE}/api/global-hunter/history/${id}`, { cache: 'no-store' });
  if (!res.ok) throw new Error(`Global Hunter detail failed: ${res.status}`);
  return res.json();
}

export async function evaluateGlobalHunterRun(id, horizonDays = 7, force = false) {
  const params = new URLSearchParams();
  if (horizonDays) params.set('horizon_days', String(horizonDays));
  if (force) params.set('force', 'true');
  const suffix = params.toString() ? `?${params}` : '';
  const res = await fetch(`${BASE}/api/global-hunter/history/${id}/evaluate${suffix}`, {
    method: 'POST',
  });
  if (!res.ok) throw new Error(`Global Hunter evaluation failed: ${res.status}`);
  return res.json();
}

export async function fetchGlobalHunterRunDiff(runA, runB) {
  const params = new URLSearchParams({ run_a: String(runA), run_b: String(runB) });
  const res = await fetch(`${BASE}/api/global-hunter/runs/diff?${params}`);
  if (!res.ok) throw new Error(`Run diff failed: ${res.status}`);
  return res.json();
}

export async function fetchGlobalHunterTimeline(limit = 30, horizonDays = 0) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (horizonDays > 0) params.set('horizon_days', String(horizonDays));
  const res = await fetch(`${BASE}/api/global-hunter/evaluations/timeline?${params}`);
  if (!res.ok) throw new Error(`Timeline failed: ${res.status}`);
  return res.json();
}

export async function triggerMacroBriefing() {
  const res = await fetch(`${BASE}/api/global-hunter/briefing`, { method: 'POST' });
  if (!res.ok) throw new Error(`Briefing trigger failed: ${res.status}`);
  return res.json();
}

export async function fetchMacroBriefing() {
  const res = await fetch(`${BASE}/api/global-hunter/briefing/latest`, { cache: 'no-store' });
  if (!res.ok) throw new Error(`Briefing fetch failed: ${res.status}`);
  return res.json();
}
