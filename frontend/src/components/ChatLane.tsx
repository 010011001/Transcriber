import { useState, useRef, useEffect, useCallback } from 'react';
import { Send, Loader2, Square, RotateCcw } from 'lucide-react';
import { api } from '../lib/api';

interface Turn { role: 'user' | 'assistant'; text: string; sources?: {id:string;title:string}[] }

/**
 * The Chat tab on Chat Assistant — the same assistant, typed instead of spoken.
 *
 * A real, billed conversation rather than a free trial run: it is the same work
 * as the Voice tab and produces the same transcript. Charged once, on the first
 * assistant reply, so opening the tab and typing nothing is free.
 */
export default function ChatLane({ profileId,onUsageChange,newChatBlocked=false }: { profileId: string | null; onUsageChange?:()=>void; newChatBlocked?:boolean }) {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState('');
  const [starting, setStarting] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [rate, setRate] = useState(1);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [turns, sending]);

  const start = useCallback(async () => {
    setStarting(true);
    setError('');
    try {
      const { data } = await api.post('/api/chat/sessions', { profile_id: profileId });
      setSessionId(data.session_id);
      setRate(data.credits_per_conversation ?? 1);
      setTurns([{ role: 'assistant', text: data.greeting }]);
    } catch (e: any) {
      setError(e?.response?.data?.detail?.message || 'Could not start the chat.');
    } finally {
      setStarting(false);
    }
  }, [profileId]);

  async function send() {
    const text = draft.trim();
    if (!text || sending || !sessionId) return;
    setError('');
    setDraft('');
    setTurns((prev) => [...prev, { role: 'user', text }]);
    setSending(true);
    try {
      const { data } = await api.post(`/api/chat/sessions/${sessionId}/turn`, { message: text });
      setTurns((prev) => [...prev, { role: 'assistant', text: data.reply, sources: data.sources }]);
      onUsageChange?.();
    } catch (e: any) {
      setError(e?.response?.data?.detail?.message || 'Could not get a reply. Try again.');
    } finally {
      setSending(false);
    }
  }

  async function end() {
    if (!sessionId) return;
    const id = sessionId;
    setSessionId(null);
    setTurns([]);
    setError('');
    // Best-effort: an unended chat is swept after the idle window, so a failure
    // here loses nothing but the immediate transcript.
    try { await api.post(`/api/chat/sessions/${id}/end`); } catch { /* swept later */ }
  }

  // ── Idle ────────────────────────────────────────────────────────────
  if (!sessionId) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center text-center gap-4 py-10">
        <p className="text-[13px] text-on-surface-variant max-w-sm">
          Ask questions using your instructions, CV and searchable documents.
        </p>
        <button
          onClick={start}
          disabled={starting||newChatBlocked}
          className="inline-flex items-center gap-2 px-6 py-3 rounded-full bg-primary text-on-primary font-semibold text-[14px] hover:bg-primary/90 disabled:opacity-50 transition-colors"
        >
          {starting ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}
          Start chat
        </button>
        <p className="text-[11px] text-on-surface-variant">
          {rate} credit per conversation, charged on the first reply.
        </p>
        {newChatBlocked&&<p className="text-sm text-error">Your monthly private chat allowance is used up. It resets on the first of the next UTC month; you can also upgrade your plan.</p>}
        {error && <p className="text-[12px] text-red-500">{error}</p>}
      </div>
    );
  }

  // ── Active ──────────────────────────────────────────────────────────
  return (
    <>
      <div ref={scrollRef} className="flex-1 overflow-y-auto space-y-3 mb-4 min-h-[200px]">
        {turns.map((t, i) => (
          <div key={i} className={`flex ${t.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            <div
              className={`max-w-[80%] px-3 py-2 rounded-2xl text-[14px] leading-relaxed whitespace-pre-wrap ${
                t.role === 'user'
                  ? 'bg-primary text-on-primary rounded-br-sm'
                  : 'bg-surface-container text-on-surface rounded-bl-sm border border-outline/10'
              }`}
            >
              {t.text}{!!t.sources?.length && <p className="mt-2 text-xs opacity-75">Reference sources: {t.sources.map(s=>s.title).join(', ')}</p>}
            </div>
          </div>
        ))}
        {sending && (
          <div className="flex justify-start">
            <div role="status" className="flex items-center gap-2 px-3 py-2 rounded-2xl bg-surface-container border border-outline/10">
              <Loader2 size={14} className="animate-spin text-on-surface-variant" />
              <span className="text-xs text-on-surface-variant">Generating reply…</span>
            </div>
          </div>
        )}
      </div>

      {error && <p className="text-[12px] text-red-500 mb-2 text-center">{error}</p>}

      <div className="flex gap-2 pb-2">
        <input
          type="text"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); send(); } }}
          placeholder="Type your message…"
          disabled={sending}
          className="flex-1 px-3 py-2.5 text-[14px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20 disabled:opacity-60"
        />
        <button
          onClick={send}
          disabled={sending || !draft.trim()}
          className="px-4 rounded-lg bg-primary text-on-primary disabled:opacity-40"
          aria-label="Send"
        >
          <Send size={16} />
        </button>
      </div>

      <div className="flex items-center justify-center gap-4 pb-4">
        <button
          onClick={end}
          className="inline-flex items-center gap-1.5 text-[12px] font-semibold text-on-surface-variant hover:text-red-500"
        >
          <Square size={12} /> End &amp; save to Transcripts
        </button>
        <button
          onClick={() => { end().then(start); }}
          disabled={newChatBlocked||sending}
          className="inline-flex items-center gap-1.5 text-[12px] font-semibold text-on-surface-variant hover:text-primary"
        >
          <RotateCcw size={12} /> New chat
        </button>
      </div>
    </>
  );
}
