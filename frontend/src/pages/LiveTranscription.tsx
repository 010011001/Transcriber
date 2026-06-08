import { useEffect, useRef, useState } from 'react';
import { useNavigate, useBlocker } from 'react-router-dom';
import { Mic, Save, X, AlertTriangle } from 'lucide-react';
import { api } from '../lib/api';
import { useLiveTranscription } from '../hooks/useLiveTranscription';
import { StorageFullModal } from '../components/StorageFullModal';
import { useTranscriptionLock } from '../components/common/ActivityTracker';

function formatTimestamp(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
}

// ── SoundInked extension integration ─────────────────────────────────────
//
// The browser extension's WebSocket-ownership is coordinated inside
// `useLiveTranscription` (the hook itself checks for
// `window.__soundinkedExtension` and either opens a local WebSocket or
// posts EXTENSION_TAKEOVER to hand off to the extension). The hook also
// posts EXTENSION_STOP from its stop() function. The page itself no
// longer needs to know about the extension — keep this file focused on
// the UI. The `__soundinkedExtension` flag is still used for the
// install-detection banner and the header pill, and the dismissal key
// persists the user's "don't show this again" choice across sessions.
const EXT_DISMISS_KEY = 'soundinked_ext_banner_dismissed';

export default function LiveTranscription() {
  const navigate = useNavigate();
  const {
    status,
    segments,
    elapsed,
    creditInfo,
    warnings,
    error,
    completedTaskId,
    preflight,
    localRecording,
    checkPreflight,
    start,
    stop,
  } = useLiveTranscription();

  useTranscriptionLock(status === 'recording');

  const [saveLocally, setSaveLocally] = useState(false);
  const [floatingPanelEnabled, setFloatingPanelEnabled] = useState(true);
  const [isExtensionInstalled, setIsExtensionInstalled] = useState(false);
  const [consentChecked, setConsentChecked] = useState(false);
  // Dismissable banner shown if the SoundInked browser extension is not
  // installed. We set a 1-second timeout: the extension's content script
  // runs at document_start and sets window.__soundinkedExtension = true
  // almost immediately, so a 1s wait is generous. If the user has already
  // dismissed this banner in a prior session, the localStorage key
  // EXT_DISMISS_KEY is '1' and we never show it again.
  const [showExtBanner, setShowExtBanner] = useState(false);

  const transcriptEndRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const hasCheckedRef = useRef(false);

  // Run preflight check on mount
  useEffect(() => {
    if (!hasCheckedRef.current) {
      hasCheckedRef.current = true;
      checkPreflight();
    }
  }, [checkPreflight]);

  // Reset the consent checkbox whenever the session returns to idle.
  // Consent must be re-affirmed for every new session — it cannot be
  // carried over from a prior session and cannot be permanently dismissed.
  useEffect(() => {
    if (status === 'idle') {
      setConsentChecked(false);
    }
  }, [status]);

  // Detect SoundInked browser extension: content script sets
  // window.__soundinkedExtension = true at document_start. If it isn't
  // present after 1s, show a one-time dismissible banner. The localStorage
  // key persists dismissal across sessions.
  useEffect(() => {
    if (typeof window === 'undefined') return;

    if ((window as any).__soundinkedExtension === true) {
      setIsExtensionInstalled(true);
    }

    try {
      if (window.localStorage.getItem(EXT_DISMISS_KEY) === '1') return;
    } catch {
      // localStorage may be unavailable (private mode edge cases) — bail.
      return;
    }
    if ((window as any).__soundinkedExtension === true) return;
    const timer = window.setTimeout(() => {
      // Re-check at fire time; the extension may have loaded in the meantime.
      if ((window as any).__soundinkedExtension === true) {
        setIsExtensionInstalled(true);
        return;
      }
      setShowExtBanner(true);
    }, 1000);
    return () => window.clearTimeout(timer);
  }, []);

  // Bridge session lifecycle to the browser extension — REMOVED.
  //
  // The hook `useLiveTranscription` now handles all extension coordination
  // internally (it posts EXTENSION_TAKEOVER when starting, EXTENSION_STOP
  // when stopping). Keeping a duplicate bridge here would cause double-send
  // races. The page only needs to know about the extension for UI purposes
  // (the install-detection banner and the header pill, both of which read
  // `window.__soundinkedExtension` directly).

  // Auto-scroll transcript to bottom only if user is near the bottom
  useEffect(() => {
    if (transcriptEndRef.current && scrollContainerRef.current) {
      const { scrollTop, scrollHeight, clientHeight } = scrollContainerRef.current;
      const isNearBottom = scrollHeight - scrollTop - clientHeight < 250; // 250px threshold
      
      if (isNearBottom) {
        transcriptEndRef.current.scrollIntoView({ behavior: 'smooth' });
      }
    } else if (transcriptEndRef.current && !scrollContainerRef.current) {
      // Fallback if ref isn't attached yet
      transcriptEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [segments]);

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

  return (
    <div className="h-full flex flex-col bg-background">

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
                  animation: status === 'recording' ? `waveform ${0.8 + (i % 5) * 0.15}s ease-in-out infinite alternate` : 'none',
                  animationDelay: `${i * 0.04}s`,
                }}
              />
            ))}
          </div>

          {/* Right — credits + auto-scroll + stop */}
          <div className="flex items-center gap-3">
            {creditInfo && (
              <span className="hidden sm:inline text-[12px] text-on-surface-variant whitespace-nowrap">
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
              onClick={() => {
                // stop() inside the hook will post EXTENSION_STOP to
                // the extension itself; no need to also post from here.
                stop();
              }}
              disabled={status === 'stopping' || status === 'complete'}
              className="flex items-center gap-1.5 text-[13px] px-4 py-1.5 rounded-lg bg-red-500 text-white hover:bg-red-600 transition-colors disabled:opacity-50"
            >
              <span className="w-2.5 h-2.5 rounded-sm bg-white inline-block" />
              {status === 'complete' ? 'Saved' : status === 'stopping' ? 'Saving...' : 'Stop & Save'}
            </button>
          </div>
        </div>
      )}

      {/* ── PRE-SESSION SCREEN ── */}
      {(status === 'idle' || status === 'preflight') && (
        <div className="flex-1 flex items-start pt-16 md:items-center md:pt-0 justify-center p-8">
          <div className="w-full max-w-3xl grid grid-cols-1 md:grid-cols-2 gap-6">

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
                {!isExtensionInstalled && (
                  <div className="mt-3 pt-3 border-t border-outline/10">
                    <a href="/extension" className="text-[12px] text-on-surface-variant hover:text-primary transition-colors flex items-center gap-1.5">
                      🧩 Want to see your transcript on any tab? Get the extension →
                    </a>
                  </div>
                )}
              </div>

              {/* Floating Panel Opt-In (Only if extension installed) */}
              {isExtensionInstalled && (
                <div className="space-y-2 mt-2 p-4 rounded-lg bg-surface-container border border-outline/10">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <p className="text-[14px] font-semibold text-on-surface flex items-center gap-2">
                        Show floating panel on other tabs
                      </p>
                      <p className="text-[12px] text-on-surface-variant mt-1">
                        Your transcript will appear as an overlay while you browse
                      </p>
                    </div>
                    <label className="relative inline-flex items-center cursor-pointer shrink-0 mt-1">
                      <input 
                        type="checkbox" 
                        className="sr-only peer" 
                        checked={floatingPanelEnabled}
                        onChange={(e) => setFloatingPanelEnabled(e.target.checked)}
                      />
                      <div className="w-11 h-6 bg-surface-container-highest peer-focus:outline-none peer-focus:ring-2 peer-focus:ring-primary/20 rounded-full peer peer-checked:after:translate-x-full rtl:peer-checked:after:-translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:start-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-primary"></div>
                    </label>
                  </div>
                </div>
              )}

              {preflight && !preflight.can_start && (
                <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/20">
                  <p className="text-[13px] text-red-500">{preflight.reason}</p>
                </div>
              )}
            </div>

            {/* Right — start button */}
            <div className="flex flex-col items-center justify-center gap-6">
              {/* Recording-consent notice — must be confirmed before Start is enabled */}
              <div className="w-full max-w-sm rounded-lg border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/20 p-4 text-left">
                <div className="flex items-start gap-2">
                  <AlertTriangle size={18} className="text-amber-600 dark:text-amber-400 mt-0.5 shrink-0" />
                  <p className="text-[13px] font-semibold text-amber-800 dark:text-amber-300">
                    Recording notice
                  </p>
                </div>
                <p className="text-[12px] text-amber-900 dark:text-amber-200/90 leading-relaxed mt-2">
                  You are responsible for ensuring all participants in this
                  conversation are aware it will be transcribed and analyzed
                  by AI. Recording laws vary by location.{' '}
                  <a
                    href="/legal/recording-consent"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-amber-700 dark:text-amber-300 hover:underline font-medium"
                  >
                    Learn more →
                  </a>
                </p>
                <label className="flex items-start gap-2 mt-3 cursor-pointer">
                  <input
                    type="checkbox"
                    className="mt-0.5 h-4 w-4 shrink-0 rounded border-amber-300 dark:border-amber-700 text-amber-600 focus:ring-amber-500 focus:ring-offset-0 cursor-pointer"
                    checked={consentChecked}
                    onChange={(e) => setConsentChecked(e.target.checked)}
                  />
                  <span className="text-[12px] text-amber-900 dark:text-amber-200/90 leading-relaxed">
                    I confirm all participants have been informed and have
                    consented where required by law.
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
                    api.post('/api/sessions/consent', {
                      acknowledged_at: new Date().toISOString(),
                      mode: 'off', // assistantMode not implemented yet — pass 'off' per spec
                    }).catch(() => {});

                    start(saveLocally, floatingPanelEnabled);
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

          <div className="w-full h-full flex flex-col gap-6 p-4 md:p-5 min-h-0">
            
            {/* Transcript — full width, single column */}
            <div ref={scrollContainerRef} className="flex-1 overflow-y-auto pr-2 pb-20 space-y-3 scrollbar-thin">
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

      {/* ── EXTENSION INSTALL BANNER ──
          Shown only when the browser extension isn't detected after 1s
          AND the user hasn't previously dismissed it. Subtle: small
          pill in the top-right, with a close (X) button. Dismissal
          persists in localStorage under EXT_DISMISS_KEY. */}
      {showExtBanner && (
        <div className="fixed top-4 right-4 z-30 max-w-sm">
          <div className="flex items-start gap-3 p-3 pr-2 rounded-lg bg-surface-container border border-outline/20 shadow-md">
            <div className="flex-1 text-[12px] text-on-surface leading-snug">
              See your transcript on any tab —{' '}
              <a
                href="https://soundinked.com/extension"
                target="_blank"
                rel="noopener noreferrer"
                className="text-primary font-medium hover:underline"
              >
                Install the SoundInked extension
              </a>
            </div>
            <button
              type="button"
              onClick={() => {
                try { window.localStorage.setItem(EXT_DISMISS_KEY, '1'); } catch {}
                setShowExtBanner(false);
              }}
              className="shrink-0 w-6 h-6 inline-flex items-center justify-center rounded-md text-on-surface-variant hover:text-on-surface hover:bg-surface-container-high transition-colors"
              aria-label="Dismiss extension banner"
            >
              <X size={14} />
            </button>
          </div>
        </div>
      )}

      {/* ── WAVEFORM KEYFRAME ── */}
      <style>{`
        @keyframes waveform {
          from { transform: scaleY(0.3); }
          to { transform: scaleY(1); }
        }
      `}</style>
    </div>
  );
}
