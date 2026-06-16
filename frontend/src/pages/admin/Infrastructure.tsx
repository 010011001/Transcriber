import React, { useState, useEffect, useCallback } from 'react';
import { adminApi } from '../../lib/adminApi';
import { PoolStatus, PoolKeyDetail, SystemStats, CacheStats } from '../../types';

const keyState = (k: PoolKeyDetail): { label: string; cls: string } => {
  if (k.banned) return { label: 'banned', cls: 'text-error' };
  if (k.is_cooling && k.cooldown_until * 1000 > Date.now()) return { label: 'cooling', cls: 'text-warning' };
  return { label: 'ok', cls: 'text-success' };
};

const PoolTable: React.FC<{ title: string; pool?: PoolStatus; onCheck: () => void; checking: boolean }> = ({
  title, pool, onCheck, checking,
}) => (
  <div className="bg-surface rounded-lg shadow p-6">
    <div className="flex items-center justify-between mb-3">
      <h3 className="text-lg font-medium">{title} {pool ? `(${pool.total_keys} keys)` : ''}</h3>
      <button onClick={onCheck} disabled={checking}
        className="px-3 py-1 text-sm rounded-md bg-primary text-on-primary disabled:opacity-50">
        {checking ? 'Checking…' : 'Run health check'}
      </button>
    </div>
    {!pool ? <p className="text-sm text-on-surface-variant">Pool data unavailable.</p> : (
      <>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-on-surface-variant border-b border-outline">
              <th className="py-1 pr-2">Key</th><th className="py-1 pr-2">State</th>
              <th className="py-1 pr-2">RPM</th><th className="py-1 pr-2">Today</th>
            </tr>
          </thead>
          <tbody>
            {pool.keys.map((k) => {
              const s = keyState(k);
              return (
                <tr key={k.label} className="border-b border-outline/40">
                  <td className="py-1 pr-2">{k.label}</td>
                  <td className={`py-1 pr-2 font-medium ${s.cls}`}>● {s.label}</td>
                  <td className="py-1 pr-2">{k.requests_this_minute}</td>
                  <td className="py-1 pr-2">{k.requests_today}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <p className="text-xs text-on-surface-variant mt-2">
          {pool.available_keys} ok · {pool.cooling_keys} cooling · {pool.banned_keys} banned
        </p>
      </>
    )}
  </div>
);

const Infrastructure: React.FC = () => {
  const [groq, setGroq] = useState<PoolStatus>();
  const [ollama, setOllama] = useState<PoolStatus>();
  const [system, setSystem] = useState<SystemStats>();
  const [cache, setCache] = useState<CacheStats>();
  const [checking, setChecking] = useState<'groq' | 'ollama' | null>(null);

  const load = useCallback(async () => {
    const [g, o, s, c] = await Promise.allSettled([
      adminApi.getGroqPoolStatus(), adminApi.getOllamaPoolStatus(),
      adminApi.getSystemHealth(), adminApi.getCacheStats(),
    ]);
    if (g.status === 'fulfilled') setGroq(g.value.groq_pool);
    if (o.status === 'fulfilled') setOllama(o.value.ollama_pool);
    if (s.status === 'fulfilled') setSystem(s.value);
    if (c.status === 'fulfilled') setCache(c.value);
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [load]);

  const runCheck = async (which: 'groq' | 'ollama') => {
    setChecking(which);
    try {
      if (which === 'groq') await adminApi.runGroqHealthCheck();
      else await adminApi.runOllamaHealthCheck();
      await load();
    } finally {
      setChecking(null);
    }
  };

  const anyBanned = (groq?.banned_keys || 0) + (ollama?.banned_keys || 0) > 0;

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Infrastructure</h1>

      {anyBanned && (
        <div className="bg-error-container text-on-error-container p-3 rounded-lg mb-4 text-sm font-medium">
          ⚠️ One or more API keys are banned — transcription/LLM capacity is reduced.
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-8">
        <PoolTable title="Groq pool" pool={groq} onCheck={() => runCheck('groq')} checking={checking === 'groq'} />
        <PoolTable title="Ollama pool" pool={ollama} onCheck={() => runCheck('ollama')} checking={checking === 'ollama'} />
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="bg-surface rounded-lg shadow p-6">
          <h3 className="text-lg font-medium mb-3">System</h3>
          {system ? (
            <ul className="text-sm space-y-1">
              <li>API: <span className="text-success">{system.api_status}</span></li>
              <li>Supabase: <span className="text-success">{system.supabase_status}</span></li>
              <li>Disk: {system.disk_usage_gb}/{system.disk_total_gb} GB ({system.disk_percent_used}%)</li>
            </ul>
          ) : <p className="text-sm text-on-surface-variant">Unavailable</p>}
        </div>
        <div className="bg-surface rounded-lg shadow p-6">
          <h3 className="text-lg font-medium mb-3">Queue &amp; workers</h3>
          {system ? (
            <ul className="text-sm space-y-1">
              <li>Queued: {system.redis_queue_size}</li>
              <li>Processing: {system.active_tasks}</li>
              <li>Workers: {system.worker_count}</li>
            </ul>
          ) : <p className="text-sm text-on-surface-variant">Unavailable</p>}
        </div>
        <div className="bg-surface rounded-lg shadow p-6">
          <h3 className="text-lg font-medium mb-3">Cache</h3>
          {cache ? (
            <ul className="text-sm space-y-1">
              <li>Cached videos: {cache.total_cached_videos}</li>
              <li>Hits (all-time): {cache.cache_hits_all_time}</li>
              <li>Est. saved: ${cache.estimated_cost_saved_usd.toFixed(2)}</li>
            </ul>
          ) : <p className="text-sm text-on-surface-variant">Unavailable</p>}
        </div>
      </div>
    </div>
  );
};

export default Infrastructure;
