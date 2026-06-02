import { useEffect, useRef, useState } from 'react';
import { useNavigate, useBlocker } from 'react-router-dom';
import { Mic, Radio, Square, Loader2, AlertTriangle, Zap, Clock, ChevronRight, Volume2 } from 'lucide-react';
import { useLiveTranscription, LiveSegment } from '../hooks/useLiveTranscription';

function formatTime(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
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
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const hasCheckedRef = useRef(false);
  const [speakerNames, setSpeakerNames] = useState<Record<string, string>>({});
  const [speakerAliases, setSpeakerAliases] = useState<Record<string, string>>({});
  const [mergePrompt, setMergePrompt] = useState<{fromSpk: string, toSpk: string, name: string} | null>(null);
  const [editingSpeaker, setEditingSpeaker] = useState<string | null>(null);
  const [editValue, setEditValue] = useState('');
  const [activeSpeaker, setActiveSpeaker] = useState<string | null>(null);
  const activeSpeakerTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Visual-only overrides: maps segment index → overridden speaker letter.
  // Only affects transcript grouping, NOT detected voices or future detection.
  const [blockOverrides, setBlockOverrides] = useState<Record<number, string>>({});
  const [mobileTab, setMobileTab] = useState<'transcript' | 'details'>('transcript');

  const getEffectiveSpeaker = (spk: string | null) => {
    if (!spk) return null;
    let current = spk;
    while (speakerAliases[current]) {
      current = speakerAliases[current];
    }
    return current;
  };

  const getSpeakerDisplayName = (spk: string | null) => {
    const effectiveSpk = getEffectiveSpeaker(spk);
    if (!effectiveSpk) return 'Unknown Speaker';
    if (speakerNames[effectiveSpk]) return speakerNames[effectiveSpk];
    return `Speaker ${effectiveSpk.charCodeAt(0) - 64}`;
  };

  const getSpeakerInitials = (spk: string | null) => {
    const effectiveSpk = getEffectiveSpeaker(spk);
    if (!effectiveSpk) return 'S?';
    if (speakerNames[effectiveSpk]) {
      const parts = speakerNames[effectiveSpk].trim().split(/\s+/);
      return parts.length >= 2
        ? (parts[0][0] + parts[1][0]).toUpperCase()
        : speakerNames[effectiveSpk].slice(0, 2).toUpperCase();
    }
    return `S${effectiveSpk.charCodeAt(0) - 64}`;
  };

  const handleRenameSubmit = (spk: string, newName: string) => {
    if (!newName.trim()) {
      setEditingSpeaker(null);
      return;
    }
    const cleanName = newName.trim();
    
    const uniqueSpeakers = Array.from(new Set(segments.map(s => getEffectiveSpeaker(s.speaker)).filter(Boolean))) as string[];
    let matchSpk: string | null = null;
    
    for (const otherSpk of uniqueSpeakers) {
      if (otherSpk === spk) continue;
      const otherName = getSpeakerDisplayName(otherSpk);
      if (otherName.toLowerCase() === cleanName.toLowerCase() || `Speaker ${otherSpk.charCodeAt(0) - 64}`.toLowerCase() === cleanName.toLowerCase()) {
        matchSpk = otherSpk;
        break;
      }
    }

    if (matchSpk) {
      setMergePrompt({ fromSpk: spk, toSpk: matchSpk, name: cleanName });
      setEditingSpeaker(null);
      return;
    }

    setSpeakerNames(prev => ({ ...prev, [spk]: cleanName }));
    setEditingSpeaker(null);
  };

  // Run preflight check on mount
  useEffect(() => {
    if (!hasCheckedRef.current) {
      hasCheckedRef.current = true;
      checkPreflight();
    }
  }, [checkPreflight]);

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

  // Track active speaker with a 4-second decay so "Speaking..." persists
  useEffect(() => {
    if (segments.length === 0) return;
    const interimSeg = segments.find(s => (s as any)._interim);
    const lastFinal = [...segments].reverse().find(s => !(s as any)._interim);
    const currentSpk = interimSeg?.speaker || lastFinal?.speaker || null;

    if (currentSpk) {
      setActiveSpeaker(currentSpk);
      // Clear any existing decay timer
      if (activeSpeakerTimerRef.current) {
        clearTimeout(activeSpeakerTimerRef.current);
      }
      // Set a decay timer — after 4s of no new segments, clear
      activeSpeakerTimerRef.current = setTimeout(() => {
        setActiveSpeaker(null);
      }, 4000);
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
        ? !window.confirm('You are currently recording. Leaving will stop and discard your session. Leave anyway?')
        : false
  );

  const latestWarning = warnings.length > 0 ? warnings[warnings.length - 1] : null;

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
                // Apply block overrides to create final segments for saving
                const finalSegments = segments.map((seg, idx) => {
                  const override = blockOverrides[idx];
                  if (override) {
                    return { ...seg, speaker: override };
                  }
                  return seg;
                }).filter(s => !(s as any)._interim);
                stop(speakerNames, finalSegments);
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
                  onClick={start}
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
          
          {/* Mobile Tabs */}
          <div className="flex lg:hidden bg-surface-container p-1 shrink-0 border-b border-outline/30">
            <button
              onClick={() => setMobileTab('transcript')}
              className={`flex-1 py-2 text-[13px] font-bold transition-all ${mobileTab === 'transcript' ? 'bg-primary/10 text-primary border-b-2 border-primary' : 'text-on-surface-variant'}`}
            >
              Transcript
            </button>
            <button
              onClick={() => setMobileTab('details')}
              className={`flex-1 py-2 text-[13px] font-bold transition-all ${mobileTab === 'details' ? 'bg-primary/10 text-primary border-b-2 border-primary' : 'text-on-surface-variant'}`}
            >
              Speakers & Details
            </button>
          </div>

          <div className="w-full h-full flex flex-col lg:flex-row gap-6 p-4 md:p-5 min-h-0">
            
            {/* Left Column (Transcript) */}
            <div ref={scrollContainerRef} className={`flex-1 overflow-y-auto pr-2 pb-20 space-y-4 scrollbar-thin ${mobileTab !== 'transcript' ? 'hidden lg:block' : 'block'}`}>
              {/* Warnings */}
              {warnings.length > 0 && (
                <div className="mb-4 space-y-2">
                  {warnings.map((w, i) => (
                    <div key={i} className="px-4 py-2 rounded-lg bg-yellow-500/10 border border-yellow-500/20 text-[13px] text-yellow-600">
                      {w.message}
                    </div>
                  ))}
                </div>
              )}

              {segments.length === 0 ? (
                <div className="flex items-center justify-center h-32">
                  <p className="text-[13px] text-on-surface-variant animate-pulse">Listening...</p>
                </div>
              ) : (() => {
                // Group consecutive finals by speaker, interleave with interim
                // Use blockOverrides for visual speaker (transcript view)
                // but raw speaker stays intact for detection
                const groups: { speaker: string | null; texts: string[]; elapsed: number; startIndex: number; endIndex: number }[] = [];
                segments.forEach((seg, idx) => {
                  if ((seg as any)._interim) return;
                  const rawSpk = seg.speaker || null;
                  const overriddenSpk = blockOverrides[idx] || rawSpk;
                  const spk = getEffectiveSpeaker(overriddenSpk);
                  const last = groups[groups.length - 1];
                  if (last && last.speaker === spk) {
                    last.texts.push(seg.text);
                    last.endIndex = idx;
                  } else {
                    groups.push({ speaker: spk, texts: [seg.text], elapsed: seg.elapsed ?? seg.start ?? 0, startIndex: idx, endIndex: idx });
                  }
                });

                const interimSeg = segments.find(s => (s as any)._interim);
                const interimEffectiveSpk = interimSeg ? getEffectiveSpeaker(interimSeg.speaker || null) : null;
                const activeSpeaker = interimEffectiveSpk || (groups.length > 0 ? groups[groups.length - 1].speaker : null);

                // Speaker color mappings (text colors only)
                const speakerColors: Record<string, string> = {
                  'A': 'text-blue-600',
                  'B': 'text-purple-600',
                  'C': 'text-green-600',
                  'D': 'text-orange-600',
                  'E': 'text-pink-600',
                };

                const getSpkColor = (spk: string | null) => spk && speakerColors[spk] ? speakerColors[spk] : 'text-primary';

                return (
                  <>
                    {groups.map((group, i) => {
                      const isLast = i === groups.length - 1;
                      const hasInterimHere = isLast && interimSeg && (interimEffectiveSpk === group.speaker || !interimEffectiveSpk);

                      return (
                        <div key={i} className="flex gap-5 py-4">
                          {/* Left — Speaker label + timestamp */}
                          <div className="shrink-0 w-24 text-left pt-0.5 space-y-0.5 relative group/spk">
                            <div className={`text-[11px] font-bold uppercase tracking-wider ${getSpkColor(group.speaker)}`}>
                              {getSpeakerDisplayName(group.speaker)}
                            </div>
                            <div className="text-[11px] font-mono text-on-surface-variant flex items-center justify-between pr-2">
                              <span>{formatTimestamp(group.elapsed)}</span>
                              {i > 0 && groups[i - 1].speaker !== group.speaker && (
                                <button
                                  onClick={() => {
                                    if (groups[i - 1].speaker) {
                                      setBlockOverrides(prev => {
                                        const next = { ...prev };
                                        for (let idx = group.startIndex; idx <= group.endIndex; idx++) {
                                          next[idx] = groups[i - 1].speaker as string;
                                        }
                                        return next;
                                      });
                                    }
                                  }}
                                  title={`Merge with ${getSpeakerDisplayName(groups[i - 1].speaker)}`}
                                  className="p-0.5 rounded hover:bg-surface-container opacity-0 group-hover/spk:opacity-100 transition-opacity text-primary"
                                >
                                  ↑
                                </button>
                              )}
                            </div>
                          </div>
                          {/* Right — Text */}
                          <p className="text-[15px] text-on-surface leading-7 flex-1">
                            {group.texts.join(' ')}
                            {hasInterimHere && (
                              <span className="text-on-surface-variant italic opacity-60 ml-1">
                                {interimSeg.text}
                              </span>
                            )}
                          </p>
                        </div>
                      );
                    })}
                    
                    {/* If interim belongs to a completely new speaker not yet in groups, or first utterance */}
                    {interimSeg && (!groups.length || (interimEffectiveSpk && interimEffectiveSpk !== groups[groups.length - 1].speaker)) && (
                      <div className="flex gap-5 py-4">
                        <div className="shrink-0 w-24 text-left pt-0.5 space-y-0.5">
                          <div className={`text-[11px] font-bold uppercase tracking-wider ${getSpkColor(interimEffectiveSpk || null)}`}>
                            {getSpeakerDisplayName(interimEffectiveSpk || null)}
                          </div>
                          <div className="text-[11px] font-mono text-on-surface-variant">
                            {formatTimestamp(interimSeg.elapsed ?? elapsed)}
                          </div>
                        </div>
                        <p className="text-[15px] text-on-surface-variant italic opacity-60 leading-7 flex-1">
                          {interimSeg.text}
                        </p>
                      </div>
                    )}
                  </>
                );
              })()}
              <div ref={transcriptEndRef} className="h-4" />
            </div>

            {/* Right Column (Sidebar) */}
            <div className={`w-full lg:w-[300px] shrink-0 flex-col gap-5 overflow-y-auto pb-6 scrollbar-none ${mobileTab !== 'details' ? 'hidden lg:flex' : 'flex'}`}>
              
              {/* SESSION DETAILS */}
              <div className="p-5 rounded-xl border border-outline/20 bg-surface">
                <h3 className="text-[11px] font-bold text-on-surface-variant uppercase tracking-wider mb-4">Session Details</h3>
                <div className="space-y-4">
                  <div>
                    <p className="text-[12px] text-on-surface-variant mb-1">Language</p>
                    <div className="flex items-center gap-2 text-[13px] text-on-surface font-medium">
                      <span>🌐</span> English (US)
                    </div>
                  </div>
                </div>
              </div>

              {/* DETECTED VOICES */}
              <div className="p-5 rounded-xl border border-outline/20 bg-surface">
                <div className="flex items-center justify-between mb-4">
                  <h3 className="text-[11px] font-bold text-on-surface-variant uppercase tracking-wider">Detected Voices</h3>
                  {(() => {
                    const activeCount = Array.from(new Set(segments.map(s => getEffectiveSpeaker(s.speaker)).filter(Boolean))).length;
                    return (
                      <div className="w-5 h-5 rounded-full bg-primary/10 flex items-center justify-center text-[11px] text-primary font-bold">
                        {activeCount}
                      </div>
                    );
                  })()}
                </div>
                
                <div className="space-y-4">
                  {(() => {
                    const allRawSpeakers = Array.from(new Set(segments.map(s => s.speaker).filter(Boolean))) as string[];
                    const activeRawSpk = activeSpeaker;
                    
                    const speakerStyles: Record<string, string> = {
                      'A': 'bg-blue-500/10 text-blue-600 border-blue-500/20',
                      'B': 'bg-purple-500/10 text-purple-600 border-purple-500/20',
                      'C': 'bg-green-500/10 text-green-600 border-green-500/20',
                      'D': 'bg-orange-500/10 text-orange-600 border-orange-500/20',
                      'E': 'bg-pink-500/10 text-pink-600 border-pink-500/20',
                    };
                    const getSpkStyle = (spk: string) => speakerStyles[spk] || 'bg-primary/10 text-primary border-primary/20';
                    const getSpkInit = (spk: string) => `S${spk.charCodeAt(0) - 64}`;

                    if (allRawSpeakers.length === 0) {
                      return (
                        <p className="text-[13px] text-on-surface-variant italic text-center py-2">
                          Waiting for speech...
                        </p>
                      );
                    }

                    return allRawSpeakers.map((spk) => {
                      const isMerged = !!speakerAliases[spk];
                      const effectiveSpk = getEffectiveSpeaker(spk);

                      if (isMerged) {
                        return (
                          <div key={spk} className="flex items-center justify-between group opacity-60 hover:opacity-100 transition-opacity">
                            <div className="flex items-center gap-2">
                              <div>
                                <p className="text-[14px] font-semibold text-on-surface line-through">
                                  {`Speaker ${spk.charCodeAt(0) - 64}`}
                                </p>
                                {spk === activeRawSpk ? (
                                  <p className="text-[12px] text-green-500 flex items-center gap-1.5 mt-0.5">
                                    <span className="w-1.5 h-1.5 rounded-full bg-green-500 animate-pulse" /> Speaking...
                                  </p>
                                ) : (
                                  <p className="text-[12px] text-on-surface-variant mt-0.5">
                                    Merged into {getSpeakerDisplayName(effectiveSpk)}
                                  </p>
                                )}
                              </div>
                            </div>
                            <button
                              onClick={() => {
                                setSpeakerAliases(prev => {
                                  const next = { ...prev };
                                  delete next[spk];
                                  return next;
                                });
                                setSpeakerNames(prev => {
                                  const next = { ...prev };
                                  delete next[spk];
                                  return next;
                                });
                              }}
                              className="text-[12px] font-semibold text-primary opacity-0 group-hover:opacity-100 transition-opacity"
                            >
                              Undo Merge
                            </button>
                          </div>
                        );
                      }

                      return (
                        <div key={spk} className="flex items-center justify-between group">
                          <div className="flex items-center gap-2">
                            <div>
                              {editingSpeaker === spk ? (
                              <form
                                onSubmit={(e) => {
                                  e.preventDefault();
                                  handleRenameSubmit(spk, editValue);
                                }}
                                className="flex items-center gap-1.5"
                              >
                                <input
                                  autoFocus
                                  type="text"
                                  value={editValue}
                                  onChange={(e) => setEditValue(e.target.value)}
                                  onBlur={() => handleRenameSubmit(spk, editValue)}
                                  placeholder={`Speaker ${spk.charCodeAt(0) - 64}`}
                                  className="w-[130px] text-[13px] font-semibold text-on-surface bg-surface-container border border-primary/40 rounded-md px-2 py-0.5 outline-none focus:ring-1 focus:ring-primary/50"
                                />
                              </form>
                            ) : (
                              <p className="text-[14px] font-semibold text-on-surface">{getSpeakerDisplayName(spk)}</p>
                            )}
                            {spk === activeRawSpk ? (
                              <p className="text-[12px] text-green-500 flex items-center gap-1.5 mt-0.5">
                                <span className="w-1.5 h-1.5 rounded-full bg-green-500 animate-pulse" /> Speaking...
                              </p>
                            ) : (
                              <p className="text-[12px] text-on-surface-variant mt-0.5">Detected</p>
                            )}
                          </div>
                        </div>
                        {editingSpeaker !== spk && (
                          <button
                            onClick={() => {
                              setEditingSpeaker(spk);
                              setEditValue(speakerNames[spk] || '');
                            }}
                            className="text-[12px] font-semibold text-primary opacity-0 group-hover:opacity-100 transition-opacity"
                          >
                            {speakerNames[spk] ? 'Rename' : 'Identify'}
                          </button>
                        )}
                      </div>
                    );
                  });
                })()}
                </div>
              </div>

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

      {/* ── MERGE PROMPT MODAL ── */}
      {mergePrompt && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
          <div className="bg-surface rounded-2xl p-6 shadow-xl max-w-sm w-full border border-outline/20">
            <h3 className="text-[18px] font-semibold text-on-surface mb-2">Merge Speakers?</h3>
            <p className="text-[14px] text-on-surface-variant mb-6">
              You renamed this to <strong>{mergePrompt.name}</strong>, which already exists. 
              Do you want to merge these speakers into one?
            </p>
            <div className="flex items-center justify-end gap-3">
              <button
                onClick={() => setMergePrompt(null)}
                className="text-[13px] px-4 py-2 font-medium text-on-surface-variant hover:text-on-surface transition-colors rounded-lg hover:bg-surface-container"
              >
                Cancel
              </button>
              <button
                onClick={() => {
                  setSpeakerNames(prev => ({ ...prev, [mergePrompt.fromSpk]: mergePrompt.name }));
                  setMergePrompt(null);
                }}
                className="text-[13px] px-4 py-2 font-medium bg-surface-container-high text-on-surface rounded-lg hover:bg-surface-container-highest transition-colors"
              >
                Keep Separate
              </button>
              <button
                onClick={() => {
                  setSpeakerAliases(prev => ({ ...prev, [mergePrompt.fromSpk]: mergePrompt.toSpk }));
                  setSpeakerNames(prev => ({ 
                    ...prev, 
                    [mergePrompt.fromSpk]: mergePrompt.name, 
                    [mergePrompt.toSpk]: mergePrompt.name 
                  }));
                  setMergePrompt(null);
                }}
                className="text-[13px] px-4 py-2 font-medium bg-primary text-on-primary rounded-lg hover:bg-primary/90 transition-colors"
              >
                Merge Speakers
              </button>
            </div>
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
