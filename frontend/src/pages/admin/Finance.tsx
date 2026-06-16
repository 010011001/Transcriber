import React, { useState, useEffect, useCallback } from 'react';
import { adminApi } from '../../lib/adminApi';
import { PnL, TrendPoint } from '../../types';

const WINDOWS: { key: string; label: string }[] = [
  { key: 'today', label: 'Today' },
  { key: 'month', label: 'This month' },
  { key: '30d', label: '30 days' },
];

const money = (n: number) => `$${n.toFixed(2)}`;

const TrendChart: React.FC<{ data: TrendPoint[] }> = ({ data }) => {
  if (!data.length) return <p className="text-sm text-on-surface-variant">No trend data.</p>;
  const w = 640, h = 180, pad = 24;
  const xs = data.map((_, i) => pad + (i * (w - 2 * pad)) / Math.max(1, data.length - 1));
  const all = data.flatMap((d) => [d.revenue, d.expenses, d.profit]);
  const max = Math.max(1, ...all);
  const min = Math.min(0, ...all);
  const y = (v: number) => h - pad - ((v - min) / (max - min)) * (h - 2 * pad);
  const path = (sel: (d: TrendPoint) => number) =>
    data.map((d, i) => `${i === 0 ? 'M' : 'L'} ${xs[i].toFixed(1)} ${y(sel(d)).toFixed(1)}`).join(' ');
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full">
      <line x1={pad} y1={y(0)} x2={w - pad} y2={y(0)} stroke="currentColor" strokeOpacity="0.15" />
      <path d={path((d) => d.revenue)} fill="none" stroke="#22c55e" strokeWidth="2" />
      <path d={path((d) => d.expenses)} fill="none" stroke="#ef4444" strokeWidth="2" />
      <path d={path((d) => d.profit)} fill="none" stroke="#3b82f6" strokeWidth="2" />
    </svg>
  );
};

const Finance: React.FC = () => {
  const [window, setWindow] = useState('month');
  const [pnl, setPnl] = useState<PnL | null>(null);
  const [trends, setTrends] = useState<TrendPoint[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setLoading(true);
      const [p, t] = await Promise.all([adminApi.getPnL(window), adminApi.getTrends(30)]);
      setPnl(p);
      setTrends(t);
      setError(null);
    } catch (err) {
      setError('Failed to load financial data');
      console.error(err);
    } finally {
      setLoading(false);
    }
  }, [window]);

  useEffect(() => {
    load();
  }, [load]);

  if (loading && !pnl) {
    return (
      <div className="h-64 flex items-center justify-center">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary"></div>
      </div>
    );
  }
  if (error) return <div className="bg-error-container text-on-error-container p-4 rounded-lg">{error}</div>;
  if (!pnl) return null;

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold">Finance</h1>
        <div className="flex gap-1 bg-surface-variant rounded-lg p-1">
          {WINDOWS.map((w) => (
            <button
              key={w.key}
              onClick={() => setWindow(w.key)}
              className={`px-3 py-1 rounded-md text-sm ${window === w.key ? 'bg-primary text-on-primary' : 'text-on-surface'}`}
            >
              {w.label}
            </button>
          ))}
        </div>
      </div>

      {!pnl.rates_set && (
        <div className="bg-warning-container text-on-warning-container p-3 rounded-lg mb-4 text-sm">
          Some cost rates aren't set yet — Ollama/Groq/infra costs may read as 0. Set them in Settings for an accurate P&amp;L.
        </div>
      )}
      {pnl.refunds_warning.count > 0 && (
        <div className="bg-error-container text-on-error-container p-3 rounded-lg mb-4 text-sm">
          ⚠️ {pnl.refunds_warning.count} failed/disputed payment(s) totaling {money(pnl.refunds_warning.amount)} — not subtracted from revenue.
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
        <div className="bg-surface rounded-lg shadow p-6 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Revenue</h3>
          <p className="text-3xl font-bold text-success">{money(pnl.revenue)}</p>
          <p className="text-sm text-on-surface-variant mt-1">{pnl.payment_count} payment(s)</p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Expenses</h3>
          <p className="text-3xl font-bold text-error">{money(pnl.expenses)}</p>
          <p className="text-sm text-on-surface-variant mt-1">see breakdown</p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Net Profit</h3>
          <p className={`text-3xl font-bold ${pnl.net_profit >= 0 ? 'text-primary' : 'text-error'}`}>{money(pnl.net_profit)}</p>
          <p className="text-sm text-on-surface-variant mt-1">{pnl.margin_pct}% margin</p>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-8">
        <div className="bg-surface rounded-lg shadow p-6">
          <h3 className="text-lg font-medium mb-3">Expense breakdown</h3>
          {[
            ['Stripe fees', pnl.expense_breakdown.stripe_fees],
            ['Ollama / LLM', pnl.expense_breakdown.ollama],
            ['Groq', pnl.expense_breakdown.groq],
            ['Fixed infra', pnl.expense_breakdown.infra],
          ].map(([k, v]) => (
            <div key={k as string} className="flex justify-between py-1 text-sm">
              <span className="text-on-surface-variant">{k}</span>
              <span className="font-medium">{money(v as number)}</span>
            </div>
          ))}
          <div className="flex justify-between py-1 mt-2 border-t border-outline text-sm font-semibold">
            <span>Total</span><span>{money(pnl.expenses)}</span>
          </div>
        </div>
        <div className="bg-surface rounded-lg shadow p-6">
          <h3 className="text-lg font-medium mb-3">Revenue breakdown</h3>
          <div className="flex justify-between py-1 text-sm">
            <span className="text-on-surface-variant">Plans</span>
            <span className="font-medium">{money(pnl.revenue_breakdown.plans)}</span>
          </div>
          <div className="flex justify-between py-1 text-sm">
            <span className="text-on-surface-variant">Bundles</span>
            <span className="font-medium">{money(pnl.revenue_breakdown.bundles)}</span>
          </div>
        </div>
      </div>

      <div className="bg-surface rounded-lg shadow p-6">
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-lg font-medium">30-day trend</h3>
          <div className="flex gap-4 text-xs">
            <span className="text-success">● Revenue</span>
            <span className="text-error">● Expenses</span>
            <span className="text-primary">● Profit</span>
          </div>
        </div>
        <TrendChart data={trends} />
      </div>
    </div>
  );
};

export default Finance;
