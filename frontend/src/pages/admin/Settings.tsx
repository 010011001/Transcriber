import React, { useState, useEffect } from 'react';
import { adminApi } from '../../lib/adminApi';
import { CostConfig, AuditEntry } from '../../types';

const FIELDS: { key: keyof CostConfig; label: string; hint: string }[] = [
  { key: 'stripe_pct', label: 'Stripe %', hint: 'e.g. 0.029 for 2.9%' },
  { key: 'stripe_flat', label: 'Stripe flat fee ($)', hint: 'e.g. 0.30' },
  { key: 'groq_usd_per_1k_tokens', label: 'Groq $ / 1k tokens', hint: '0 if free tier' },
  { key: 'ollama_usd_per_1k_tokens', label: 'Ollama $ / 1k tokens', hint: 'your LLM cloud rate' },
  { key: 'monthly_infra_usd', label: 'Monthly infra ($)', hint: 'server + Supabase + R2' },
];

const Settings: React.FC = () => {
  const [costs, setCosts] = useState<CostConfig | null>(null);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const [c, a] = await Promise.all([adminApi.getCosts(), adminApi.getAudit(100)]);
        setCosts(c);
        setAudit(a);
      } catch {
        setError('Failed to load settings');
      }
    })();
  }, []);

  const save = async () => {
    if (!costs) return;
    try {
      setSaving(true);
      const updated = await adminApi.updateCosts(costs);
      setCosts(updated);
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch {
      setError('Failed to save cost rates');
    } finally {
      setSaving(false);
    }
  };

  if (!costs) {
    return error ? (
      <div className="bg-error-container text-on-error-container p-4 rounded-lg">{error}</div>
    ) : (
      <div className="h-64 flex items-center justify-center">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary"></div>
      </div>
    );
  }

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Settings</h1>

      <div className="bg-surface rounded-lg shadow p-6 mb-8 max-w-2xl">
        <h3 className="text-lg font-medium mb-1">Cost rates</h3>
        <p className="text-sm text-on-surface-variant mb-4">Used to compute the Finance P&amp;L. Your numbers — set them accurately.</p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {FIELDS.map((f) => (
            <label key={f.key} className="block">
              <span className="text-sm font-medium">{f.label}</span>
              <input
                type="number"
                step="any"
                value={costs[f.key]}
                onChange={(e) => setCosts({ ...costs, [f.key]: parseFloat(e.target.value) || 0 })}
                className="mt-1 w-full px-3 py-2 rounded-md bg-surface-variant text-on-surface border border-outline"
              />
              <span className="text-xs text-on-surface-variant">{f.hint}</span>
            </label>
          ))}
        </div>
        <div className="mt-4 flex items-center gap-3">
          <button
            onClick={save}
            disabled={saving}
            className="px-4 py-2 rounded-md bg-primary text-on-primary disabled:opacity-50"
          >
            {saving ? 'Saving…' : 'Save changes'}
          </button>
          {saved && <span className="text-success text-sm">Saved ✓</span>}
        </div>
      </div>

      <div className="bg-surface rounded-lg shadow p-6">
        <h3 className="text-lg font-medium mb-4">Admin audit log</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-on-surface-variant border-b border-outline">
                <th className="py-2 pr-4">When</th>
                <th className="py-2 pr-4">Admin</th>
                <th className="py-2 pr-4">Action</th>
                <th className="py-2 pr-4">Target user</th>
              </tr>
            </thead>
            <tbody>
              {audit.length === 0 && (
                <tr><td colSpan={4} className="py-3 text-on-surface-variant">No actions logged yet.</td></tr>
              )}
              {audit.map((a) => (
                <tr key={a.id} className="border-b border-outline/50">
                  <td className="py-2 pr-4 whitespace-nowrap">{new Date(a.created_at).toLocaleString()}</td>
                  <td className="py-2 pr-4">{a.admin_email}</td>
                  <td className="py-2 pr-4 font-medium">{a.action}</td>
                  <td className="py-2 pr-4 font-mono text-xs">{a.target_user_id || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

export default Settings;
