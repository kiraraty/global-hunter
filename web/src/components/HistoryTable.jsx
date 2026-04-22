import React from 'react';
import Pagination from './Pagination';

const sigColor = (v) =>
  v === 'buy' || v === 'bullish' ? '#26a69a' :
  v === 'sell' || v === 'bearish' ? '#ef5350' : '#999';

export default function HistoryTable({ records, total, page, pageSize, onPageChange, onViewDetail, onLabelSaved }) {
  return (
    <div className="history-section">
      <h3>Analysis History</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Time</th>
              <th>Symbol</th>
              <th>TF</th>
              <th>Signal</th>
              <th>LLM</th>
              <th>Confidence</th>
              <th>Price</th>
              <th>1D%</th>
              <th>RSI</th>
              <th>Trade</th>
              <th>Label</th>
              <th>Narrative</th>
            </tr>
          </thead>
          <tbody>
            {records.map((r) => (
              <tr
                key={r.id}
                className="clickable-row"
                onClick={() => onViewDetail(r.id)}
              >
                <td>{new Date(r.created_at).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })}</td>
                <td style={{ fontWeight: 600 }}>{r.symbol}</td>
                <td>{r.timeframe}</td>
                <td><span style={{ color: sigColor(r.signal), fontWeight: 600 }}>{(r.signal || '-').toUpperCase()}</span></td>
                <td><span style={{ color: sigColor(r.llm_action), fontWeight: 600 }}>{(r.llm_action || '-').toUpperCase()}</span></td>
                <td>{r.llm_confidence != null ? r.llm_confidence.toFixed(2) : '-'}</td>
                <td>${Number(r.price).toLocaleString()}</td>
                <td style={{ color: r.change_1d > 0 ? '#26a69a' : r.change_1d < 0 ? '#ef5350' : '#999' }}>
                  {r.change_1d != null ? `${r.change_1d >= 0 ? '+' : ''}${r.change_1d.toFixed(2)}%` : '-'}
                </td>
                <td>{r.rsi?.toFixed(1)}</td>
                <td>{r.allow_trade != null ? (r.allow_trade ? 'Y' : 'N') : '-'}</td>
                <td>
                  {r.human_label ? (
                    <span style={{
                      color: r.human_label === 'correct' ? '#26a69a' : r.human_label === 'wrong' ? '#ef5350' : '#ff9800',
                      fontWeight: 600,
                    }}>
                      {r.human_label}
                    </span>
                  ) : '-'}
                </td>
                <td className="narrative-cell">{r.llm_narrative || '-'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pagination page={page} pageSize={pageSize} total={total} onPageChange={onPageChange} />
    </div>
  );
}
