import { useEffect, useRef, useState } from 'react';
import { useNavigate, useBlocker } from 'react-router-dom';
import { Mic, Save, X, Info, Brain, Lock } from 'lucide-react';
import { api } from '../lib/api';
import { assistantApi } from '../lib/assistant';
import { useLiveTranscription } from '../hooks/useLiveTranscription';
import { useFollowLatest } from '../hooks/useFollowLatest';
import { useToast } from '../contexts/ToastContext';
import { planGate } from '../lib/plans';
import { useAuth } from '../contexts/AuthContext';
import AppLayout from '../components/common/AppLayout';
import { StorageFullModal } from '../components/StorageFullModal';
import { useTranscriptionLock } from '../components/common/ActivityTracker';
import type { AssistantMode, Profile } from '../types/assistant';
import { LANGUAGES, AAI_LIVE_CODES } from '../lib/languages';
import LanguageSelect from '../components/common/LanguageSelect';

function formatTimestamp(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
}


export default function LiveTranscription() {
  const navigate = useNavigate();
  const {
    status,
    segments,
    elapsed,
    creditInfo,
    warnings,
    suggestions,
    translations,
    error,
    completedTaskId,
    preflight,
    localRecording,
    checkPreflight,
    start,
    stop,
    stopOrphaned,
  } = useLiveTranscription();

  // Live Coach (AI Assistant in this page) needs any paid plan (live_coach =
  // all paid tiers + trial). The whole page is gated below when the user lacks
  // live access, so the mode buttons no longer need their own lock. (Live USAGE
  // is full on Creator/Pro; Starter gets 5 preview sessions/week — the live WS
  // enforces that admission separately.)
  const { user } = useAuth();
  const canUseLive = user?.access_summary?.live_transcription ?? false;
  const liveGate = planGate('live_transcription', user?.subscription_tier);

  useTranscriptionLock(status === 'recording');

  const [saveLocally, setSaveLocally] = useState(false);
  const [floatMode, setFloatMode] = useState(false);
  const { showToast, showError } = useToast();
  
  const popupRef = useRef<Window | null>(null);
  const channelRef = useRef<BroadcastChannel | null>(null);
  const pollIntervalRef = useRef<number | null>(null);
  const activeSessionAiConfigRef = useRef<{ mode: AssistantMode; profileName: string | null }>({ mode: 'off', profileName: null });

  useEffect(() => {
    if (!channelRef.current) {
      channelRef.current = new BroadcastChannel('si_live_session');
      channelRef.current.onmessage = (event) => {
        if (event.data.type === 'FLOAT_EXIT') {
          if (pollIntervalRef.current) {
            window.clearInterval(pollIntervalRef.current);
            pollIntervalRef.current = null;
          }
          if (event.data.save) {
            stop();
          }
          setFloatMode(false);
          try { window.localStorage.setItem('si_float_mode', 'false'); } catch {}
        }
      };
    }

    if (floatMode) {
      // A closed channel throws synchronously (InvalidStateError) and would
      // crash the whole page mid-commit — recreate once and retry instead.
      const state = {
        status,
        segments,
        elapsed,
        creditInfo,
        suggestions,
        translations,
        aiMode: activeSessionAiConfigRef.current.mode,
        aiProfile: activeSessionAiConfigRef.current.profileName
      };
      try {
        channelRef.current.postMessage({ type: 'STATE_UPDATE', state });
      } catch {
        try {
          channelRef.current = new BroadcastChannel('si_live_session');
          channelRef.current.postMessage({ type: 'STATE_UPDATE', state });
        } catch {}
      }
    }
    // suggestions/translations MUST be deps — without them the float only
    // refreshed when the transcript happened to change at the same time.
  }, [floatMode, status, segments, elapsed, creditInfo, suggestions, translations, stop]);

  useEffect(() => {
    try { window.localStorage.setItem('si_float_mode', 'false'); } catch {}

    return () => {
      if (channelRef.current) {
        channelRef.current.close();
        // Null the ref so a remount (React 18 StrictMode double-mounts
        // effects in dev) recreates the channel instead of posting to the
        // closed one — that was crashing float mode with InvalidStateError.
        channelRef.current = null;
      }
      if (pollIntervalRef.current) {
        window.clearInterval(pollIntervalRef.current);
      }
      if (popupRef.current && !popupRef.current.closed) {
        try {
          window.localStorage.setItem('si_float_panel_pos', JSON.stringify({
            x: popupRef.current.screenX,
            y: popupRef.current.screenY
          }));
        } catch {}
      }
    };
  }, []);

  const [consentChecked, setConsentChecked] = useState(false);
  // AI Assistant (coach) state. assistantMode is the user's chosen mode
  // for this session; assistantProfiles is the full list returned by
  // /api/assistant/profiles; selectedProfileId is the profile we'll
  // forward to the server when starting the session (null if mode='off'
  // or no matching profile exists).
  const [assistantMode, setAssistantMode] = useState<AssistantMode>('off');
  // Live Translator (Feature 1) language selection. Defaults: hear English,
  // show Spanish — user changes both before starting.
  const [sourceLang, setSourceLang] = useState<string>('en');
  const [targetLang, setTargetLang] = useState<string>('es');
  // Plain transcript spoken language (AI mode 'off' only). Limited to the
  // AssemblyAI streaming languages — the server switches to the multilingual
  // model for non-English picks and ignores anything outside the set.
  const [transcriptLang, setTranscriptLang] = useState<string>('en');
  // Mobile-only view toggle when an AI mode is active: the transcript and the
  // AI/translation panel can't both fit side-by-side on a phone, so on mobile
  // we show one at a time via these tabs (desktop shows both columns).
  const [mobileTab, setMobileTab] = useState<'transcript' | 'ai'>('transcript');
  const [assistantProfiles, setAssistantProfiles] = useState<Profile[]>([]);
  const [selectedProfileId, setSelectedProfileId] = useState<string | null>(null);
  const transcriptEndRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const suggestionsRef = useRef<HTMLDivElement>(null);
  const hasCheckedRef = useRef(false);

  const [stoppingOrphan, setStoppingOrphan] = useState(false);

  // Run preflight check on mount
  useEffect(() => {
    if (!hasCheckedRef.current) {
      hasCheckedRef.current = true;
      checkPreflight();
    }
  }, [checkPreflight]);

  // User chose to discard/finalize a dropped session so they can start fresh.
  const handleStopOrphaned = async () => {
    setStoppingOrphan(true);
    const ok = await stopOrphaned();
    if (ok) {
      await checkPreflight();   // re-check; block should clear
    }
    setStoppingOrphan(false);
  };

  // Resume-after-refresh window: a session that dropped within the last
  // 2 minutes can be picked up where it left off (the server re-attaches to
  // the same session — no new credit, transcript replayed). Older drops only
  // offer "save & start new"; past the server grace (~4 min) the sweep
  // auto-saves and the banner disappears on the next preflight.
  const RESUME_OFFER_WINDOW_SEC = 120;
  const [resuming, setResuming] = useState(false);
  const canResume =
    !!preflight?.resumable_session_id &&
    typeof preflight.resumable_seconds_ago === 'number' &&
    preflight.resumable_seconds_ago <= RESUME_OFFER_WINDOW_SEC;

  const handleResume = async () => {
    if (!preflight?.resumable_session_id) return;
    setResuming(true);
    // Replay the dropped session's config — the server reads coach/lang
    // config from the start message, and only localStorage survived the
    // refresh (preflight's coach_mode is the fallback).
    let cfg: any = {};
    try { cfg = JSON.parse(window.localStorage.getItem('si_live_last_cfg') || '{}'); } catch {}
    const mode = (cfg.mode ?? preflight.resumable_coach_mode ?? 'off') as AssistantMode;
    activeSessionAiConfigRef.current = {
      mode,
      profileName: mode === 'translator' && cfg.sourceLang && cfg.targetLang
        ? `${cfg.sourceLang} → ${cfg.targetLang}`
        : null,
    };
    try {
      await start(
        false, mode, cfg.profileId ?? null,
        cfg.sourceLang ?? '', cfg.targetLang ?? '', cfg.sourceLangCode ?? '',
        preflight.resumable_session_id,
        cfg.transcriptLangCode ?? '',
      );
    } finally {
      setResuming(false);
    }
  };

  // Fetch AI Assistant profiles on mount. Best-effort — if the user has
  // none yet, the dropdown will be empty and the [+ New] button takes
  // them to the management page. If the fetch fails (network etc.),
  // we silently keep assistantProfiles empty and the UI still works
  // (mode='off' is always a valid choice).
  useEffect(() => {
    let cancelled = false;
    assistantApi
      .listProfiles()
      .then((profiles) => {
        if (cancelled) return;
        setAssistantProfiles(profiles);
      })
      .catch(() => {
        if (cancelled) return;
        setAssistantProfiles([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Reset the consent checkbox whenever the session returns to idle.
  // Consent must be re-affirmed for every new session — it cannot be
  // carried over from a prior session and cannot be permanently dismissed.
  useEffect(() => {
    if (status === 'idle') {
      setConsentChecked(false);
      setMobileTab('transcript');  // reset the mobile view for the next session
    }
  }, [status]);

  // When the user changes the assistant mode, auto-select the active
  // profile for that mode (the "set as active" toggle on the Assistant
  // page). If none is active, clear the selection so the user has to
  // pick one. When switching to 'off', clear the selection entirely.
  useEffect(() => {
    // 'translator' uses languages, not a profile — never auto-select one.
    if (assistantMode === 'off' || assistantMode === 'translator') {
      setSelectedProfileId(null);
      return;
    }
    const activeForMode = assistantProfiles.find(
      (p) => p.mode === assistantMode && p.is_active
    );
    if (activeForMode) {
      setSelectedProfileId(activeForMode.id);
    } else {
      // No active profile for this mode — pick the first one if any,
      // otherwise leave null so the dropdown shows "Select profile".
      const firstForMode = assistantProfiles.find((p) => p.mode === assistantMode);
      setSelectedProfileId(firstForMode ? firstForMode.id : null);
    }
  }, [assistantMode, assistantProfiles]);

  // Bridge session lifecycle to the browser extension — REMOVED.

  // Follow-latest scrolling: pinned to the newest content; the user can
  // scroll up freely to read history (free view), and the view jumps back to
  // the latest after 10s without scroll activity. Applies to the transcript
  // AND the AI pane (suggestions or translations — they share the ref).
  useFollowLatest(scrollContainerRef, segments);
  useFollowLatest(suggestionsRef, suggestions.length + translations.length);

  // Redirect to transcript on complete
  useEffect(() => {
    if (status === 'complete' && completedTaskId) {
      navigate(`/transcript/${completedTaskId}`);
    }
  }, [status, completedTaskId, navigate]);

  // Use a ref for status to avoid stale closures inside useBlocker
  // React Router sometimes evaluates the blocker using the closure from
  // the previous render if the navigation is triggered synchronously in an effect.
  const statusRef = useRef(status);
  statusRef.current = status;

  // React Router v6.8+ blocker for client-side navigation
  useBlocker(
    ({ currentLocation, nextLocation }) =>
      statusRef.current === 'recording' &&
      currentLocation.pathname !== nextLocation.pathname
        ? !window.confirm(
            localRecording.isSavingLocally 
              ? 'You are currently recording. Leaving will stop your session, but your local audio will still be saved. Leave anyway?'
              : 'You are currently recording. Leaving will stop and discard your session. Leave anyway?'
          )
        : false
  );

  // ── Render ──

  // Format elapsed time
  const formatTime = (seconds: number) => {
    const m = Math.floor(seconds / 60).toString().padStart(2, '0');
    const s = Math.floor(seconds % 60).toString().padStart(2, '0');
    return `${m}:${s}`;
  };

  // Waveform bar heights — animate via CSS
  const waveformBars = Array.from({ length: 28 }, (_, i) => i);

  // Gate the WHOLE page, matching Voice/Chat AI and TTS Translator. Showing
  // the full recording UI with an inline warning invited a free user to set
  // up a session they could never start.
  if (!canUseLive) {
    return (
      <AppLayout>
        <div className="max-w-2xl mx-auto p-6">
          <div className="bg-surface-container rounded-xl p-8 border border-outline/10 text-center space-y-4">
            <div className="w-12 h-12 rounded-xl bg-primary/10 flex items-center justify-center mx-auto">
              <Lock size={22} className="text-primary" />
            </div>
            <span className="inline-block text-[11px] font-bold uppercase tracking-wide text-primary bg-primary/10 rounded-full px-3 py-1">
              {liveGate.badge}
            </span>
            <h1 className="text-[20px] font-bold text-on-surface">{liveGate.sentence}</h1>
            <p className="text-[14px] text-on-surface-variant">
              Capture a conversation as it happens, with live translation and an AI
              assistant that suggests your next question in real time.
            </p>
            <div className="flex items-center justify-center gap-4">
              <button
                onClick={() => navigate('/pricing')}
                className="px-5 py-2.5 rounded-full bg-primary text-on-primary font-semibold text-[14px] hover:bg-primary/90 transition-colors"
              >
                {liveGate.cta}
              </button>
              <button
                onClick={() => navigate('/help#plans')}
                className="text-[13px] font-semibold text-on-surface-variant hover:text-primary transition-colors"
              >
                Learn more
              </button>
            </div>
          </div>
        </div>
      </AppLayout>
    );
  }

  return (
    <AppLayout>
      <div className="flex-1 flex flex-col min-h-0 bg-background relative overflow-hidden h-full">

      {/* ── STICKY RECORDING BAR (recording/stopping only) ── */}
      {(status === 'recording' || status === 'stopping' || status === 'complete') && (
        <div className="sticky top-0 z-20 flex items-center justify-between px-5 py-3 bg-surface border-b border-outline/20 shadow-sm">
          {/* Left — status + timer */}
          <div className="flex items-center gap-3">
            <span className="flex items-center gap-1.5">
              <span className={`w-2 h-2 rounded-full ${status === 'complete' ? 'bg-green-500' : 'bg-red-500 animate-pulse'}`} />
              <span className={`text-[12px] font-semibold tracking-widest uppercase ${status === 'complete' ? 'text-green-500' : 'text-red-500'}`}>
                {status === 'complete' ? 'Complete' : status === 'stopping' ? 'Saving...' : 'Recording'}
              </span>
            </span>
            <span className="text-[22px] font-mono font-semibold text-on-surface tabular-nums">
              {formatTime(elapsed)}
            </span>
          </div>

          {/* Center — waveform */}
          <div className="hidden sm:flex items-center gap-[2px] h-8">
            {waveformBars.map((i) => (
              <div
                key={i}
                className="w-[2px] rounded-full bg-primary/60"
                style={{
                  height: status === 'recording' ? `${40 + Math.sin(i * 0.8) * 40}%` : '30%',
                  // Delay lives INSIDE the shorthand — mixing `animation` with a
                  // separate animationDelay makes React warn on every rerender.
                  animation: status === 'recording'
                    ? `waveform ${0.8 + (i % 5) * 0.15}s ease-in-out ${i * 0.04}s infinite alternate`
                    : 'none',
                }}
              />
            ))}
          </div>

          {/* Right — credits + auto-scroll + stop */}
          <div className="flex items-center gap-3">
            {/* Float mode toggle */}
            <label className="hidden sm:flex items-center gap-2 cursor-pointer bg-surface-container px-3 py-1.5 rounded-lg border border-outline/10 hover:border-outline/20 transition-colors">
              <span className="text-[12px] font-semibold text-on-surface-variant flex items-center gap-1.5">
                Float mode
              </span>
              <div className="relative inline-flex items-center">
                <input 
                  type="checkbox" 
                  className="sr-only peer" 
                  checked={floatMode}
                  onChange={(e) => {
                    const isChecked = e.target.checked;
                    if (isChecked) {
                      let left = undefined;
                      let top = undefined;
                      try {
                        const saved = window.localStorage.getItem('si_float_panel_pos');
                        if (saved) {
                          const parsed = JSON.parse(saved);
                          left = parsed.x;
                          top = parsed.y;
                        }
                      } catch {}
                      
                      const params = `width=380,height=420,resizable=yes,scrollbars=no,toolbar=no,location=no,menubar=no,status=no${left !== undefined ? `,left=${left},top=${top}` : ''}`;
                      const popup = window.open('/live/float', 'FloatMode', params);
                      
                      if (!popup) {
                        showError("Allow popups for soundinked.com to use Float mode");
                        setFloatMode(false);
                        return;
                      }
                      
                      popupRef.current = popup;
                      setFloatMode(true);
                      try { window.localStorage.setItem('si_float_mode', 'true'); } catch {}

                      if (pollIntervalRef.current) window.clearInterval(pollIntervalRef.current);
                      pollIntervalRef.current = window.setInterval(() => {
                        if (popup.closed) {
                          setFloatMode(false);
                          try { window.localStorage.setItem('si_float_mode', 'false'); } catch {}
                          window.clearInterval(pollIntervalRef.current!);
                          pollIntervalRef.current = null;
                        } else {
                          try {
                            window.localStorage.setItem('si_float_panel_pos', JSON.stringify({
                              x: popup.screenX,
                              y: popup.screenY
                            }));
                          } catch {}
                        }
                      }, 1000);
                    } else {
                      if (popupRef.current && !popupRef.current.closed) {
                        popupRef.current.close();
                      }
                      setFloatMode(false);
                      try { window.localStorage.setItem('si_float_mode', 'false'); } catch {}
                      if (pollIntervalRef.current) {
                        window.clearInterval(pollIntervalRef.current);
                        pollIntervalRef.current = null;
                      }
                    }
                  }}
                />
                <div className="w-8 h-4 bg-surface-container-highest peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-[16px] peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-3 after:w-3 after:transition-all peer-checked:bg-primary"></div>
              </div>
            </label>

            {creditInfo && (
              <span className="hidden sm:inline text-[12px] text-on-surface-variant whitespace-nowrap ml-2">
                <span className="text-on-surface font-medium">{creditInfo.creditsUsed}</span> used
                &nbsp;·&nbsp;
                <span className="text-on-surface font-medium">{creditInfo.creditsRemaining}</span> left
              </span>
            )}
            <button
              onClick={() => {
                const el = transcriptEndRef.current;
                if (el) el.scrollIntoView({ behavior: 'smooth' });
              }}
              className="hidden sm:block text-[11px] px-2 py-1 rounded-md bg-surface-container text-on-surface-variant hover:text-on-surface transition-colors whitespace-nowrap"
              title="Scroll to latest"
            >
              ↓ Latest
            </button>
            <button
              onClick={() => stop()}
              disabled={status === 'stopping' || status === 'complete'}
              className="flex items-center gap-1.5 text-[13px] px-4 py-1.5 rounded-lg bg-red-500 text-white hover:bg-red-600 transition-colors disabled:opacity-50 ml-1"
            >
              <span className="w-2.5 h-2.5 rounded-sm bg-white inline-block" />
              {status === 'complete' ? 'Saved' : status === 'stopping' ? 'Saving...' : 'Stop & Save'}
            </button>
          </div>
        </div>
      )}

      {/* ── PRE-SESSION SCREEN ── */}
      {(status === 'idle' || status === 'preflight') && (
        <div className="flex-1 flex items-start pt-16 md:items-center md:pt-0 justify-center p-8 overflow-y-auto">
          <div className="w-full max-w-3xl grid grid-cols-1 md:grid-cols-2 gap-6 my-auto">

            {/* Left — setup info */}
            <div className="space-y-5">
              <div>
                <h1 className="text-[22px] font-semibold text-on-surface">Live Transcription</h1>
                <p className="text-[13px] text-on-surface-variant mt-1">
                  Capture both sides of your meeting in real time.
                </p>
              </div>

              {/* Audio sources */}
              <div className="space-y-2">
                <p className="text-[11px] font-semibold text-on-surface-variant uppercase tracking-wider">What gets captured</p>
                <div className="flex items-center gap-2 p-3 rounded-lg bg-surface-container">
                  <span className="text-green-500">✓</span>
                  <span className="text-[13px] text-on-surface">Your microphone</span>
                </div>
                <div className="flex items-center gap-2 p-3 rounded-lg bg-surface-container">
                  <span className="text-[13px] text-on-surface-variant">⚠</span>
                  <span className="text-[13px] text-on-surface">System audio</span>
                  <span className="text-[11px] text-on-surface-variant ml-auto">Chrome / Edge only</span>
                </div>
              </div>

              {/* Credits */}
              {preflight && (
                <div className="space-y-1">
                  <p className="text-[11px] font-semibold text-on-surface-variant uppercase tracking-wider">Available</p>
                  <div className="flex items-center gap-4 p-3 rounded-lg bg-surface-container">
                    <div>
                      <p className="text-[18px] font-semibold text-on-surface">{preflight.credits_available?.toLocaleString()}</p>
                      <p className="text-[11px] text-on-surface-variant">credits</p>
                    </div>
                    <div className="w-px h-8 bg-outline/20" />
                    <div>
                      <p className="text-[18px] font-semibold text-on-surface">~{preflight.minutes_available?.toLocaleString()}</p>
                      <p className="text-[11px] text-on-surface-variant">minutes</p>
                    </div>
                  </div>
                </div>
              )}

              {/* Local Recording Opt-In */}
              <div className="space-y-2 mt-4 p-4 rounded-lg bg-surface-container border border-outline/10">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <p className="text-[14px] font-semibold text-on-surface flex items-center gap-2">
                      <Save size={16} className="text-primary" />
                      Save audio recording locally
                    </p>
                    <p className="text-[12px] text-on-surface-variant mt-1">
                      Audio is saved directly to your device — never uploaded to our servers.
                    </p>
                    {saveLocally && (
                      <p className="text-[11px] text-primary mt-2 font-medium">
                        {localRecording.isSupported 
                          ? "Note: You'll choose where to save the file when you start." 
                          : "Note: File will download to your Downloads folder when the session ends."}
                      </p>
                    )}
                  </div>
                  <label className="relative inline-flex items-center cursor-pointer shrink-0 mt-1">
                    <input 
                      type="checkbox" 
                      className="sr-only peer" 
                      checked={saveLocally}
                      onChange={(e) => setSaveLocally(e.target.checked)}
                    />
                    <div className="w-11 h-6 bg-surface-container-highest peer-focus:outline-none peer-focus:ring-2 peer-focus:ring-primary/20 rounded-full peer peer-checked:after:translate-x-full rtl:peer-checked:after:-translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:start-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-primary"></div>
                  </label>
                </div>
              </div>

              {preflight && !preflight.can_start && (
                <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/20 space-y-2">
                  <p className="text-[13px] text-amber-600 dark:text-amber-400">
                    {canResume
                      ? 'Your session was interrupted — you can pick it up where you left off.'
                      : preflight.reason}
                  </p>
                  {preflight.resumable_session_id && (
                    <div className="flex flex-wrap gap-2">
                      {canResume && (
                        <button
                          type="button"
                          onClick={handleResume}
                          disabled={resuming || stoppingOrphan}
                          className="text-[12px] font-semibold px-3 py-1.5 rounded-md bg-primary text-on-primary hover:bg-primary/90 disabled:opacity-50 transition-colors"
                        >
                          {resuming ? 'Resuming…' : 'Resume session'}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={handleStopOrphaned}
                        disabled={stoppingOrphan || resuming}
                        className="text-[12px] font-medium px-3 py-1.5 rounded-md bg-amber-500/20 hover:bg-amber-500/30 text-amber-700 dark:text-amber-300 disabled:opacity-50 transition-colors"
                      >
                        {stoppingOrphan ? 'Saving previous…' : 'Save previous & start new'}
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Right — start button */}
            <div className="flex flex-col items-center justify-center gap-6">
              {/* AI Assistant (coach) selector — visible only on idle so
                  it doesn't distract during recording. Sits between the
                  left-column toggles and the consent notice per the
                  spec layout. When mode='off', only the mode selector
                  is shown; the profile dropdown and [+] button are
                  hidden so the UI stays minimal. */}
              {status === 'idle' && (
                <div className="w-full max-w-sm rounded-lg bg-surface-container border border-outline/10 p-4 text-left">
                  <p className="text-[14px] font-semibold text-on-surface flex items-center gap-2 mb-3">
                    <Brain size={16} className="text-primary" />
                    AI Assistant
                  </p>

                  {/* Mode selector: Off / Interview / Sales / Discovery.
                      No padlocks here. LIVE_COACH and LIVE_TRANSCRIPTION share
                      the same gate (all paid tiers + trial), so anyone who can
                      reach this page can already use every mode — a lock would
                      be unreachable UI. Starter's 5-preview-sessions/week cap
                      is admission, enforced by the live WS, not access. */}
                  <div className="flex flex-wrap gap-1 p-1 bg-surface-container-highest rounded-lg mb-3">
                    {(['off', 'interview', 'sales', 'discovery', 'translator'] as AssistantMode[]).map((m) => {
                      const label =
                        m === 'off' ? 'Off'
                        : m === 'interview' ? 'Interview'
                        : m === 'sales' ? 'Sales'
                        : m === 'discovery' ? 'Discovery'
                        : 'Translator';
                      return (
                        <button
                          key={m}
                          type="button"
                          onClick={() => setAssistantMode(m)}
                          className={`flex-1 px-2 py-1.5 text-[12px] font-semibold rounded-md transition-colors flex items-center justify-center gap-1 ${
                            assistantMode === m
                              ? 'bg-primary text-on-primary shadow-sm'
                              : 'text-on-surface-variant hover:text-on-surface hover:bg-surface-container'
                          }`}
                        >
                          {label}
                        </button>
                      );
                    })}
                  </div>

                  {/* Profile dropdown + New button — coach modes only */}
                  {assistantMode !== 'off' && assistantMode !== 'translator' && (
                    <div className="flex gap-2">
                      <select
                        value={selectedProfileId || ''}
                        onChange={(e) => setSelectedProfileId(e.target.value || null)}
                        className="flex-1 px-3 py-2 text-[12px] bg-surface-container-highest border border-outline/20 rounded-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary/50"
                      >
                        <option value="">Select profile</option>
                        {assistantProfiles
                          .filter((p) => p.mode === assistantMode)
                          .map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name}{p.is_active ? ' ★' : ''}
                            </option>
                          ))}
                      </select>
                      <button
                        type="button"
                        onClick={() => navigate('/assistant')}
                        className="px-3 py-2 text-[12px] font-semibold bg-primary/10 text-primary hover:bg-primary/20 border border-primary/20 rounded-md transition-colors shrink-0"
                        title="Manage knowledge base profiles"
                      >
                        + New
                      </button>
                    </div>
                  )}

                  {assistantMode !== 'off' && assistantMode !== 'translator' && !selectedProfileId && (
                    <p className="text-[11px] text-on-surface-variant mt-2">
                      Create a profile in{' '}
                      <button
                        type="button"
                        onClick={() => navigate('/assistant')}
                        className="text-primary hover:underline font-medium"
                      >
                        AI Assistant
                      </button>
                      {' '}to enable real-time coaching.
                    </p>
                  )}

                  {/* Translator (Feature 1): source + target language pickers */}
                  {assistantMode === 'translator' && (
                    <div className="flex items-end gap-2">
                      <label className="flex-1 text-left">
                        <span className="block text-[11px] text-on-surface-variant mb-1">They speak</span>
                        <LanguageSelect value={sourceLang} onChange={setSourceLang} />
                      </label>
                      <span className="pb-2 text-on-surface-variant text-[12px]">→</span>
                      <label className="flex-1 text-left">
                        <span className="block text-[11px] text-on-surface-variant mb-1">Show me in</span>
                        <LanguageSelect value={targetLang} onChange={setTargetLang} />
                      </label>
                    </div>
                  )}

                  {/* Plain transcript: spoken-language picker. Only the
                      AssemblyAI streaming languages — coach modes stay
                      English (the coach reasons over English text). */}
                  {assistantMode === 'off' && (
                    <label className="block text-left">
                      <span className="block text-[11px] text-on-surface-variant mb-1">Spoken language</span>
                      <LanguageSelect
                        value={transcriptLang}
                        onChange={setTranscriptLang}
                        codes={AAI_LIVE_CODES}
                      />
                    </label>
                  )}
                </div>
              )}

              {/* Recording-consent notice — must be confirmed before Start is enabled.
                  Styled to match the other pre-session panels (surface-container,
                  primary-tinted icon) so it reads as a friendly heads-up, not a warning. */}
              <div className="w-full max-w-sm rounded-lg bg-surface-container border border-outline/10 p-4 text-left">
                <div className="flex items-start gap-2">
                  <Info size={18} className="text-primary mt-0.5 shrink-0" />
                  <p className="text-[14px] font-semibold text-on-surface">
                    A quick note before you start
                  </p>
                </div>
                <p className="text-[12px] text-on-surface-variant leading-relaxed mt-2">
                  Before starting, tell participants that their speech will be
                  transcribed and processed by AI. Obtain the permissions required
                  for everyone&rsquo;s location and your intended use. This checkbox
                  records your acknowledgement, not their consent.{' '}
                  <a
                    href="/legal/recording-consent"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-primary hover:underline font-medium"
                  >
                    Learn more →
                  </a>
                </p>
                <label className="flex items-start gap-2 mt-3 cursor-pointer">
                  <input
                    type="checkbox"
                    className="mt-0.5 h-4 w-4 shrink-0 rounded border-outline/40 text-primary focus:ring-primary/40 focus:ring-offset-0 cursor-pointer"
                    checked={consentChecked}
                    onChange={(e) => setConsentChecked(e.target.checked)}
                  />
                  <span className="text-[12px] text-on-surface leading-relaxed">
                    I have informed participants and obtained the permissions
                    required to transcribe and process this conversation.
                  </span>
                </label>
              </div>

              <div className="relative flex items-center justify-center">
                <div className="absolute w-40 h-40 rounded-full bg-primary/10 animate-ping" style={{ animationDuration: '2s' }} />
                <div className="absolute w-32 h-32 rounded-full bg-primary/15" />
                <button
                  onClick={() => {
                    // Fire-and-forget consent log before starting the session.
                    // Never block session start if the log call fails.
                    // `mode` reflects the user's chosen coach mode for
                    // this session so compliance logs can be filtered by
                    // whether the user opted into AI coaching.
                    api.post('/api/sessions/consent', {
                      acknowledged_at: new Date().toISOString(),
                      mode: assistantMode,
                    }).catch(() => {});

                    const activeProfile = assistantProfiles.find(p => p.id === selectedProfileId);
                    if (assistantMode === 'translator') {
                      const src = LANGUAGES.find(l => l.code === sourceLang);
                      const tgt = LANGUAGES.find(l => l.code === targetLang);
                      activeSessionAiConfigRef.current = {
                        mode: assistantMode,
                        profileName: `${src?.name ?? sourceLang} → ${tgt?.name ?? targetLang}`,
                      };
                      // Pass the English language NAMES (Ollama expects names) + the
                      // source ISO code (Whisper STT expects the code, e.g. "tl").
                      start(saveLocally, assistantMode, null, src?.name ?? sourceLang, tgt?.name ?? targetLang, sourceLang);
                    } else {
                      activeSessionAiConfigRef.current = {
                        mode: assistantMode,
                        profileName: activeProfile?.name || null,
                      };
                      start(
                        saveLocally, assistantMode, selectedProfileId,
                        '', '', '', null,
                        assistantMode === 'off' ? transcriptLang : '',
                      );
                    }
                  }}
                  disabled={!consentChecked || status === 'preflight' || (preflight !== null && !preflight.can_start)}
                  title={!consentChecked ? 'Please confirm the recording notice above to continue' : undefined}
                  className={`relative z-10 w-28 h-28 rounded-full bg-primary text-on-primary flex flex-col items-center justify-center gap-1 shadow-lg hover:bg-primary/90 transition-all hover:scale-105 active:scale-95 ${
                    !consentChecked
                      ? 'opacity-50 cursor-not-allowed'
                      : 'disabled:opacity-50 disabled:cursor-not-allowed'
                  }`}
                >
                  <Mic size={28} />
                  <span className="text-[12px] font-semibold">
                    {status === 'preflight' ? 'Checking...' : 'Start'}
                  </span>
                </button>
              </div>
              <p className="text-[12px] text-on-surface-variant text-center max-w-[180px]">
                Click to begin. You'll be asked to select an audio source.
              </p>
            </div>
          </div>
        </div>
      )}

      {/* ── TRANSITIONAL STATES ── */}
      {(status === 'requesting_permissions' || status === 'connecting') && (
        <div className="flex-1 flex items-center justify-center">
          <div className="text-center space-y-3">
            <div className="w-10 h-10 border-2 border-primary border-t-transparent rounded-full animate-spin mx-auto" />
            <p className="text-[14px] text-on-surface-variant">
              {status === 'requesting_permissions' ? 'Requesting microphone access...' : 'Connecting...'}
            </p>
          </div>
        </div>
      )}

      {/* ── ACTIVE RECORDING — TRANSCRIPT ── */}
      {(status === 'recording' || status === 'stopping' || status === 'complete') && (
        <div className="flex-1 flex flex-col overflow-hidden bg-background">

          {/* Mobile-only Transcript | AI tabs (only when an AI mode is active).
              Desktop shows both columns side-by-side, so this is md:hidden. */}
          {activeSessionAiConfigRef.current.mode !== 'off' && (
            <div className="md:hidden flex gap-1 p-1 mx-4 mt-3 bg-surface-container-highest rounded-lg">
              <button
                type="button"
                onClick={() => setMobileTab('transcript')}
                className={`flex-1 px-3 py-1.5 text-[12px] font-semibold rounded-md transition-colors ${
                  mobileTab === 'transcript' ? 'bg-primary text-on-primary shadow-sm' : 'text-on-surface-variant'
                }`}
              >
                Transcript
              </button>
              <button
                type="button"
                onClick={() => setMobileTab('ai')}
                className={`flex-1 px-3 py-1.5 text-[12px] font-semibold rounded-md transition-colors ${
                  mobileTab === 'ai' ? 'bg-primary text-on-primary shadow-sm' : 'text-on-surface-variant'
                }`}
              >
                {activeSessionAiConfigRef.current.mode === 'translator' ? 'Translation' : 'AI Assistant'}
              </button>
            </div>
          )}

          <div className={`w-full h-full flex ${activeSessionAiConfigRef.current.mode !== 'off' ? 'flex-col md:flex-row gap-6 max-w-[1400px] mx-auto' : 'flex-col gap-6'} p-4 md:p-5 min-h-0`}>

            {/* Transcript — full width (desktop left column). On mobile, hidden
                when the AI tab is selected. */}
            <div ref={scrollContainerRef} className={`${
              activeSessionAiConfigRef.current.mode !== 'off'
                ? `${mobileTab === 'transcript' ? 'flex flex-col' : 'hidden'} md:flex md:flex-col md:flex-[1.4]`
                : 'flex-1'
            } overflow-y-auto pr-2 pb-20 space-y-3 scrollbar-thin`}>
              {/* Warnings and Errors */}
              {warnings.length > 0 && (
                <div className="mb-4 space-y-2">
                  {warnings.map((w, i) => (
                    <div key={i} className="px-4 py-2 rounded-lg bg-yellow-500/10 border border-yellow-500/20 text-[13px] text-yellow-600">
                      {w.message}
                    </div>
                  ))}
                </div>
              )}

              {localRecording.error && (
                <div className="mb-4 px-4 py-2 rounded-lg bg-red-500/10 border border-red-500/20 text-[13px] text-red-500 flex items-center justify-between">
                  <span>Local recording error: {localRecording.error}</span>
                </div>
              )}

              {segments.length === 0 ? (
                <div className="flex items-center justify-center h-32">
                  <p className="text-[13px] text-on-surface-variant animate-pulse">Listening...</p>
                </div>
              ) : (
                <>
                  {segments.filter(s => !(s as any)._interim).map((seg, idx) => (
                    <div key={idx} className="flex gap-4 items-baseline">
                      {/* Left — timestamp */}
                      <span className="shrink-0 w-14 text-[11px] font-mono text-on-surface-variant tabular-nums">
                        {formatTimestamp(seg.elapsed ?? seg.start ?? 0)}
                      </span>
                      {/* Right — text */}
                      <p className="text-[15px] text-on-surface leading-7 flex-1">
                        {seg.text}
                      </p>
                    </div>
                  ))}

                  {/* Interim (in-progress) line — shown at the bottom, italic */}
                  {(() => {
                    const interimSeg = segments.find(s => (s as any)._interim);
                    if (!interimSeg) return null;
                    return (
                      <div className="flex gap-4 items-baseline opacity-70">
                        <span className="shrink-0 w-14 text-[11px] font-mono text-on-surface-variant tabular-nums">
                          {formatTimestamp(interimSeg.elapsed ?? elapsed)}
                        </span>
                        <p className="text-[15px] text-on-surface-variant italic leading-7 flex-1">
                          {interimSeg.text}
                        </p>
                      </div>
                    );
                  })()}
                </>
              )}
              <div ref={transcriptEndRef} className="h-4" />
            </div>

            {/* Right column — AI Assistant. On mobile, shown only when the AI
                tab is selected; on desktop always visible side-by-side. */}
            {activeSessionAiConfigRef.current.mode !== 'off' && (
              <div className={`${mobileTab === 'ai' ? 'flex' : 'hidden'} md:flex flex-1 flex-col bg-surface-container rounded-xl border border-outline/10 overflow-hidden min-h-0`}>
                {/* Header */}
                <div className="flex items-center justify-between px-4 py-3 border-b border-outline/10 bg-surface-container-high">
                  <span className="text-[14px] font-semibold text-on-surface flex items-center gap-2">
                    <Brain size={16} className="text-primary" />
                    {activeSessionAiConfigRef.current.mode === 'translator' ? 'Live Translation' : 'AI Assistant'}
                  </span>
                  <div className="flex items-center gap-1.5 px-2 py-1 bg-primary/10 rounded-md">
                    <Lock size={10} className="text-primary" />
                    <span className="text-[10px] font-semibold text-primary uppercase tracking-wider">
                      {activeSessionAiConfigRef.current.mode}
                    </span>
                  </div>
                </div>

                {/* Body — coach suggestions OR live translations */}
                {activeSessionAiConfigRef.current.mode === 'translator' ? (
                  <div ref={suggestionsRef} className="flex-1 overflow-y-auto p-4 space-y-3 scrollbar-thin">
                    {translations.length === 0 ? (
                      <div className="flex items-center justify-center h-full">
                        <p className="text-[12px] text-on-surface-variant text-center leading-relaxed">
                          Translating live…<br />
                          <span className="text-[11px] opacity-60">Translated speech will appear here</span>
                        </p>
                      </div>
                    ) : (
                      translations.map((t) => (
                        <div key={t.id} className="p-3 rounded-lg border bg-primary/5 border-primary/20">
                          <p className="text-[11px] text-on-surface-variant/70 leading-snug mb-1 italic">{t.sourceText}</p>
                          <p className="text-[14px] text-on-surface leading-relaxed font-medium">{t.translatedText}</p>
                        </div>
                      ))
                    )}
                  </div>
                ) : (
                  <div ref={suggestionsRef} className="flex-1 overflow-y-auto p-4 space-y-3 scrollbar-thin">
                    {suggestions.length === 0 ? (
                      <div className="flex items-center justify-center h-full">
                        <p className="text-[12px] text-on-surface-variant text-center leading-relaxed">
                          Listening for {activeSessionAiConfigRef.current.mode === 'interview' ? 'questions' : activeSessionAiConfigRef.current.mode === 'discovery' ? 'conversation cues' : 'objections'}…<br />
                          <span className="text-[11px] opacity-60">Suggestions will appear here</span>
                        </p>
                      </div>
                    ) : (
                      suggestions.map((s) => {
                        const isPurple = s.category === 'suggested_answer' || s.category === 'talking_point';
                        return (
                          <div
                            key={s.id}
                            className={`p-3 rounded-lg border ${
                              isPurple
                                ? 'bg-primary/5 border-primary/20'
                                : 'bg-[#5DCAA5]/5 border-[#5DCAA5]/20'
                            }`}
                          >
                            <p className={`text-[11px] font-semibold mb-1 uppercase tracking-wider ${
                              isPurple ? 'text-primary' : 'text-[#5DCAA5]'
                            }`}>
                              {s.category === 'suggested_answer' ? 'Suggested Answer' :
                               s.category === 'objection' ? 'Objection' :
                               s.category === 'talking_point' ? 'Talking Point' : 'Listen For'}
                            </p>
                            <p className="text-[13px] text-on-surface leading-relaxed">{s.text}</p>
                          </div>
                        );
                      })
                    )}
                  </div>
                )}

                {/* Footer */}
                <div className="px-4 py-2 bg-surface-container-high border-t border-outline/10 text-right">
                  <span className="text-[11px] text-on-surface-variant">
                    {activeSessionAiConfigRef.current.mode === 'translator'
                      ? activeSessionAiConfigRef.current.profileName || 'Translating'
                      : `Profile: ${activeSessionAiConfigRef.current.profileName || 'Default'}`}
                  </span>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── ERROR STATE ── */}
      {status === 'error' && (
        <div className="flex-1 flex items-center justify-center p-8">
          <div className="text-center space-y-4 max-w-sm">
            <div className="w-12 h-12 rounded-full bg-red-500/10 flex items-center justify-center mx-auto">
              <span className="text-red-500 text-xl">!</span>
            </div>
            <p className="text-[14px] text-on-surface">{error || 'Something went wrong.'}</p>
            <button
              onClick={() => window.location.reload()}
              className="text-[13px] px-4 py-2 rounded-lg bg-surface-container text-on-surface hover:bg-surface-container-high transition-colors"
            >
              Try again
            </button>
          </div>
        </div>
      )}

      {/* ── STORAGE FULL MODAL ── */}
      {localRecording.storageFull && (
        <StorageFullModal 
          onContinue={() => localRecording.continueWithoutSaving()}
          onStop={() => {
            localRecording.stopEverything();
            stop();
          }}
        />
      )}

      {/* ── WAVEFORM KEYFRAME ── */}
      <style>{`
        @keyframes waveform {
          from { transform: scaleY(0.3); }
          to { transform: scaleY(1); }
        }
      `}</style>
      </div>
    </AppLayout>
  );
}
