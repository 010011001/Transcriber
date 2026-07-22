import React, { useState, useEffect, useCallback } from 'react';
import { adminApi } from '../../lib/adminApi';
import { Dispute, DisputesSummary } from '../../types';
import DisputeDetailPanel from './DisputeDetailPanel';

const TERMINAL = ['won', 'lost', 'accepted', 'cancelled', 'expired'];
const FILTERS = [
  { key: 'open', label: 'Open' },
  { key: '', label: 'All' },
  { key: 'won', label: 'Won' },
  { key: 'lost', label: 'Lost' },
] as const;

const statusChip = (status: string) => {
  const s = status.toLowerCase();
  if (['opened', 'challenged'].includes(s)) return 'bg-amber-500/15 text-amber-600';
  if (s === 'won') return 'bg-green-500/15 text-green-600';
  if (['lost', 'accepted'].includes(s)) return 'bg-red-500/15 text-red-600';
  return 'bg-gray-500/15 text-gray-500';
};

const ageDays = (iso: string) =>
  Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 86400000));

const Disputes: React.FC = () => {
  const [rows, setRows] = useState<Dispute[]>([]);
  const [summary, setSummary] = useState<DisputesSummary | null>(null);
  const [filter, setFilter] = useState<string>('open');
  const [selected, setSelected] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [d, s] = await Promise.all([
        adminApi.getDisputes(filter || undefined),
        adminApi.getDisputesSummary(),
      ]);
      setRows(d);
      setSummary(s);
    } catch {
      setRows([]);
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => { load(); }, [load]);

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Disputes</h1>

      {/* Headline numbers */}
      {summary && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
          <div className={`rounded-lg shadow p-4 ${summary.disputes.open > 0 ? 'bg-amber-500/10 border border-amber-500/30' : 'bg-surface'}`}>
            <div className="text-sm text-on-surface-variant">Open</div>
            <div className="text-2xl font-bold">{summary.disputes.open}</div>
          </div>
          <div className={`rounded-lg shadow p-4 ${summary.disputes.amount_at_risk > 0 ? 'bg-red-500/10 border border-red-500/30' : 'bg-surface'}`}>
            <div className="text-sm text-on-surface-variant">$ at risk</div>
            <div className="text-2xl font-bold">${summary.disputes.amount_at_risk.toFixed(2)}</div>
          </div>
          <div className="bg-surface rounded-lg shadow p-4">
            <div className="text-sm text-on-surface-variant">Won / Lost</div>
            <div className="text-2xl font-bold">{summary.disputes.won} / {summary.disputes.lost}</div>
          </div>
          <div className="bg-surface rounded-lg shadow p-4">
            <div className="text-sm text-on-surface-variant">Refunds</div>
            <div className="text-2xl font-bold">{summary.refunds.count} · ${summary.refunds.amount.toFixed(2)}</div>
          </div>
        </div>
      )}

      {/* Filter tabs */}
      <div className="flex gap-2 mb-4">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            onClick={() => setFilter(f.key)}
            className={`px-3 py-1.5 rounded-md text-sm font-medium ${
              filter === f.key ? 'bg-primary text-on-primary' : 'bg-surface hover:bg-surface-variant'
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      <div className="bg-surface rounded-lg shadow overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-on-surface-variant border-b border-outline">
              <th className="p-3">Opened</th>
              <th className="p-3">Account</th>
              <th className="p-3">Amount</th>
              <th className="p-3">Reason</th>
              <th className="p-3">Stage</th>
              <th className="p-3">Status</th>
              <th className="p-3">Age</th>
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr><td colSpan={7} className="p-6 text-center text-on-surface-variant">Loading…</td></tr>
            )}
            {!loading && rows.length === 0 && (
              <tr><td colSpan={7} className="p-6 text-center text-on-surface-variant">
                No disputes{filter === 'open' ? ' open' : ''}. 🎉
              </td></tr>
            )}
            {!loading && rows.map((r) => {
              const open = !TERMINAL.includes(r.status);
              return (
                <tr
                  key={r.dispute_id}
                  onClick={() => setSelected(r.dispute_id)}
                  className="border-b border-outline/40 hover:bg-surface-variant cursor-pointer"
                >
                  <td className="p-3 whitespace-nowrap">{r.opened_at?.slice(0, 10) || r.created_at.slice(0, 10)}</td>
                  <td className="p-3">{r.user_email || <span className="text-on-surface-variant">unlinked</span>}</td>
                  <td className="p-3 font-medium">{r.amount == null ? '—' : `${r.currency || '$'} ${Number(r.amount).toFixed(2)}`}</td>
                  <td className="p-3 max-w-[220px] truncate">{r.reason || '—'}</td>
                  <td className="p-3">{r.stage || '—'}</td>
                  <td className="p-3"><span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${statusChip(r.status)}`}>{r.status}</span></td>
                  <td className={`p-3 ${open && ageDays(r.created_at) >= 3 ? 'text-red-600 font-semibold' : ''}`}>
                    {ageDays(r.created_at)}d
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {selected && (
        <DisputeDetailPanel disputeId={selected} onClose={() => { setSelected(null); load(); }} />
      )}
    </div>
  );
};

export default Disputes;
