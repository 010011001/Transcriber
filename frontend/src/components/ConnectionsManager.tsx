import { useState, useEffect, useCallback } from 'react';
import { Plug, Loader2, Trash2, AlertTriangle, PlayCircle, Check } from 'lucide-react';
import { useToast } from '../contexts/ToastContext';
import { SaaSCard } from './index';
import { api } from '../lib/api';

interface Connection {
  id: string;
  provider: string;
  status: string;
  account_label?: string;
  config?: { tools?: string[] };
  last_used_at?: string;
  last_error?: string;
}

const ALL_TOOLS = [
  { id: 'check_availability', label: 'Check availability' },
  { id: 'book_appointment', label: 'Book appointment' },
];

/**
 * Bring-your-own-webhook connection.
 *
 * Lets the assistant call into a workflow the customer already controls (n8n,
 * Make, Zapier) instead of waiting on us to integrate their calendar. No OAuth,
 * no vendor account.
 */
export default function ConnectionsManager() {
  const { showError, showSuccess } = useToast();

  const [connections, setConnections] = useState<Connection[]>([]);
  const [encryptionReady, setEncryptionReady] = useState(true);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [url, setUrl] = useState('');
  const [secret, setSecret] = useState('');
  const [tools, setTools] = useState<string[]>(ALL_TOOLS.map((t) => t.id));
  const [testResult, setTestResult] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get('/api/connections');
      setConnections(data.connections || []);
      setEncryptionReady(data.encryption_ready !== false);
    } catch {
      setConnections([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const webhook = connections.find((c) => c.provider === 'webhook');

  async function save() {
    setBusy(true);
    setTestResult(null);
    try {
      await api.post('/api/connections/webhook', {
        url: url.trim(), signing_secret: secret.trim(), tools,
      });
      setUrl(''); setSecret('');
      await load();
      showSuccess('Webhook connected. Send a test to check it answers.');
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not save the webhook.');
    } finally {
      setBusy(false);
    }
  }

  async function sendTest() {
    setBusy(true);
    setTestResult(null);
    try {
      const { data } = await api.post('/api/connections/webhook/test');
      setTestResult(data.received);
    } catch (e: any) {
      setTestResult(e?.response?.data?.detail?.message || 'The test failed.');
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!confirm('Disconnect this webhook? The assistant will stop being able to check or book.')) return;
    setBusy(true);
    try {
      await api.delete('/api/connections/webhook');
      setTestResult(null);
      await load();
    } catch {
      showError('Could not disconnect.');
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return (
      <SaaSCard className="p-5">
        <Header />
        <div className="mt-3 flex items-center gap-2 text-[13px] text-on-surface-variant">
          <Loader2 size={14} className="animate-spin" /> Loading…
        </div>
      </SaaSCard>
    );
  }

  return (
    <SaaSCard className="p-5 space-y-4">
      <Header />

      {!encryptionReady && (
        <div className="flex gap-2 p-3 rounded-lg bg-amber-500/10 border border-amber-500/30">
          <AlertTriangle size={16} className="text-amber-600 shrink-0 mt-0.5" />
          <p className="text-[12px] text-on-surface leading-relaxed">
            <strong>Not available yet.</strong> This server has no encryption key
            configured, so credentials can't be stored safely. Set
            <code className="mx-1">CONNECTION_SECRET_KEY</code> and restart.
          </p>
        </div>
      )}

      {webhook ? (
        <>
          <div className="p-3 rounded-lg bg-surface-container flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="text-[13px] font-semibold text-on-surface truncate">
                {webhook.account_label}
              </p>
              <p className="text-[11px] text-on-surface-variant mt-0.5">
                Handles: {(webhook.config?.tools || []).join(', ') || 'nothing'}
                {webhook.last_used_at && ` · last used ${new Date(webhook.last_used_at).toLocaleString()}`}
              </p>
              {webhook.last_error && (
                <p className="text-[11px] text-red-500 mt-1">Last error: {webhook.last_error}</p>
              )}
            </div>
            <button
              onClick={remove}
              disabled={busy}
              className="shrink-0 text-[12px] font-semibold text-red-500 hover:text-red-600 disabled:opacity-40 inline-flex items-center gap-1"
            >
              <Trash2 size={13} /> Disconnect
            </button>
          </div>

          <button
            onClick={sendTest}
            disabled={busy}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-full bg-primary/10 text-primary hover:bg-primary/20 border border-primary/20 font-semibold text-[13px] disabled:opacity-50"
          >
            {busy ? <Loader2 size={14} className="animate-spin" /> : <PlayCircle size={14} />}
            Send a test call
          </button>

          {testResult !== null && (
            <div className="p-3 rounded-lg bg-surface-container-highest border border-outline/20">
              <p className="text-[11px] font-bold text-on-surface-variant uppercase tracking-widest mb-1">
                What your workflow replied
              </p>
              {/* Verbatim, including failures — debugging this from inside a
                  live conversation is miserable. */}
              <p className="text-[12px] text-on-surface whitespace-pre-wrap break-words">{testResult}</p>
            </div>
          )}
        </>
      ) : (
        <>
          <p className="text-[13px] text-on-surface-variant leading-relaxed">
            Point the assistant at a workflow you already control — n8n, Make,
            Zapier or your own server — and it can check availability and book
            appointments through it. We POST the request; your workflow answers
            with a sentence the assistant reads back.
          </p>

          <div>
            <Label>Webhook URL</Label>
            <input
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://your-n8n.example.com/webhook/soundinked"
              className="mt-1 w-full px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
            <p className="text-[11px] text-on-surface-variant mt-1">
              Must be https and reachable from the internet.
            </p>
          </div>

          <div>
            <Label>Signing secret (optional)</Label>
            <input
              type="password"
              value={secret}
              onChange={(e) => setSecret(e.target.value)}
              placeholder="Leave blank to skip signing"
              className="mt-1 w-full px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
            <p className="text-[11px] text-on-surface-variant mt-1">
              We'll sign each request with it as <code>X-SoundInked-Signature</code>,
              so your workflow can prove the call really came from us.
            </p>
          </div>

          <div>
            <Label>What it handles</Label>
            <div className="mt-1 flex flex-wrap gap-2">
              {ALL_TOOLS.map((t) => {
                const on = tools.includes(t.id);
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setTools(on ? tools.filter((x) => x !== t.id) : [...tools, t.id])}
                    className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[12px] font-semibold border transition-colors ${
                      on
                        ? 'bg-primary/10 text-primary border-primary/30'
                        : 'bg-surface-container-highest text-on-surface-variant border-outline/20'
                    }`}
                  >
                    {on && <Check size={12} />} {t.label}
                  </button>
                );
              })}
            </div>
            <p className="text-[11px] text-on-surface-variant mt-1">
              The assistant is only offered the actions you enable here.
            </p>
          </div>

          <button
            onClick={save}
            disabled={busy || !url.trim() || !encryptionReady || tools.length === 0}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-full bg-primary text-on-primary font-semibold text-[13px] hover:bg-primary/90 disabled:opacity-50"
          >
            {busy ? <Loader2 size={14} className="animate-spin" /> : <Plug size={14} />}
            Connect webhook
          </button>
        </>
      )}
    </SaaSCard>
  );
}

function Header() {
  return (
    <div className="flex items-center gap-2">
      <Plug size={16} className="text-primary" />
      <h3 className="text-[14px] font-bold text-on-surface">Booking &amp; actions</h3>
    </div>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return (
    <span className="text-[11px] font-bold text-on-surface-variant uppercase tracking-widest">
      {children}
    </span>
  );
}
