import { useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Mic, Radio, Square, Loader2, AlertTriangle, Zap, Clock, ChevronRight, Volume2 } from 'lucide-react';
import { useLiveTranscription, LiveSegment } from '../hooks/useLiveTranscription';

function formatTime(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  if (h > 0) return `${h.toString().padStart(2, '0')}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
}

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
    error,
    completedTaskId,
    preflight,
    checkPreflight,
    start,
    stop,
  } = useLiveTranscription();

  const transcriptEndRef = useRef<HTMLDivElement>(null);
  const hasCheckedRef = useRef(false);

  // Run preflight check on mount
  useEffect(() => {
    if (!hasCheckedRef.current) {
      hasCheckedRef.current = true;
      checkPreflight();
    }
  }, [checkPreflight]);

  // Auto-scroll transcript to bottom
  useEffect(() => {
    if (transcriptEndRef.current) {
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


  const latestWarning = warnings.length > 0 ? warnings[warnings.length - 1] : null;

  // ── Render ──

  return (
    <div className="w-full max-w-[900px] mx-auto px-6 py-8 flex flex-col gap-6">

      {/* Header */}
      <div>
        <div className="flex items-center gap-3 mb-2">
          <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-rose-500 to-pink-600 flex items-center justify-center text-white shadow-md shadow-rose-500/20">
            <Radio size={20} />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-on-surface">Live Transcription</h1>
            <p className="text-sm text-on-surface-variant font-medium">
              Capture both sides of your meeting in real-time
            </p>
          </div>
        </div>
      </div>

      {/* Error Banner */}
      {error && (
        <div className="flex items-start gap-3 p-4 bg-error/5 border border-error/20 rounded-xl">
          <AlertTriangle size={18} className="text-error shrink-0 mt-0.5" />
          <div>
            <p className="text-sm font-semibold text-error">{error}</p>
            {status === 'error' && (
              <button
                onClick={() => window.location.reload()}
                className="mt-2 text-xs font-bold text-error/80 hover:text-error underline"
              >
                Reload page
              </button>
            )}
          </div>
        </div>
      )}

      {/* ── IDLE STATE ── */}
      {(status === 'idle' || status === 'preflight') && (
        <div className="bg-white border border-outline/30 rounded-2xl p-8 flex flex-col items-center gap-6 shadow-[0_2px_10px_rgba(0,0,0,0.02)]">
          
          {/* Info */}
          <div className="text-center max-w-md">
            <p className="text-sm text-on-surface-variant font-medium leading-relaxed">
              Start a live session to transcribe your Zoom, Google Meet, or any browser audio. 
              Both your microphone and system audio will be captured.
            </p>
          </div>

          {/* Credit Info */}
          {preflight && (
            <div className="flex items-center gap-4 px-5 py-3 bg-surface-container rounded-xl">
              <div className="flex items-center gap-2">
                <Zap size={14} className="text-primary fill-primary" />
                <span className="text-sm font-bold text-on-surface">
                  {preflight.credits_available} credits
                </span>
              </div>
              <div className="w-px h-5 bg-outline/30" />
              <div className="flex items-center gap-2">
                <Clock size={14} className="text-on-surface-variant" />
                <span className="text-sm font-medium text-on-surface-variant">
                  ~{Math.floor(preflight.minutes_available)} min available
                </span>
              </div>
            </div>
          )}

          {/* Compatibility Note */}
          <div className="flex items-center gap-2 px-4 py-2 bg-amber-50 border border-amber-200/50 rounded-lg">
            <Volume2 size={14} className="text-amber-600 shrink-0" />
            <span className="text-xs font-medium text-amber-700">
              System audio capture requires Chrome or Edge on desktop
            </span>
          </div>

          {/* Start Button */}
          {preflight?.can_start ? (
            <button
              onClick={start}
              disabled={status === 'preflight'}
              className="flex items-center gap-3 px-8 py-4 bg-gradient-to-r from-rose-500 to-pink-600 hover:from-rose-600 hover:to-pink-700 text-white text-base font-bold rounded-2xl shadow-lg shadow-rose-500/25 hover:shadow-xl hover:shadow-rose-500/30 hover:-translate-y-0.5 transition-all duration-300 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <div className="w-8 h-8 rounded-full bg-white/20 flex items-center justify-center">
                <Mic size={18} />
              </div>
              Start Live Session
            </button>
          ) : preflight?.reason ? (
            <div className="flex flex-col items-center gap-3">
              <p className="text-sm font-semibold text-on-surface-variant text-center">{preflight.reason}</p>
              {preflight.reason.includes('credits') && (
                <button
                  onClick={() => navigate('/pricing')}
                  className="flex items-center gap-2 px-5 py-2.5 bg-primary text-white text-sm font-bold rounded-xl hover:bg-primary/90 transition-colors"
                >
                  Get Credits <ChevronRight size={14} />
                </button>
              )}
              {preflight.reason.includes('plan') && (
                <button
                  onClick={() => navigate('/pricing')}
                  className="flex items-center gap-2 px-5 py-2.5 bg-primary text-white text-sm font-bold rounded-xl hover:bg-primary/90 transition-colors"
                >
                  Upgrade Plan <ChevronRight size={14} />
                </button>
              )}
            </div>
          ) : (
            <div className="w-8 h-8 flex items-center justify-center">
              <Loader2 size={20} className="animate-spin text-on-surface-variant" />
            </div>
          )}
        </div>
      )}

      {/* ── REQUESTING PERMISSIONS ── */}
      {status === 'requesting_permissions' && (
        <div className="bg-white border border-outline/30 rounded-2xl p-12 flex flex-col items-center gap-4 shadow-[0_2px_10px_rgba(0,0,0,0.02)]">
          <div className="w-16 h-16 rounded-2xl bg-primary/10 flex items-center justify-center animate-pulse">
            <Mic size={28} className="text-primary" />
          </div>
          <h3 className="text-lg font-bold text-on-surface">Requesting Audio Access</h3>
          <p className="text-sm text-on-surface-variant font-medium text-center max-w-sm">
            Please select the tab or screen you want to capture, then allow microphone access.
          </p>
        </div>
      )}

      {/* ── CONNECTING ── */}
      {status === 'connecting' && (
        <div className="bg-white border border-outline/30 rounded-2xl p-12 flex flex-col items-center gap-4 shadow-[0_2px_10px_rgba(0,0,0,0.02)]">
          <Loader2 size={32} className="animate-spin text-primary" />
          <h3 className="text-lg font-bold text-on-surface">Connecting...</h3>
          <p className="text-sm text-on-surface-variant font-medium">
            Setting up your live transcription session
          </p>
        </div>
      )}

      {/* ── RECORDING ── */}
      {(status === 'recording' || status === 'stopping') && (
        <>
          {/* Recording Header Bar */}
          <div className="bg-white border border-outline/30 rounded-2xl p-5 shadow-[0_2px_10px_rgba(0,0,0,0.02)]">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-4">
                {/* Recording indicator */}
                <div className="flex items-center gap-2">
                  <span className="relative flex h-3 w-3">
                    <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-rose-400 opacity-75"></span>
                    <span className="relative inline-flex rounded-full h-3 w-3 bg-rose-500"></span>
                  </span>
                  <span className="text-sm font-bold text-rose-600 uppercase tracking-wider">
                    {status === 'stopping' ? 'Saving...' : 'Recording'}
                  </span>
                </div>

                {/* Timer */}
                <div className="text-2xl font-mono font-bold text-on-surface tabular-nums">
                  {formatTime(elapsed)}
                </div>
              </div>

              <div className="flex items-center gap-3">
                {/* Credit info */}
                {creditInfo && (
                  <div className="flex items-center gap-3 px-4 py-2 bg-surface-container rounded-xl text-xs font-semibold">
                    <div className="flex items-center gap-1.5">
                      <Zap size={12} className="text-primary fill-primary" />
                      <span className="text-on-surface">{creditInfo.creditsUsed} used</span>
                    </div>
                    <div className="w-px h-4 bg-outline/30" />
                    <span className="text-on-surface-variant">
                      {creditInfo.creditsRemaining} remaining
                    </span>
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Credit Warning Banner */}
          {latestWarning && Date.now() - latestWarning.timestamp < 60000 && (
            <div className={`flex items-center gap-3 px-4 py-3 rounded-xl border text-sm font-semibold ${
              latestWarning.type === 'credit_depleted'
                ? 'bg-error/5 border-error/20 text-error'
                : latestWarning.type === 'credit_consumed'
                  ? 'bg-primary/5 border-primary/20 text-primary'
                  : 'bg-amber-50 border-amber-200/50 text-amber-700'
            }`}>
              <AlertTriangle size={16} className="shrink-0" />
              <span>{latestWarning.message}</span>
            </div>
          )}

          {/* Transcript Area */}
          <div className="bg-white border border-outline/30 rounded-2xl shadow-[0_2px_10px_rgba(0,0,0,0.02)] flex flex-col">
            <div className="px-5 py-3 border-b border-outline/20 flex items-center justify-between">
              <h3 className="text-sm font-bold text-on-surface">Live Transcript</h3>
              <span className="text-xs font-semibold text-on-surface-variant">
                {segments.length} segment{segments.length !== 1 ? 's' : ''}
              </span>
            </div>
            
            <div className="max-h-[400px] overflow-y-auto p-5">
              {segments.length === 0 ? (
                <div className="flex flex-col items-center justify-center py-12 gap-3">
                  <div className="w-12 h-12 rounded-full bg-surface-container flex items-center justify-center">
                    <Mic size={20} className="text-on-surface-variant" />
                  </div>
                  <p className="text-sm text-on-surface-variant font-medium">
                    Listening... Start speaking or play your meeting audio
                  </p>
                  <div className="flex items-center gap-1">
                    <span className="w-1 h-3 bg-primary/40 rounded-full animate-pulse" style={{ animationDelay: '0ms' }} />
                    <span className="w-1 h-4 bg-primary/60 rounded-full animate-pulse" style={{ animationDelay: '150ms' }} />
                    <span className="w-1 h-5 bg-primary/80 rounded-full animate-pulse" style={{ animationDelay: '300ms' }} />
                    <span className="w-1 h-4 bg-primary/60 rounded-full animate-pulse" style={{ animationDelay: '450ms' }} />
                    <span className="w-1 h-3 bg-primary/40 rounded-full animate-pulse" style={{ animationDelay: '600ms' }} />
                  </div>
                </div>
              ) : (
                <div className="flex flex-col gap-3">
                  {segments.map((seg: LiveSegment, i: number) => (
                    <div key={i} className="flex gap-3 group">
                      <span className="text-[11px] font-mono font-semibold text-on-surface-variant/60 pt-0.5 shrink-0 tabular-nums">
                        {formatTimestamp(seg.start)}
                      </span>
                      <p className="text-[14px] text-on-surface leading-relaxed font-medium">
                        {seg.text}
                      </p>
                    </div>
                  ))}
                  <div ref={transcriptEndRef} />
                </div>
              )}
            </div>
          </div>

          {/* Action Buttons */}
          <div className="flex items-center justify-center gap-4">
            <button
              onClick={stop}
              disabled={status === 'stopping'}
              className="flex items-center gap-2.5 px-6 py-3 bg-rose-500 hover:bg-rose-600 text-white text-sm font-bold rounded-xl shadow-lg shadow-rose-500/25 hover:shadow-xl transition-all disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {status === 'stopping' ? (
                <>
                  <Loader2 size={16} className="animate-spin" />
                  Saving...
                </>
              ) : (
                <>
                  <Square size={14} className="fill-white" />
                  Stop & Save
                </>
              )}
            </button>
          </div>
        </>
      )}

      {/* ── COMPLETE ── */}
      {status === 'complete' && completedTaskId && (
        <div className="bg-white border border-outline/30 rounded-2xl p-12 flex flex-col items-center gap-4 shadow-[0_2px_10px_rgba(0,0,0,0.02)]">
          <div className="w-16 h-16 rounded-2xl bg-emerald-100 flex items-center justify-center">
            <svg className="w-8 h-8 text-emerald-600" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={3}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
            </svg>
          </div>
          <h3 className="text-lg font-bold text-on-surface">Transcript Saved!</h3>
          <p className="text-sm text-on-surface-variant font-medium">
            {creditInfo?.creditsUsed} credit{creditInfo?.creditsUsed !== 1 ? 's' : ''} used · {formatTime(elapsed)} recorded
          </p>
          <p className="text-xs text-on-surface-variant">
            Redirecting to your transcript...
          </p>
          <Loader2 size={16} className="animate-spin text-primary" />
        </div>
      )}

    </div>
  );
}
