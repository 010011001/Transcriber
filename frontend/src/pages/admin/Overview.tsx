import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { adminApi } from '../../lib/adminApi';
import { OverviewStats, TrendPoint, DisputesSummary } from '../../types';

const Sparkline: React.FC<{ data: TrendPoint[] }> = ({ data }) => {
  if (!data.length) return null;
  const w = 600, h = 80;
  const vals = data.map((d) => d.profit);
  const max = Math.max(1, ...vals), min = Math.min(0, ...vals);
  const pts = data.map((d, i) => {
    const x = (i * w) / Math.max(1, data.length - 1);
    const y = h - ((d.profit - min) / (max - min)) * h;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-20">
      <polyline points={pts} fill="none" stroke="#3b82f6" strokeWidth="2" />
    </svg>
  );
};

const Tile: React.FC<{ label: string; value: React.ReactNode; sub?: string; to?: string; accent?: string }> = ({
  label, value, sub, to, accent = 'text-on-surface',
}) => {
  const inner = (
    <div className="bg-surface rounded-lg shadow p-6 h-full transition-all duration-300 hover:-translate-y-1 hover:shadow-lg border border-transparent hover:border-primary/30">
      <h3 className="text-sm font-medium text-on-surface-variant mb-1">{label}</h3>
      <p className={`text-3xl font-bold ${accent}`}>{value}</p>
      {sub && <p className="text-xs text-on-surface-variant mt-1">{sub}</p>}
    </div>
  );
  return to ? <Link to={to}>{inner}</Link> : inner;
};

const Overview: React.FC = () => {
  const [stats, setStats] = useState<OverviewStats | null>(null);
  const [trends, setTrends] = useState<TrendPoint[]>([]);
  const [disputes, setDisputes] = useState<DisputesSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = async () => {
      try {
        const [s, t] = await Promise.all([adminApi.getOverviewStats(), adminApi.getTrends(30)]);
        setStats(s);
        setTrends(t);
        setError(null);
        adminApi.getDisputesSummary().then(setDisputes).catch(() => {});
      } catch (err) {
        setError('Failed to load overview');
        console.error(err);
      }
    };
    load();
    const i = setInterval(load, 30000);
    return () => clearInterval(i);
  }, []);

  if (error && !stats) return <div className="bg-error-container text-on-error-container p-4 rounded-lg">{error}</div>;
  if (!stats) {
    return (
      <div className="h-64 flex items-center justify-center">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary"></div>
      </div>
    );
  }

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Overview</h1>

      {disputes && disputes.disputes.open > 0 && (
        <Link
          to="/admin/disputes"
          className="flex items-center justify-between mb-6 rounded-lg border border-red-500/40 bg-red-500/10 px-5 py-4 hover:bg-red-500/15 transition-colors"
        >
          <div className="text-sm">
            ⚠ <strong>{disputes.disputes.open} open dispute{disputes.disputes.open > 1 ? 's' : ''}</strong>
            {' '}— <strong>${disputes.disputes.amount_at_risk.toFixed(2)}</strong> at risk. Review before the response deadline.
          </div>
          <span className="text-sm font-semibold text-red-600 whitespace-nowrap ml-3">Investigate →</span>
        </Link>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6 mb-6">
        <Tile label="Revenue today" value={`$${stats.revenue_today.toFixed(2)}`} sub={`${stats.jobs_today_payments} payment(s)`} to="/admin/finance" accent="text-success" />
        <Tile label="Online now" value={stats.online_now} sub="active in last 15 min" to="/admin/users" />
        <Tile label="Net profit today" value={`$${stats.net_profit_today.toFixed(2)}`} sub={`${stats.margin_pct}% margin`} to="/admin/finance" accent="text-primary" />
        <Tile
          label="Alerts"
          value={stats.banned_keys > 0 ? `⚠️ ${stats.banned_keys}` : '✓ 0'}
          sub={stats.banned_keys > 0 ? 'banned API key(s)' : 'all keys healthy'}
          to="/admin/infrastructure"
          accent={stats.banned_keys > 0 ? 'text-error' : 'text-success'}
        />
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4 mb-8 text-sm">
        <div className="bg-surface rounded-lg shadow p-4"><span className="text-on-surface-variant">Signups today</span><div className="text-xl font-bold">{stats.signups_today}</div></div>
        <div className="bg-surface rounded-lg shadow p-4"><span className="text-on-surface-variant">Active users (24h)</span><div className="text-xl font-bold">{stats.active_users_24h}</div></div>
        <div className="bg-surface rounded-lg shadow p-4"><span className="text-on-surface-variant">Failed jobs today</span><div className="text-xl font-bold">{stats.failed_jobs_today}</div></div>
        <div className="bg-surface rounded-lg shadow p-4"><span className="text-on-surface-variant">Total users</span><div className="text-xl font-bold">{stats.total_users}</div></div>
      </div>

      <div className="bg-surface rounded-lg shadow p-6">
        <h3 className="text-lg font-medium mb-2">30-day profit trend</h3>
        <Sparkline data={trends} />
      </div>
    </div>
  );
};

export default Overview;
