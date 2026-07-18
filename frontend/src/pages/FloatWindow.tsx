import { useEffect, useRef, useState } from 'react';
import { Lock, Droplet } from 'lucide-react';
import { useFollowLatest } from '../hooks/useFollowLatest';

interface Suggestion {
  id: number;
  category: 'suggested_answer' | 'listen_for' | 'objection' | 'talking_point';
  text: string;
  timestamp: number;
}

// Live Translator: one translated segment (mirrors the main page's shape).
interface Translation {
  id: number;
  sourceText: string;
  translatedText: string;
  sourceLang: string;
  targetLang: string;
  timestamp: number;
}

interface State {
  status: string;
  segments: { text: string; id: string; start: number }[];
  elapsed: number;
  creditInfo: any;
  aiMode?: string;
  aiProfile?: string | null;
  suggestions?: Suggestion[];
  translations?: Translation[];
}

export default function FloatWindow() {
  const [state, setState] = useState<State>({
    status: 'idle',
    segments: [],
    elapsed: 0,
    creditInfo: null,
  });

  const transcriptRef = useRef<HTMLDivElement>(null);
  const suggestionsRef = useRef<HTMLDivElement>(null);
  const waveformBars = Array.from({ length: 12 }, (_, i) => i);
  const [isCompact, setIsCompact] = useState(window.innerWidth < 420);

  // Background opacity — user-adjustable (0.2–1.0), persisted. Applied to the
  // dark surfaces so the overlay can be dimmed/lightened. NOTE: a browser
  // window is opaque to the desktop, so lower values reveal the browser's own
  // backdrop (not whatever is behind the window) — it dims the panel, it does
  // not make the window see-through.
  const [bgOpacity, setBgOpacity] = useState(() => {
    const saved = parseFloat(localStorage.getItem('si_float_bg_opacity') || '1');
    return isNaN(saved) ? 1 : Math.min(1, Math.max(0.2, saved));
  });
  const [showOpacity, setShowOpacity] = useState(false);
  useEffect(() => {
    localStorage.setItem('si_float_bg_opacity', String(bgOpacity));
  }, [bgOpacity]);
  // Dark surface at the current opacity — ONLY the background dims with the
  // slider. Text never uses bgOpacity; instead it stays fully opaque and wears
  // a tight dark shadow (crispText) so it reads sharply over the dimmed panel
  // AND over whatever backdrop shows through at low opacity (caption style).
  const surface = (r: number, g: number, b: number) => `rgba(${r},${g},${b},${bgOpacity})`;
  const crispText = { textShadow: '0 1px 3px rgba(0,0,0,0.95), 0 0 2px rgba(0,0,0,0.85)' } as const;

  useEffect(() => {
    const handleResize = () => {
      if (state.aiMode && state.aiMode !== 'off' && window.innerWidth < 500) {
        try {
          window.resizeTo(500, window.outerHeight);
        } catch (e) {
          // Ignored if browser blocks programmatic resize
        }
      }
      setIsCompact(window.innerWidth < 420);
    };
    
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, [state.aiMode]);

  useEffect(() => {
    const channel = new BroadcastChannel('si_live_session');
    
    channel.onmessage = (event) => {
      if (event.data.type === 'STATE_UPDATE') {
        setState(event.data.state);
      }
    };

    return () => {
      channel.close();
    };
  }, []);

  // Follow-latest: pinned to the newest content, free scroll to read history,
  // snap back after 10s of no scroll activity (same behavior as the main page).
  useFollowLatest(transcriptRef, state.segments);
  useFollowLatest(
    suggestionsRef,
    (state.suggestions?.length ?? 0) + (state.translations?.length ?? 0),
  );

  const handleExit = (save: boolean) => {
    const channel = new BroadcastChannel('si_live_session');
    channel.postMessage({ type: 'FLOAT_EXIT', save });
    channel.close();
    window.close();
  };

  const formatTime = (seconds: number) => {
    const m = Math.floor(seconds / 60).toString().padStart(2, '0');
    const s = Math.floor(seconds % 60).toString().padStart(2, '0');
    return `${m}:${s}`;
  };

  // Rolling transcript window — enough lines to fill a tall float window;
  // the scroll area + follow-latest keep the newest in view when it overflows.
  const displaySegments = state.segments.slice(-60).map((seg, idx, arr) => ({
    text: seg.text,
    start: seg.start || 0,
    isNewest: idx === arr.length - 1,
    id: seg.id || `seg-${idx}`,
  }));

  return (
    // Full-viewport dark background — panel fills the entire window
    <div
      className="w-screen h-screen flex flex-col overflow-hidden"
      style={{ background: surface(13, 13, 16) }}
    >
      {/* Panel fills the whole viewport with no centering wrapper */}
      <div
        className="flex flex-col flex-1 overflow-hidden"
        style={{ border: '1px solid rgba(167,139,250,0.2)' }}
      >
        {/* ── TOP ROW: REC dot + waveform + timer ── fixed height */}
        <div className="flex items-center justify-between px-4 py-3 border-b shrink-0"
             style={{ borderColor: 'rgba(167,139,250,0.12)', background: surface(26, 26, 30) }}>
          <span className="flex items-center gap-1.5">
            <span className={`w-2 h-2 rounded-full shrink-0 ${state.status === 'complete' ? 'bg-green-500' : 'bg-red-500 animate-pulse'}`} />
            <span className={`text-[10px] font-semibold tracking-widest uppercase ${state.status === 'complete' ? 'text-green-500' : state.status === 'stopping' ? 'text-yellow-400' : 'text-red-500'}`}>
              {state.status === 'complete' ? 'Complete' : state.status === 'stopping' ? 'Saving...' : 'REC'}
            </span>
          </span>

          {/* Right cluster: waveform + timer (non-interactive) + opacity control */}
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-4 pointer-events-none">
              <div className="flex items-center gap-[2px] h-5">
                {waveformBars.map((i) => (
                  <div
                    key={i}
                    className="w-[2px] rounded-full bg-[#a78bfa]"
                    style={{
                      height: state.status === 'recording' ? `${40 + Math.sin(i * 0.8) * 40}%` : '30%',
                      // Delay inside the shorthand — a separate animationDelay
                      // triggers React's conflicting-style warning per rerender.
                      animation: state.status === 'recording'
                        ? `waveform ${0.8 + (i % 5) * 0.15}s ease-in-out ${i * 0.04}s infinite alternate`
                        : 'none',
                    }}
                  />
                ))}
              </div>
              <span className="text-[15px] font-mono font-semibold text-white tabular-nums" style={crispText}>
                {formatTime(state.elapsed)}
              </span>
              {state.aiMode && state.aiMode !== 'off' && (
                <div className="flex items-center gap-1.5 px-2 py-0.5 bg-[#a78bfa]/10 rounded-md ml-1">
                  <Lock size={10} className="text-[#a78bfa]" />
                  <span className="text-[9px] font-semibold text-[#a78bfa] uppercase tracking-wider">
                    {state.aiMode}
                  </span>
                </div>
              )}
            </div>

            {/* Background-opacity control (popover slider) */}
            <div className="relative">
              <button
                onClick={() => setShowOpacity(v => !v)}
                title="Background opacity"
                className="p-1.5 rounded-md transition-colors hover:bg-white/5"
              >
                <Droplet size={14} className="text-[#a78bfa]" />
              </button>
              {showOpacity && (
                <div
                  className="absolute right-0 top-full mt-1 z-50 flex items-center gap-2 px-3 py-2 rounded-lg"
                  style={{ background: '#1a1a1e', border: '1px solid rgba(167,139,250,0.25)' }}
                >
                  <span className="text-[9px] text-white/50 uppercase tracking-wider">Opacity</span>
                  <input
                    type="range"
                    min={0.2}
                    max={1}
                    step={0.05}
                    value={bgOpacity}
                    onChange={e => setBgOpacity(parseFloat(e.target.value))}
                    className="w-24 accent-[#a78bfa] cursor-pointer"
                  />
                  <span className="text-[10px] text-white/70 font-mono w-8 text-right">
                    {Math.round(bgOpacity * 100)}%
                  </span>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* ── MIDDLE SPLIT PANE ── */}
        <div className={`flex flex-1 overflow-hidden ${state.aiMode && state.aiMode !== 'off' && !isCompact ? 'flex-row' : 'flex-col'}`}>
          <div className={`flex flex-col overflow-hidden ${state.aiMode && state.aiMode !== 'off' && !isCompact ? 'flex-[1.3] border-r border-[rgba(167,139,250,0.12)]' : 'flex-1'}`}>
            {/* ── TRANSCRIPT AREA: flex-1, scrollable, auto-scrolls to bottom ── */}
            <div
              ref={transcriptRef}
              className="flex-1 overflow-y-auto px-4 py-3 hide-scrollbar flex flex-col"
              style={{ background: surface(17, 17, 20) }}
            >
              {displaySegments.length === 0 ? (
                <span className="text-[13px] text-white/60 italic mt-auto" style={crispText}>
                  Listening…
                </span>
              ) : (
                // Bottom-anchored (mt-auto): the newest line sits at the bottom
                // edge and lines fill UPWARD — no dead whitespace below at any
                // user-chosen window size. Once it overflows the pane, the
                // scroll area + follow-latest keep the newest line in view.
                <div className="flex flex-col gap-2 mt-auto">
                  {displaySegments.map((s, idx) => (
                    <div key={s.id + idx} className="flex items-start gap-3 w-full">
                      <span
                        className="font-mono text-[11px] shrink-0 min-w-fit mt-0.5"
                        style={{ color: '#b7b7c2', ...crispText }}
                      >
                        {formatTime(s.start)}
                      </span>
                      <span
                        className="text-[13px] leading-relaxed whitespace-pre-wrap break-words select-none flex-1 font-medium"
                        style={{ color: s.isNewest ? '#c4b5fd' : '#ffffff', ...crispText }}
                      >
                        {s.text}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* ── RIGHT PANE: AI Assistant ── */}
          {state.aiMode && state.aiMode !== 'off' && !isCompact && (
            <div className="flex-1 flex flex-col overflow-hidden" style={{ background: surface(13, 13, 16) }}>
              {/* Right pane header — translator mode shows translations, all
                  other coach modes show suggestions */}
              <div className="px-3 py-2 border-b shrink-0" style={{ borderColor: 'rgba(167,139,250,0.12)', background: surface(26, 26, 30) }}>
                <p className="text-[10px] font-semibold text-[#a78bfa] uppercase tracking-wider">
                  {state.aiMode === 'translator' ? 'Live Translation' : 'AI Suggestions'}
                </p>
              </div>
              {state.aiMode === 'translator' ? (
                <div ref={suggestionsRef} className="flex-1 overflow-y-auto p-3 space-y-2 hide-scrollbar">
                  {(!state.translations || state.translations.length === 0) ? (
                    <div className="flex items-center justify-center h-full">
                      <p className="text-[10px] text-white/60 text-center leading-relaxed" style={crispText}>
                        Translating live…<br />
                        <span className="opacity-60">Translated speech will appear here</span>
                      </p>
                    </div>
                  ) : (
                    state.translations.map((t) => (
                      <div
                        key={t.id}
                        className="p-2.5 rounded-lg"
                        style={{
                          background: 'rgba(167,139,250,0.05)',
                          border: '1px solid rgba(167,139,250,0.2)',
                        }}
                      >
                        <p className="text-[9px] leading-snug mb-1 italic" style={{ color: '#c2c2cc', ...crispText }}>{t.sourceText}</p>
                        <p className="text-[11px] leading-relaxed" style={{ color: '#ffffff', ...crispText }}>{t.translatedText}</p>
                      </div>
                    ))
                  )}
                </div>
              ) : (
              <div ref={suggestionsRef} className="flex-1 overflow-y-auto p-3 space-y-2 hide-scrollbar">
                {(!state.suggestions || state.suggestions.length === 0) ? (
                  <div className="flex items-center justify-center h-full">
                    <p className="text-[10px] text-white/60 text-center leading-relaxed" style={crispText}>
                      Listening for {state.aiMode === 'interview' ? 'questions' : state.aiMode === 'discovery' ? 'conversation cues' : 'objections'}…
                    </p>
                  </div>
                ) : (
                  state.suggestions.map((s) => {
                    const isPurple = s.category === 'suggested_answer' || s.category === 'talking_point';
                    return (
                      <div
                        key={s.id}
                        className="p-2.5 rounded-lg"
                        style={{
                          background: isPurple ? 'rgba(167,139,250,0.05)' : 'rgba(93,202,165,0.05)',
                          border: `1px solid ${isPurple ? 'rgba(167,139,250,0.2)' : 'rgba(93,202,165,0.2)'}`,
                        }}
                      >
                        <p className="text-[9px] font-semibold mb-1 uppercase tracking-wider" style={{ color: isPurple ? '#a78bfa' : '#5DCAA5' }}>
                          {s.category === 'suggested_answer' ? 'Suggested Answer' :
                           s.category === 'objection' ? 'Objection' :
                           s.category === 'talking_point' ? 'Talking Point' : 'Listen For'}
                        </p>
                        <p className="text-[10.5px] leading-relaxed" style={{ color: '#ffffff', ...crispText }}>{s.text}</p>
                      </div>
                    );
                  })
                )}
              </div>
              )}
            </div>
          )}
        </div>

        {/* ── FOOTER ROW: credits + buttons ── fixed height */}
        <div
          className="flex items-center justify-between px-4 py-3 shrink-0 border-t"
          style={{ borderColor: 'rgba(167,139,250,0.12)', background: surface(26, 26, 30) }}
        >
          <div className="text-[11px] text-white/60" style={crispText}>
            {state.creditInfo ? (
              <span>
                <span className="text-white font-medium">{state.creditInfo.creditsRemaining}</span> credits left
              </span>
            ) : (
              <span>Analyzing…</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => handleExit(false)}
              className="px-3 py-1.5 rounded-lg text-[12px] text-white font-medium transition-colors"
              style={{ border: '1px solid rgba(167,139,250,0.3)', background: 'transparent' }}
              onMouseEnter={e => (e.currentTarget.style.background = 'rgba(167,139,250,0.08)')}
              onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
            >
              Exit float
            </button>
            <button
              onClick={() => handleExit(true)}
              disabled={state.status === 'stopping' || state.status === 'complete'}
              className="flex items-center gap-1.5 text-[12px] px-3 py-1.5 rounded-lg bg-red-500 text-white hover:bg-red-600 transition-colors disabled:opacity-50"
            >
              <span className="w-2 h-2 rounded-sm bg-white inline-block shrink-0" />
              {state.status === 'complete' ? 'Saved' : state.status === 'stopping' ? 'Saving...' : 'Stop & Save'}
            </button>
          </div>
        </div>
      </div>

      <style>{`
        html, body { margin: 0; padding: 0; overflow: hidden; height: 100%; background: transparent; }
        @keyframes waveform {
          from { transform: scaleY(0.3); }
          to   { transform: scaleY(1); }
        }
        .hide-scrollbar {
          -ms-overflow-style: none;
          scrollbar-width: none;
        }
        .hide-scrollbar::-webkit-scrollbar {
          display: none;
        }
      `}</style>
    </div>
  );
}
