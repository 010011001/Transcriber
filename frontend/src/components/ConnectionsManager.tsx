import { useState, useEffect, useCallback } from 'react';
import { Plug, Loader2, Trash2, AlertTriangle, PlayCircle, Check, Pencil } from 'lucide-react';
import { useToast } from '../contexts/ToastContext';
import { SaaSCard } from './index';
import { api } from '../lib/api';

interface CalcomConfig {
  tools?: string[];
  event_type_id?: number;
  require_email?: boolean;
  require_phone?: boolean;
  require_service?: boolean;
  require_notes?: boolean;
  change_cutoff_hours?: number;
}

interface Connection {
  id: string;
  provider: string;
  status: string;
  account_label?: string;
  config?: CalcomConfig;
  last_used_at?: string;
  last_error?: string;
}

interface EventType {
  id: number;
  title: string;
  slug: string;
  length_minutes: number;
  hidden: boolean;
  /** Where the appointment happens. Shown because Cal.com defaults every new
   *  event type to a VIDEO CALL, which is wrong for anyone booking visits. */
  location?: string;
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
  const [provider, setProvider] = useState<'calcom' | 'webhook'>('calcom');
  const [calKey, setCalKey] = useState('');
  const [eventTypeId, setEventTypeId] = useState('');
  // What the assistant must collect before it will book. An email OR phone is
  // always required by the server — without a contact the booking can never be
  // found again, so it could never be moved or cancelled. These are the extras
  // on top of that floor.
  const [reqEmail, setReqEmail] = useState(false);
  const [reqPhone, setReqPhone] = useState(false);
  const [reqService, setReqService] = useState(false);
  const [reqNotes, setReqNotes] = useState(false);
  const [cutoffHours, setCutoffHours] = useState('0');
  // The account's real event types. null = not asked yet or the lookup failed,
  // which is why the hand-typed field never goes away — a Cal.com blip must not
  // block setup entirely.
  const [eventTypes, setEventTypes] = useState<EventType[] | null>(null);
  const [loadingTypes, setLoadingTypes] = useState(false);
  const [editing, setEditing] = useState(false);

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
  const calcom = connections.find((c) => c.provider === 'calcom');
  // Cal.com wins when both are connected: it already knows business hours,
  // buffers and durations, so its answers are structurally better.
  const active = calcom || webhook;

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

  async function saveCalcom() {
    setBusy(true);
    setTestResult(null);
    try {
      await api.post('/api/connections/calcom', {
        api_key: calKey.trim(),
        event_type_id: Number(eventTypeId),
        require_email: reqEmail,
        require_phone: reqPhone,
        require_service: reqService,
        require_notes: reqNotes,
        change_cutoff_hours: Number(cutoffHours) || 0,
      });
      setCalKey(''); setEventTypeId(''); setEventTypes(null);
      await load();
      showSuccess('Cal.com connected. Send a test to check it answers.');
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not connect Cal.com.');
    } finally {
      setBusy(false);
    }
  }

  /** Ask Cal.com what this account can actually book. */
  async function loadEventTypes(key?: string) {
    setLoadingTypes(true);
    try {
      const { data } = await api.post('/api/connections/calcom/event-types',
        key ? { api_key: key } : {});
      const list: EventType[] = data.event_types || [];
      setEventTypes(list);
      if (list.length === 1 && !eventTypeId) setEventTypeId(String(list[0].id));
      if (!list.length) showError('That Cal.com account has no event types yet.');
    } catch (e: any) {
      setEventTypes(null);
      showError(e?.response?.data?.detail?.message
        || "Couldn't list your event types. You can still enter the ID by hand.");
    } finally {
      setLoadingTypes(false);
    }
  }

  /** Open the editor for a LIVE connection, pre-filled with what's stored. */
  function startEditing() {
    const cfg = (calcom?.config || {}) as CalcomConfig;
    setEventTypeId(cfg.event_type_id ? String(cfg.event_type_id) : '');
    setReqEmail(!!cfg.require_email);
    setReqPhone(!!cfg.require_phone);
    setReqService(!!cfg.require_service);
    setReqNotes(!!cfg.require_notes);
    setCutoffHours(String(cfg.change_cutoff_hours ?? 0));
    setEditing(true);
    setEventTypes(null);
    loadEventTypes();       // uses the stored key — never re-asks for it
  }

  /** Change settings on a live connection. No reconnect, no re-pasting keys. */
  async function saveSettings() {
    setBusy(true);
    setTestResult(null);
    try {
      await api.patch('/api/connections/calcom', {
        event_type_id: Number(eventTypeId),
        require_email: reqEmail,
        require_phone: reqPhone,
        require_service: reqService,
        require_notes: reqNotes,
        change_cutoff_hours: Number(cutoffHours) || 0,
      });
      setEditing(false);
      await load();
      showSuccess('Settings saved. Send a test to check it answers.');
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not save those settings.');
    } finally {
      setBusy(false);
    }
  }

  async function sendTest() {
    setBusy(true);
    setTestResult(null);
    try {
      const { data } = await api.post('/api/connections/test');
      setTestResult(data.received);
    } catch (e: any) {
      setTestResult(e?.response?.data?.detail?.message || 'The test failed.');
    } finally {
      setBusy(false);
    }
  }

  async function remove(which: string) {
    if (!confirm('Disconnect this? The assistant will stop being able to check or book.')) return;
    setBusy(true);
    try {
      await api.delete(`/api/connections/${which}`);
      setTestResult(null);
      // A list fetched with the old key must not be offered against a new one.
      setEventTypes(null); setEditing(false);
      await load();
    } catch {
      showError('Could not disconnect.');
    } finally {
      setBusy(false);
    }
  }

  /* Pick the appointment type instead of hand-copying a number out of a URL.
     Hand-copying is how a stale ID gets stored, and a stale ID is invisible
     until a visitor is told the calendar can't be checked. */
  function renderEventTypePicker(canUseStoredKey: boolean) {
    return (
      <div>
        <Label>Which appointment type</Label>
        {eventTypes && eventTypes.length > 0 ? (
          <select
            value={eventTypeId}
            onChange={(e) => setEventTypeId(e.target.value)}
            className="mt-1 w-full px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
          >
            <option value="">Choose one…</option>
            {eventTypes.map((t) => (
              <option key={t.id} value={t.id}>
                {t.title}{t.length_minutes ? ` · ${t.length_minutes} min` : ''}
                {t.location ? ` · ${t.location}` : ''}
                {t.hidden ? ' · hidden' : ''}
              </option>
            ))}
          </select>
        ) : (
          <div className="flex gap-2 mt-1">
            <input
              type="number"
              value={eventTypeId}
              onChange={(e) => setEventTypeId(e.target.value)}
              placeholder="2370524"
              className="flex-1 px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
            <button
              type="button"
              onClick={() => loadEventTypes(canUseStoredKey ? undefined : calKey.trim())}
              disabled={loadingTypes || (!canUseStoredKey && !calKey.trim())}
              className="shrink-0 px-3 py-2 rounded-lg text-[12px] font-semibold bg-primary/10 text-primary border border-primary/20 hover:bg-primary/20 disabled:opacity-40"
            >
              {loadingTypes ? <Loader2 size={13} className="animate-spin" /> : 'Load mine'}
            </button>
          </div>
        )}
        <p className="text-[11px] text-on-surface-variant mt-1">
          {eventTypes && eventTypes.length > 0
            ? 'Straight from your Cal.com account, so it can’t be a number that no longer exists. Check where it says the appointment happens — Cal.com makes every new event type a video call, which is wrong if people are coming to you.'
            : canUseStoredKey
              ? 'Load your event types, or type the ID from the event type’s URL.'
              : 'Paste your API key above, then load your event types — or type the ID by hand.'}
        </p>
      </div>
    );
  }

  function renderBookingRules() {
    return (
      <div className="rounded-lg border border-outline/20 p-3">
        <Label>Before it books, the assistant must have</Label>
        <p className="text-[11px] text-on-surface-variant mt-1 mb-2">
          A name and <strong>either an email or a phone number</strong> are always
          required — without a contact detail the booking can't be found again,
          so it could never be moved or cancelled. Tick anything else you insist on;
          the assistant will keep asking until it has them rather than booking a
          half-finished appointment. Notes are the exception — "nothing to add" is
          a real answer, so that one prompts once and then books either way.
        </p>
        {([
          ['Email address', reqEmail, setReqEmail],
          ['Phone number', reqPhone, setReqPhone],
          ['What the appointment is for', reqService, setReqService],
          ['Ask if they have anything to add (never blocks)', reqNotes, setReqNotes],
        ] as const).map(([label, value, set]) => (
          <label key={label} className="flex items-center gap-2 text-[13px] py-0.5 cursor-pointer">
            <input
              type="checkbox"
              checked={value}
              onChange={(e) => set(e.target.checked)}
              className="accent-primary"
            />
            {label}
          </label>
        ))}

        <div className="mt-3">
          <Label>Stop changes close to the appointment</Label>
          <div className="flex items-center gap-2 mt-1">
            <input
              type="number"
              min={0}
              max={168}
              value={cutoffHours}
              onChange={(e) => setCutoffHours(e.target.value)}
              className="w-24 px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
            <span className="text-[13px] text-on-surface-variant">hours before</span>
          </div>
          <p className="text-[11px] text-on-surface-variant mt-1">
            0 means people can reschedule or cancel right up to the start time.
            Set 2 or 24 if a late change costs you the slot.
          </p>
        </div>
      </div>
    );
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

      {active ? (
        <>
          <div className="p-3 rounded-lg bg-surface-container flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="text-[13px] font-semibold text-on-surface truncate">
                {active.provider === 'calcom' ? 'Cal.com' : 'Webhook'} · {active.account_label}
              </p>
              <p className="text-[11px] text-on-surface-variant mt-0.5">
                {active.provider === 'calcom'
                  ? `Event type ${(active.config as { event_type_id?: number })?.event_type_id ?? '—'}`
                  : `Handles: ${(active.config?.tools || []).join(', ') || 'nothing'}`}
                {active.last_used_at && ` · last used ${new Date(active.last_used_at).toLocaleString()}`}
              </p>
              {active.last_error && (
                <p className="text-[11px] text-red-500 mt-1">Last error: {active.last_error}</p>
              )}
              {calcom && webhook && (
                <p className="text-[11px] text-on-surface-variant mt-1">
                  Your webhook is connected too, but Cal.com takes priority.
                </p>
              )}
            </div>
            <div className="shrink-0 flex flex-col items-end gap-1.5">
              {active.provider === 'calcom' && (
                <button
                  onClick={startEditing}
                  disabled={busy}
                  className="text-[12px] font-semibold text-primary hover:text-primary/80 disabled:opacity-40 inline-flex items-center gap-1"
                >
                  <Pencil size={13} /> Edit settings
                </button>
              )}
              <button
                onClick={() => remove(active.provider)}
                disabled={busy}
                className="text-[12px] font-semibold text-red-500 hover:text-red-600 disabled:opacity-40 inline-flex items-center gap-1"
              >
                <Trash2 size={13} /> Disconnect
              </button>
            </div>
          </div>

          {/* Changing a setting used to mean disconnecting and re-pasting the
              key, which made a one-number fix feel like a migration — and left
              booking dead in between. */}
          {editing && active.provider === 'calcom' && (
            <div className="space-y-4 p-3 rounded-lg border border-primary/20 bg-primary/[0.03]">
              {renderEventTypePicker(true)}
              {renderBookingRules()}
              <div className="flex gap-2">
                <button
                  onClick={saveSettings}
                  disabled={busy || !eventTypeId}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-full bg-primary text-on-primary font-semibold text-[13px] hover:bg-primary/90 disabled:opacity-50"
                >
                  {busy ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
                  Save settings
                </button>
                <button
                  onClick={() => setEditing(false)}
                  disabled={busy}
                  className="px-4 py-2 rounded-full text-[13px] font-semibold text-on-surface-variant hover:text-on-surface disabled:opacity-40"
                >
                  Cancel
                </button>
              </div>
            </div>
          )}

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
          <div className="flex gap-2">
            {([
              { id: 'calcom', label: 'Cal.com' },
              { id: 'webhook', label: 'Your own workflow' },
            ] as const).map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => setProvider(p.id)}
                className={`px-3.5 py-1.5 rounded-lg text-[13px] font-semibold border transition-colors ${
                  provider === p.id
                    ? 'bg-primary/10 text-primary border-primary/30'
                    : 'bg-surface-container-highest text-on-surface-variant border-outline/20'
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>

          {provider === 'calcom' ? (
            <>
              <p className="text-[13px] text-on-surface-variant leading-relaxed">
                Cal.com already knows your opening hours, appointment lengths and
                buffers, so the assistant only ever offers times that are genuinely
                bookable. It syncs to Google and Outlook for you.
              </p>

              <div>
                <Label>Cal.com API key</Label>
                <input
                  type="password"
                  value={calKey}
                  onChange={(e) => setCalKey(e.target.value)}
                  placeholder="cal_live_..."
                  className="mt-1 w-full px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
                />
                <p className="text-[11px] text-on-surface-variant mt-1">
                  Cal.com → Settings → Developer → API keys. We check it works before saving.
                </p>
              </div>

              {renderEventTypePicker(false)}

              {renderBookingRules()}

              <button
                onClick={saveCalcom}
                disabled={busy || !calKey.trim() || !eventTypeId || !encryptionReady}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-full bg-primary text-on-primary font-semibold text-[13px] hover:bg-primary/90 disabled:opacity-50"
              >
                {busy ? <Loader2 size={14} className="animate-spin" /> : <Plug size={14} />}
                Connect Cal.com
              </button>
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
