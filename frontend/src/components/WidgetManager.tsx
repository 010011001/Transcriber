import { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Globe, Copy, Check, Plus, Trash2, RefreshCw, Loader2, AlertTriangle, X,
} from 'lucide-react';
import { useToast } from '../contexts/ToastContext';
import { SaaSCard } from './index';
import { widgetApi } from '../lib/widget';
import { RATES } from '../lib/plans';
import { assistantApi } from '../lib/assistant';
import type { WidgetConfig, WidgetDailyStat } from '../types/widget';
import type { Profile } from '../types/assistant';

/**
 * Website assistant (embeddable widget) management.
 *
 * Lives on the Integration page, beside API keys and webhooks — that is where
 * people instinctively look for "put this on my website", and it is where the
 * other embed/credential surfaces already are. It first lived under the Voice
 * profile editor, which was wrong: you had to already know the feature existed
 * to find it.
 *
 * Because the Integration page is not scoped to a profile, this component picks
 * its own: the account's active voice profile, with a selector when there is
 * more than one.
 */
export default function WidgetManager() {
  const { showError, showSuccess } = useToast();
  const navigate = useNavigate();

  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [profileId, setProfileId] = useState<string | null>(null);
  const [widget, setWidget] = useState<WidgetConfig | null>(null);
  const [stats, setStats] = useState<WidgetDailyStat[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [domainDraft, setDomainDraft] = useState('');

  // Resolve which voice profile we're managing before anything else.
  useEffect(() => {
    let cancelled = false;
    assistantApi.listProfiles()
      .then((all) => {
        if (cancelled) return;
        const voice = all.filter((p) => p.mode === 'voice');
        setProfiles(voice);
        const active = voice.find((p) => p.is_active) || voice[0];
        setProfileId(active ? active.id : null);
        if (!active) setLoading(false);
      })
      .catch(() => { if (!cancelled) { setProfiles([]); setLoading(false); } });
    return () => { cancelled = true; };
  }, []);

  const load = useCallback(async () => {
    if (!profileId) return;
    setLoading(true);
    try {
      const all = await widgetApi.listWidgets();
      const mine = all.find((w) => w.profile_id === profileId) || null;
      setWidget(mine);
      setStats(mine ? await widgetApi.getStats(mine.id).catch(() => []) : []);
    } catch {
      setWidget(null);
    } finally {
      setLoading(false);
    }
  }, [profileId]);

  useEffect(() => { load(); }, [load]);

  async function patch(body: Parameters<typeof widgetApi.updateWidget>[1]) {
    if (!widget) return;
    setBusy(true);
    try {
      setWidget(await widgetApi.updateWidget(widget.id, body));
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not save that change.');
    } finally {
      setBusy(false);
    }
  }

  async function handleCreate() {
    if (!profileId) return;
    setBusy(true);
    try {
      setWidget(await widgetApi.createWidget(profileId));
      showSuccess('Website assistant created. Add your website below to switch it on.');
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not create the website assistant.');
    } finally {
      setBusy(false);
    }
  }

  function copySnippet() {
    if (!widget) return;
    navigator.clipboard.writeText(widgetApi.buildSnippet(widget.public_key)).then(
      () => { setCopied(true); setTimeout(() => setCopied(false), 2000); },
      () => showError('Could not copy — select the snippet and copy it manually.')
    );
  }

  function addDomain() {
    const value = domainDraft.trim();
    if (!value || !widget) return;
    if (widget.allowed_origins.length >= 20) {
      showError('That is the maximum number of websites.');
      return;
    }
    patch({ allowed_origins: [...widget.allowed_origins, value] });
    setDomainDraft('');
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

  // ── No voice profile to publish ───────────────────────────────────
  // The widget IS a voice profile published, so without one there is nothing
  // to put on a website. Send them to make one rather than showing a dead card.
  if (!profileId) {
    return (
      <SaaSCard className="p-5">
        <Header />
        <p className="text-[13px] text-on-surface-variant mt-2 leading-relaxed">
          Put your assistant on your own website so visitors can get answers
          without signing in to SoundInked. You'll need a Voice profile first —
          that's the persona and knowledge it answers from.
        </p>
        <button
          onClick={() => navigate('/assistant')}
          className="mt-4 inline-flex items-center gap-2 px-4 py-2 rounded-full bg-primary text-on-primary font-semibold text-[13px] hover:bg-primary/90 transition-colors"
        >
          <Plus size={14} /> Create a Voice profile
        </button>
      </SaaSCard>
    );
  }

  const selector = profiles.length > 1 && (
    <div className="mt-3">
      <Label>Which assistant</Label>
      <select
        value={profileId}
        onChange={(e) => setProfileId(e.target.value)}
        className="mt-1 w-full px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
      >
        {profiles.map((p) => (
          <option key={p.id} value={p.id}>{p.name}{p.is_active ? ' ★' : ''}</option>
        ))}
      </select>
    </div>
  );

  // ── Not created yet ───────────────────────────────────────────────
  if (!widget) {
    return (
      <SaaSCard className="p-5">
        <Header />
        <p className="text-[13px] text-on-surface-variant mt-2 leading-relaxed">
          Put this assistant on your own website so your visitors can get answers
          without signing in to SoundInked. They chat by text; it answers from
          the profile's knowledge.
        </p>
        <p className="text-[12px] text-on-surface-variant mt-2">
          Each conversation costs 1 credit, charged on the first reply — an opened
          but unused chat costs nothing.
        </p>
        {selector}
        <button
          onClick={handleCreate}
          disabled={busy}
          className="mt-4 inline-flex items-center gap-2 px-4 py-2 rounded-full bg-primary text-on-primary font-semibold text-[13px] hover:bg-primary/90 disabled:opacity-50 transition-colors"
        >
          {busy ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
          Create website assistant
        </button>
      </SaaSCard>
    );
  }

  const noDomains = widget.allowed_origins.length === 0;
  const totals = stats.reduce(
    (acc, s) => ({
      conversations: acc.conversations + (s.conversations || 0),
      messages: acc.messages + (s.messages || 0),
      unanswered: acc.unanswered + (s.unanswered || 0),
    }),
    { conversations: 0, messages: 0, unanswered: 0 }
  );

  return (
    <SaaSCard className="p-5 space-y-5">
      <div className="flex items-start justify-between gap-3">
        <Header />
        <label className="flex items-center gap-2 cursor-pointer shrink-0">
          <input
            type="checkbox"
            className="sr-only peer"
            checked={widget.enabled}
            onChange={(e) => patch({ enabled: e.target.checked })}
          />
          <div className="relative w-11 h-6 bg-surface-container-highest rounded-full peer peer-checked:bg-primary after:content-[''] after:absolute after:top-[2px] after:start-[2px] after:bg-white after:border after:border-gray-300 after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:after:translate-x-full" />
          <span className="text-[12px] font-semibold text-on-surface">
            {widget.enabled ? 'Live' : 'Off'}
          </span>
        </label>
      </div>

      {selector}

      {noDomains && (
        <div className="flex gap-2 p-3 rounded-lg bg-amber-500/10 border border-amber-500/30">
          <AlertTriangle size={16} className="text-amber-600 shrink-0 mt-0.5" />
          <p className="text-[12px] text-on-surface leading-relaxed">
            <strong>Not working yet.</strong> Add your website below. Until you do,
            the assistant refuses every request — that's what stops someone else
            pasting your snippet on their site and spending your credits.
          </p>
        </div>
      )}

      {/* Snippet */}
      <div>
        <Label>Paste this into your website</Label>
        <div className="mt-1 flex gap-2">
          <code className="flex-1 px-3 py-2 text-[11px] font-mono bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface overflow-x-auto whitespace-nowrap">
            {widgetApi.buildSnippet(widget.public_key)}
          </code>
          <button
            onClick={copySnippet}
            className="px-3 rounded-lg bg-primary/10 text-primary hover:bg-primary/20 border border-primary/20 shrink-0"
            aria-label="Copy snippet"
          >
            {copied ? <Check size={15} /> : <Copy size={15} />}
          </button>
        </div>
        <p className="text-[11px] text-on-surface-variant mt-1">
          Put it just before <code>&lt;/body&gt;</code>. Anywhere in the page works.
        </p>
      </div>

      {/* Domains */}
      <div>
        <Label>Websites allowed to use it</Label>
        <div className="mt-1 flex flex-wrap gap-1.5">
          {widget.allowed_origins.map((origin) => (
            <span
              key={origin}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-surface-container-highest border border-outline/20 text-[12px] text-on-surface"
            >
              {origin}
              <button
                onClick={() =>
                  patch({ allowed_origins: widget.allowed_origins.filter((o) => o !== origin) })
                }
                className="text-on-surface-variant hover:text-red-500"
                aria-label={`Remove ${origin}`}
              >
                <X size={12} />
              </button>
            </span>
          ))}
        </div>
        <div className="mt-2 flex gap-2">
          <input
            type="text"
            value={domainDraft}
            onChange={(e) => setDomainDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addDomain(); } }}
            placeholder="yourbusiness.com"
            className="flex-1 px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
          />
          <button
            onClick={addDomain}
            disabled={busy || !domainDraft.trim()}
            className="px-4 rounded-lg bg-primary/10 text-primary hover:bg-primary/20 border border-primary/20 text-[13px] font-semibold disabled:opacity-40"
          >
            Add
          </button>
        </div>
      </div>

      {/* Daily cap */}
      <div>
        <Label>Daily limit</Label>
        <div className="mt-1 flex items-center gap-2">
          <input
            type="number"
            min={1}
            max={100000}
            defaultValue={widget.daily_conversation_cap}
            onBlur={(e) => {
              const v = parseInt(e.target.value, 10);
              if (v > 0 && v !== widget.daily_conversation_cap) {
                patch({ daily_conversation_cap: v });
              }
            }}
            className="w-28 px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
          />
          <span className="text-[12px] text-on-surface-variant">
            conversations per day ({widget.daily_conversation_cap} credits max)
          </span>
        </div>
      </div>

      {/* How visitors may talk to it */}
      <div>
        <span className="text-[13px] font-semibold text-on-surface">How visitors talk to it</span>
        <div className="mt-2 grid grid-cols-3 gap-2">
          {([
            ['chat', 'Type only', 'A text box, no microphone.'],
            ['voice', 'Talk only', 'Opens straight into a call.'],
            ['both', 'Let them choose', 'Asks once, then sticks.'],
          ] as const).map(([value, label, hint]) => (
            <button
              key={value}
              type="button"
              onClick={() => patch({ mode: value })}
              className={`px-3 py-2.5 rounded-lg text-left border transition-colors ${
                widget.mode === value
                  ? 'bg-primary/10 border-primary/40 text-primary'
                  : 'bg-surface-container-highest border-outline/20 text-on-surface-variant hover:border-primary/30'
              }`}
            >
              <span className="block text-[12px] font-semibold">{label}</span>
              <span className="block text-[10px] leading-snug mt-0.5 opacity-80">{hint}</span>
            </button>
          ))}
        </div>
        <p className="text-[11px] text-on-surface-variant leading-relaxed mt-2">
          Speaking costs {RATES.voiceCreditsPerBlock} credits per{' '}
          {RATES.voiceBlockMinutes} minutes — far more than the 1 credit a whole text
          chat costs — so it gets its own daily limit below. If a visitor's microphone
          is blocked or missing, they always get the text box back rather than being
          left with no way to reach you.
        </p>

        {widget.mode !== 'chat' && (
          <div className="mt-3 ml-14 flex items-center gap-2">
            <input
              type="number"
              min={0}
              max={100000}
              defaultValue={widget.voice_daily_cap}
              onBlur={(e) => {
                const v = parseInt(e.target.value, 10);
                if (v >= 0 && v !== widget.voice_daily_cap) patch({ voice_daily_cap: v });
              }}
              className="w-24 px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
            <span className="text-[12px] text-on-surface-variant">
              spoken conversations per day
            </span>
          </div>
        )}
      </div>

      {/* Storage */}
      <label className="flex items-start gap-3 cursor-pointer">
        <input
          type="checkbox"
          className="sr-only peer"
          checked={widget.store_conversations}
          onChange={(e) => patch({ store_conversations: e.target.checked })}
        />
        <div className="relative w-11 h-6 bg-surface-container-highest rounded-full peer peer-checked:bg-primary after:content-[''] after:absolute after:top-[2px] after:start-[2px] after:bg-white after:border after:border-gray-300 after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:after:translate-x-full shrink-0 mt-0.5" />
        <div>
          <span className="text-[13px] font-semibold text-on-surface">Save conversations</span>
          <p className="text-[11px] text-on-surface-variant leading-relaxed">
            Off by default — conversations are never stored, and the widget tells
            visitors so. Turn this on to keep them in your Transcripts. Your
            visitors' messages are your responsibility, so check what your
            country requires you to disclose before switching it on.
          </p>
        </div>
      </label>

      {/* Stats */}
      {stats.length > 0 && (
        <div>
          <Label>Last 30 days</Label>
          <div className="mt-1 grid grid-cols-3 gap-2">
            <Stat label="Conversations" value={totals.conversations} />
            <Stat label="Messages" value={totals.messages} />
            <Stat
              label="Couldn't answer"
              value={totals.unanswered}
              hint="Worth adding to your knowledge"
            />
          </div>
        </div>
      )}

      {/* Danger row */}
      <div className="flex items-center gap-2 pt-1 border-t border-outline/10">
        <button
          onClick={async () => {
            if (!confirm('Issue a new key? Your current snippet stops working immediately and you must paste the new one into your website.')) return;
            setBusy(true);
            try {
              setWidget(await widgetApi.rotateKey(widget.id));
              showSuccess('New key issued — paste the new snippet into your site.');
            } catch {
              showError('Could not issue a new key.');
            } finally {
              setBusy(false);
            }
          }}
          disabled={busy}
          className="mt-3 inline-flex items-center gap-1.5 text-[12px] font-semibold text-on-surface-variant hover:text-primary disabled:opacity-40"
        >
          <RefreshCw size={13} /> New key
        </button>
        <div className="flex-1" />
        <button
          onClick={async () => {
            if (!confirm('Delete this website assistant? The snippet on your site will stop working.')) return;
            setBusy(true);
            try {
              await widgetApi.deleteWidget(widget.id);
              setWidget(null);
              setStats([]);
            } catch {
              showError('Could not delete it.');
            } finally {
              setBusy(false);
            }
          }}
          disabled={busy}
          className="mt-3 inline-flex items-center gap-1.5 text-[12px] font-semibold text-red-500 hover:text-red-600 disabled:opacity-40"
        >
          <Trash2 size={13} /> Delete
        </button>
      </div>
    </SaaSCard>
  );
}

function Header() {
  return (
    <div className="flex items-center gap-2">
      <Globe size={16} className="text-primary" />
      <h3 className="text-[14px] font-bold text-on-surface">Website assistant</h3>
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

function Stat({ label, value, hint }: { label: string; value: number; hint?: string }) {
  return (
    <div className="p-3 rounded-lg bg-surface-container-highest border border-outline/10">
      <div className="text-[18px] font-bold text-on-surface">{value}</div>
      <div className="text-[11px] text-on-surface-variant">{label}</div>
      {hint && <div className="text-[10px] text-on-surface-variant/70 mt-0.5">{hint}</div>}
    </div>
  );
}
