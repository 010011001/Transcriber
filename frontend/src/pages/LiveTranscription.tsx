import { useEffect, useRef, useState } from 'react';
import { useNavigate, useBlocker } from 'react-router-dom';
import { Mic, Save, X } from 'lucide-react';
import { useLiveTranscription, type LiveStatus } from '../hooks/useLiveTranscription';
import { StorageFullModal } from '../components/StorageFullModal';
import { useTranscriptionLock } from '../components/common/ActivityTracker';

function formatTimestamp(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
}

// ── SoundInked extension bridge ──────────────────────────────────────────────
// The browser extension's content script listens for window.postMessage
// envelopes with source === 'soundinked-app'. We fire:
//   SESSION_START  — when this page's status enters 'recording' so the
//                    extension's background worker can open the live
//                    WebSocket and fan out transcript events to every tab.
//   SESSION_STOP   — when the session completes, errors, or the user
//                    clicks Stop & Save, so the extension tears down.
// The token is read from localStorage exactly the same way the WebSocket
// in useLiveTranscription.ts reads it — single source of truth.
const EXT_DISMISS_KEY = 'soundinked_ext_banner_dismissed';

function postToExtension(type: 'SESSION_START' | 'SESSION_STOP', token?: string) {
  try {
    window.postMessage(
      {
        source: 'soundinked-app',
        type,
        ...(token ? { token } : {}),
      },
      '*'
    );
  } catch {
    // Window may be torn down during navigation — safe to ignore.
  }
}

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
  // Track the last status we bridged to the extension so we don't post a
  // duplicate SESSION_START / SESSION_STOP on every render.
  const lastBridgedStatusRef = useRef<LiveStatus | null>(null);

  // Run preflight check on mount
  useEffect(() => {
    if (!hasCheckedRef.current) {
      hasCheckedRef.current = true;
      checkPreflight();
    }
  }, [checkPreflight]);

  // Detect SoundInked browser extension: content script sets
  // window.__soundinkedExtension = true at document_start. If it isn't
  // present after 1s, show a one-time dismissible banner. The localStorage
  // key persists dismissal across sessions.
  useEffect(() => {
    if (typeof window === 'undefined') return;
    try {
      if (window.localStorage.getItem(EXT_DISMISS_KEY) === '1') return;
    } catch {
      // localStorage may be unavailable (private mode edge cases) — bail.
      return;
    }
    if ((window as any).__soundinkedExtension === true) return;
    const timer = window.setTimeout(() => {
      // Re-check at fire time; the extension may have loaded in the meantime.
      if ((window as any).__soundinkedExtension === true) return;
      setShowExtBanner(true);
    }, 1000);
    return () => window.clearTimeout(timer);
  }, []);

  // Bridge session lifecycle to the browser extension via window.postMessage.
  // The extension's content script (src/content.js) forwards these to its
  // background worker, which owns the live WebSocket. This keeps the socket
  // alive across tab switches and surfaces transcripts on every tab.
  useEffect(() => {
    if (lastBridgedStatusRef.current === status) return;
    lastBridgedStatusRef.current = status;

    if (status === 'recording') {
      const token = (() => {
        try { return window.localStorage.getItem('soundink_token') || undefined; }
        catch { return undefined; }
      })();
      if (token) postToExtension('SESSION_START', token);
    } else if (status === 'complete' || status === 'error') {
      postToExtension('SESSION_STOP');
    }
  }, [status]);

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
      const timer = setTimeout(() => {
        navigate(`/transcript/${completedTaskId}`);
      }, 2000);
      return () => clearTimeout(timer);
    }
  }, [status, completedTaskId, navigate]);

  // React Router v6.8+ blocker for client-side navigation
  useBlocker(
    ({ currentLocation, nextLocation }) =>
      status === 'recording' &&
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
      {(status === 'recording' || status === 'stopping') && (
        <div className="sticky top-0 z-20 flex items-center justify-between px-5 py-3 bg-surface border-b border-outline/20 shadow-sm">
          {/* Left — status + timer */}
          <div className="flex items-center gap-3">
            <span className="flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-red-500 animate-pulse" />
              <span className="text-[12px] font-semibold text-red-500 tracking-widest uppercase">
                {status === 'stopping' ? 'Saving...' : 'Recording'}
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
                // Tell the extension to stop as well — covers the case
                // where the user stops from the web app rather than the
                // floating panel, so every tab's panel hides too.
                postToExtension('SESSION_STOP');
                stop();
              }}
              disabled={status === 'stopping'}
              className="flex items-center gap-1.5 text-[13px] px-4 py-1.5 rounded-lg bg-red-500 text-white hover:bg-red-600 transition-colors disabled:opacity-50"
            >
              <span className="w-2.5 h-2.5 rounded-sm bg-white inline-block" />
              {status === 'stopping' ? 'Saving...' : 'Stop & Save'}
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
              </div>

              {preflight && !preflight.can_start && (
                <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/20">
                  <p className="text-[13px] text-red-500">{preflight.reason}</p>
                </div>
              )}
            </div>

            {/* Right — start button */}
            <div className="flex flex-col items-center justify-center gap-6">
              <div className="relative flex items-center justify-center">
                <div className="absolute w-40 h-40 rounded-full bg-primary/10 animate-ping" style={{ animationDuration: '2s' }} />
                <div className="absolute w-32 h-32 rounded-full bg-primary/15" />
                <button
                  onClick={() => start(saveLocally)}
                  disabled={status === 'preflight' || (preflight !== null && !preflight.can_start)}
                  className="relative z-10 w-28 h-28 rounded-full bg-primary text-on-primary flex flex-col items-center justify-center gap-1 shadow-lg hover:bg-primary/90 transition-all hover:scale-105 active:scale-95 disabled:opacity-50 disabled:cursor-not-allowed"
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
      {(status === 'recording' || status === 'stopping') && (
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
