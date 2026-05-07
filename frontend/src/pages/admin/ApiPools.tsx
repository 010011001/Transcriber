import React, { useState, useEffect, useCallback } from 'react';
import { adminApi } from '../../lib/adminApi';
import { PoolStatus, PoolKeyDetail } from '../../types';

type ActiveTab = 'groq' | 'ollama';

const ApiPools: React.FC = () => {
  const [activeTab, setActiveTab] = useState<ActiveTab>('groq');
  const [groqPool, setGroqPool] = useState<PoolStatus | null>(null);
  const [ollamaPool, setOllamaPool] = useState<PoolStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [healthCheckLoading, setHealthCheckLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    try {
      setLoading(true);
      const [groqData, ollamaData] = await Promise.all([
        adminApi.getGroqPoolStatus(),
        adminApi.getOllamaPoolStatus(),
      ]);
      setGroqPool(groqData.groq_pool);
      setOllamaPool(ollamaData.ollama_pool);
      setError(null);
    } catch (err) {
      setError('Failed to load pool status');
      console.error(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchStatus();
    const interval = setInterval(fetchStatus, 10000);
    return () => clearInterval(interval);
  }, [fetchStatus]);

  const runHealthCheck = async () => {
    setHealthCheckLoading(true);
    try {
      if (activeTab === 'groq') {
        await adminApi.runGroqHealthCheck();
      } else {
        await adminApi.runOllamaHealthCheck();
      }
      // Refresh status after health check
      await fetchStatus();
    } catch (err) {
      console.error('Health check failed:', err);
    } finally {
      setHealthCheckLoading(false);
    }
  };

  const pool = activeTab === 'groq' ? groqPool : ollamaPool;
  const rpmLimit = activeTab === 'groq' ? 18 : 10;
  const rpdLimit = activeTab === 'groq' ? 1900 : 1000;

  const formatCooldownTime = (cooldownUntil: number) => {
    if (!cooldownUntil) return '';
    const now = Date.now() / 1000;
    const secondsLeft = Math.max(0, Math.floor(cooldownUntil - now));
    const minutes = Math.floor(secondsLeft / 60);
    const seconds = secondsLeft % 60;
    return `${minutes}:${seconds.toString().padStart(2, '0')}`;
  };

  const formatTimestamp = (ts: number) => {
    if (!ts) return 'Never';
    return new Date(ts * 1000).toLocaleTimeString();
  };

  if (loading && !groqPool && !ollamaPool) {
    return (
      <div className="h-64 flex items-center justify-center">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary"></div>
      </div>
    );
  }

  if (error && !pool) {
    return (
      <div className="bg-error-container text-on-error-container p-4 rounded-lg">
        {error}
      </div>
    );
  }

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold">API Pools</h1>
        <button
          onClick={runHealthCheck}
          disabled={healthCheckLoading}
          className={`px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
            healthCheckLoading
              ? 'bg-surface-variant text-on-surface-variant cursor-not-allowed'
              : 'bg-primary text-on-primary hover:opacity-90'
          }`}
        >
          {healthCheckLoading ? (
            <span className="flex items-center gap-2">
              <span className="animate-spin inline-block w-4 h-4 border-2 border-current border-t-transparent rounded-full"></span>
              Checking...
            </span>
          ) : (
            `Run ${activeTab === 'groq' ? 'Groq' : 'Ollama'} Health Check`
          )}
        </button>
      </div>

      {/* Tab Switcher */}
      <div className="flex gap-1 mb-6 bg-surface-variant rounded-lg p-1">
        <button
          onClick={() => setActiveTab('groq')}
          className={`flex-1 px-4 py-2 rounded-md text-sm font-medium transition-colors ${
            activeTab === 'groq'
              ? 'bg-primary text-on-primary'
              : 'text-on-surface-variant hover:text-on-surface'
          }`}
        >
          Groq Pool ({groqPool?.total_keys ?? 0} keys)
        </button>
        <button
          onClick={() => setActiveTab('ollama')}
          className={`flex-1 px-4 py-2 rounded-md text-sm font-medium transition-colors ${
            activeTab === 'ollama'
              ? 'bg-primary text-on-primary'
              : 'text-on-surface-variant hover:text-on-surface'
          }`}
        >
          Ollama Pool ({ollamaPool?.total_keys ?? 0} keys)
        </button>
      </div>

      {pool && (
        <>
          {/* Pool Summary */}
          <div className="grid grid-cols-2 md:grid-cols-6 gap-4 mb-8">
            <div className="bg-surface rounded-lg shadow p-5 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
              <h3 className="text-sm font-medium text-on-surface-variant mb-1">Total Keys</h3>
              <p className="text-3xl font-bold text-primary">{pool.total_keys}</p>
            </div>
            <div className="bg-surface rounded-lg shadow p-5 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
              <h3 className="text-sm font-medium text-on-surface-variant mb-1">Available</h3>
              <p className="text-3xl font-bold text-success">{pool.available_keys}</p>
            </div>
            <div className="bg-surface rounded-lg shadow p-5 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
              <h3 className="text-sm font-medium text-on-surface-variant mb-1">Cooling</h3>
              <p className="text-3xl font-bold text-warning">{pool.cooling_keys}</p>
            </div>
            <div className="bg-surface rounded-lg shadow p-5 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
              <h3 className="text-sm font-medium text-on-surface-variant mb-1">Banned</h3>
              <p className={`text-3xl font-bold ${pool.banned_keys > 0 ? 'text-error' : 'text-success'}`}>
                {pool.banned_keys}
              </p>
            </div>
            <div className="bg-surface rounded-lg shadow p-5 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
              <h3 className="text-sm font-medium text-on-surface-variant mb-1">Weekly Usage</h3>
              <p className="text-3xl font-bold text-primary">
                {pool.total_weekly_requests ?? 0}/{pool.max_weekly_capacity ?? 0}
              </p>
              <p className="text-xs text-on-surface-variant mt-1">
                Resets Monday · {pool.overall_weekly_pct ?? 0}% used
              </p>
            </div>
            <div className="bg-surface rounded-lg shadow p-5 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
              <h3 className="text-sm font-medium text-on-surface-variant mb-1">Monthly Usage</h3>
              <p className="text-3xl font-bold text-primary">
                {pool.total_monthly_requests ?? 0}
              </p>
              <p className="text-xs text-on-surface-variant mt-1">
                Last month: {pool.total_last_month_requests ?? 0}
              </p>
            </div>
          </div>

          {/* Key Status Cards */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {pool.keys.map((key: PoolKeyDetail) => (
              <KeyCard
                key={key.label}
                keyDetail={key}
                rpmLimit={rpmLimit}
                rpdLimit={rpdLimit}
                formatCooldownTime={formatCooldownTime}
                formatTimestamp={formatTimestamp}
              />
            ))}
          </div>

          {/* Legend */}
          <div className="mt-8 bg-surface rounded-lg shadow p-6">
            <h3 className="text-lg font-medium mb-4">Status Legend</h3>
            <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
              <div className="flex items-center">
                <div className="w-3 h-3 bg-success rounded-full mr-2"></div>
                <span className="text-sm">Active</span>
              </div>
              <div className="flex items-center">
                <div className="w-3 h-3 bg-warning rounded-full mr-2"></div>
                <span className="text-sm">Cooling</span>
              </div>
              <div className="flex items-center">
                <div className="w-3 h-3 bg-error rounded-full mr-2"></div>
                <span className="text-sm">Banned</span>
              </div>
              <div className="flex items-center">
                <div className="w-3 h-3 bg-blue-500 rounded-full mr-2"></div>
                <span className="text-sm">Normal (&lt;60%)</span>
              </div>
              <div className="flex items-center">
                <div className="w-3 h-3 bg-orange-500 rounded-full mr-2"></div>
                <span className="text-sm">High (&gt;80%)</span>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
};

// ─── Key Card Component ──────────────────────────────────

interface KeyCardProps {
  keyDetail: PoolKeyDetail;
  rpmLimit: number;
  rpdLimit: number;
  formatCooldownTime: (ts: number) => string;
  formatTimestamp: (ts: number) => string;
}

const KeyCard: React.FC<KeyCardProps> = ({
  keyDetail,
  rpmLimit,
  rpdLimit,
  formatCooldownTime,
  formatTimestamp,
}) => {
  const rpmPct = (keyDetail.requests_this_minute / rpmLimit) * 100;
  const rpdPct = (keyDetail.requests_today / rpdLimit) * 100;

  const getBarColor = (pct: number) => {
    if (pct > 80) return 'bg-error';
    if (pct > 60) return 'bg-warning';
    return 'bg-success';
  };

  const getStatusBadge = () => {
    if (keyDetail.banned) {
      return (
        <span className="px-2 py-0.5 text-xs rounded-full bg-error text-white font-medium">
          Banned
        </span>
      );
    }
    if (keyDetail.is_cooling) {
      return (
        <span className="px-2 py-0.5 text-xs rounded-full bg-warning-container text-on-warning-container font-medium">
          Cooling
        </span>
      );
    }
    return (
      <span className="px-2 py-0.5 text-xs rounded-full bg-success-container text-on-success-container font-medium">
        Active
      </span>
    );
  };

  return (
    <div className={`bg-surface rounded-lg shadow p-5 border-l-4 ${
      keyDetail.banned ? 'border-error' : keyDetail.is_cooling ? 'border-warning' : 'border-success'
    }`}>
      <div className="flex justify-between items-start mb-3">
        <h3 className="text-base font-semibold">{keyDetail.label}</h3>
        {getStatusBadge()}
      </div>

      {/* Ban reason */}
      {keyDetail.banned && keyDetail.ban_reason && (
        <div className="mb-3 p-2 bg-error-container text-on-error-container rounded text-xs">
          {keyDetail.ban_reason}
        </div>
      )}

      {/* RPM Progress */}
      <div className="mb-3">
        <div className="flex justify-between text-xs mb-1 text-on-surface-variant">
          <span>RPM: {keyDetail.requests_this_minute}/{rpmLimit}</span>
          <span>{rpmPct.toFixed(0)}%</span>
        </div>
        <div className="w-full bg-surface-variant rounded-full h-1.5">
          <div
            className={`h-1.5 rounded-full transition-all ${getBarColor(rpmPct)}`}
            style={{ width: `${Math.min(rpmPct, 100)}%` }}
          ></div>
        </div>
      </div>

      {/* RPD Progress */}
      <div className="mb-3">
        <div className="flex justify-between text-xs mb-1 text-on-surface-variant">
          <span>RPD: {keyDetail.requests_today}/{rpdLimit}</span>
          <span>{rpdPct.toFixed(0)}%</span>
        </div>
        <div className="w-full bg-surface-variant rounded-full h-1.5">
          <div
            className={`h-1.5 rounded-full transition-all ${getBarColor(rpdPct)}`}
            style={{ width: `${Math.min(rpdPct, 100)}%` }}
          ></div>
        </div>
      </div>

      {/* Weekly Usage */}
      <div className="mb-3">
        <div className="flex justify-between text-xs mb-1 text-on-surface-variant">
          <span>Weekly: {keyDetail.requests_this_week ?? 0}/125</span>
          <span className={(
            (keyDetail.weekly_usage_pct ?? 0) >= 80
              ? 'text-warning font-bold'
              : ''
          )}>
            {(keyDetail.weekly_usage_pct ?? 0).toFixed(1)}%
          </span>
        </div>
        <div className="w-full bg-surface-variant rounded-full h-1.5">
          <div
            className={`h-1.5 rounded-full transition-all ${
              (keyDetail.weekly_usage_pct ?? 0) >= 80 ? 'bg-warning' : 'bg-primary'
            }`}
            style={{ width: `${Math.min(keyDetail.weekly_usage_pct ?? 0, 100)}%` }}
          ></div>
        </div>
      </div>

      {/* Stats row */}
      <div className="flex justify-between text-xs text-on-surface-variant pt-2 border-t border-outline-variant">
        <span>Lifetime: {keyDetail.total_lifetime_requests.toLocaleString()}</span>
        <span>Checked: {formatTimestamp(keyDetail.last_health_check)}</span>
      </div>

      {/* Cooldown Timer */}
      {keyDetail.is_cooling && keyDetail.cooldown_until > 0 && (
        <div className="mt-2 text-xs text-warning font-medium">
          Cooldown: {formatCooldownTime(keyDetail.cooldown_until)} remaining
        </div>
      )}
    </div>
  );
};

export default ApiPools;
