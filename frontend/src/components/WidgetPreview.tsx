import { useState, useRef, useEffect } from 'react';
import { MessageSquare, Send, Loader2, RotateCcw } from 'lucide-react';
import { widgetApi } from '../lib/widget';
import type { PreviewTurn } from '../lib/widget';

/**
 * "Try it here" — the assistant, inside the dashboard, before the snippet goes
 * on a real site.
 *
 * Exists because there was previously no way to hear your assistant without
 * publishing it first: you had to paste a snippet onto a live website to find
 * out whether the persona was any good. Getting the knowledge right is
 * iterative, and iterating against your own customers is a bad plan.
 *
 * Deliberately styled like the real widget so what you see here is what your
 * visitors get — same persona, same chat framing, same tools.
 */
export default function WidgetPreview({ widgetId, greeting }: { widgetId: string; greeting?: string }) {
  const opener = greeting || 'Hi! How can I help you today?';
  const [turns, setTurns] = useState<PreviewTurn[]>([{ role: 'assistant', text: opener }]);
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [turns, sending]);

  async function send() {
    const text = draft.trim();
    if (!text || sending) return;
    setError('');
    setDraft('');
    const next: PreviewTurn[] = [...turns, { role: 'user', text }];
    setTurns(next);
    setSending(true);
    try {
      // History goes with the request — a preview needs no server session.
      const { reply } = await widgetApi.previewTurn(widgetId, text, next.slice(0, -1));
      setTurns([...next, { role: 'assistant', text: reply }]);
    } catch (e: any) {
      setError(e?.response?.data?.detail?.message || 'Could not get a reply. Try again.');
      setTurns(next);
    } finally {
      setSending(false);
    }
  }

  return (
    <div>
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] font-bold text-on-surface-variant uppercase tracking-widest">
          Try it
        </span>
        <button
          onClick={() => { setTurns([{ role: 'assistant', text: opener }]); setError(''); }}
          className="inline-flex items-center gap-1 text-[11px] font-semibold text-on-surface-variant hover:text-primary"
        >
          <RotateCcw size={11} /> Start over
        </button>
      </div>

      <div className="mt-1 rounded-xl border border-outline/20 overflow-hidden bg-surface-container-lowest">
        <div className="px-3 py-2 bg-primary/10 border-b border-outline/10 flex items-center gap-2">
          <MessageSquare size={13} className="text-primary" />
          <span className="text-[12px] font-semibold text-on-surface">Preview</span>
          <span className="text-[10px] text-on-surface-variant ml-auto">
            Free · doesn't touch your daily limit
          </span>
        </div>

        <div ref={scrollRef} className="p-3 space-y-2 max-h-64 overflow-y-auto">
          {turns.map((t, i) => (
            <div key={i} className={`flex ${t.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              <div
                className={`max-w-[85%] px-3 py-2 rounded-2xl text-[13px] leading-relaxed whitespace-pre-wrap ${
                  t.role === 'user'
                    ? 'bg-primary text-on-primary rounded-br-sm'
                    : 'bg-surface-container text-on-surface rounded-bl-sm border border-outline/10'
                }`}
              >
                {t.text}
              </div>
            </div>
          ))}
          {sending && (
            <div className="flex justify-start">
              <div className="px-3 py-2 rounded-2xl bg-surface-container border border-outline/10">
                <Loader2 size={13} className="animate-spin text-on-surface-variant" />
              </div>
            </div>
          )}
          {error && <p className="text-[11px] text-red-500 text-center">{error}</p>}
        </div>

        <div className="flex gap-2 p-2 border-t border-outline/10">
          <input
            type="text"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); send(); } }}
            placeholder="Ask it something a visitor would…"
            disabled={sending}
            className="flex-1 px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20 disabled:opacity-60"
          />
          <button
            onClick={send}
            disabled={sending || !draft.trim()}
            className="px-3 rounded-lg bg-primary text-on-primary disabled:opacity-40"
            aria-label="Send"
          >
            <Send size={14} />
          </button>
        </div>
      </div>

      <p className="text-[11px] text-on-surface-variant mt-1.5">
        Same persona, knowledge and actions your visitors get. If it answers badly
        here, fix the Voice profile before publishing.
      </p>
    </div>
  );
}
