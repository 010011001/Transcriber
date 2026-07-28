import { useState, useRef, useCallback, useEffect } from 'react';
import { api, fetchWsTicket } from '../lib/api';
import { useLocalRecording, UseLocalRecordingReturn } from './useLocalRecording';
import type { AssistantMode } from '../types/assistant';
import { micErrorMessage } from '../lib/mic';

// Whether the browser can capture tab/system audio via getDisplayMedia.
// Feature-detect rather than UA-sniff: real desktops expose getDisplayMedia
// (so the tab/screen-audio picker shows), while mobile Chrome/Safari genuinely
// don't. UA regexes false-positive on touch laptops and under DevTools device
// emulation, which wrongly hid the picker on desktop. When display capture is
// unavailable (phones), we fall through to mic-only + 16kHz worklet resample.
const CAN_CAPTURE_DISPLAY = typeof navigator !== 'undefined' &&
  !!navigator.mediaDevices &&
  typeof navigator.mediaDevices.getDisplayMedia === 'function';

export interface LiveSegment {
  start: number;
  end: number;
  text: string;
  elapsed?: number;
  _interim?: boolean;
}

export interface CreditInfo {
  creditsUsed: number;
  creditsRemaining: number;
  minutesPerCredit: number;
  /** Pool paying for the current block (2026-07-16 model); legacy values
   * kept for sessions started before the redeploy. */
  creditType: 'trial' | 'sub' | 'addon' | 'free' | 'basic' | 'pro';
}

export type LiveStatus =
  | 'idle'
  | 'preflight'
  | 'requesting_permissions'
  | 'connecting'
  | 'recording'
  | 'stopping'
  | 'complete'
  | 'error';

export interface CreditWarning {
  id: number;
  message: string;
  type: 'credit_warning' | 'credit_consumed' | 'credit_depleted';
  timestamp: number;
}

export interface PreflightResult {
  can_start: boolean;
  reason: string | null;
  // Present when the user has a live session that dropped and is still within
  // its grace window — the UI offers to resume it or stop it to start fresh.
  resumable_session_id?: string | null;
  // Seconds since the dropped session was last heard from; the UI tiers its
  // offer on this (fresh drop -> Resume; older -> save & start new).
  resumable_seconds_ago?: number | null;
  // The dropped session's assistant mode (fallback when localStorage is gone).
  resumable_coach_mode?: string;
  credits_available: number;
  credit_type: string;
  minutes_available: number;
  minutes_per_credit: number;
  active_sessions: number;
  max_sessions: number;
  tier: string;
}

export interface Suggestion {
  id: number;
  category: 'suggested_answer' | 'listen_for' | 'objection' | 'talking_point';
  text: string;
  timestamp: number;
}

// Live Translator (Feature 1): one translated segment pushed from the server.
export interface Translation {
  id: number;
  sourceText: string;
  translatedText: string;
  sourceLang: string;
  targetLang: string;
  timestamp: number;
}

export interface UseLiveTranscriptionResult {
  status: LiveStatus;
  segments: LiveSegment[];
  elapsed: number;
  creditInfo: CreditInfo | null;
  warnings: CreditWarning[];
  suggestions: Suggestion[];
  translations: Translation[];
  error: string | null;
  completedTaskId: string | null;
  preflight: PreflightResult | null;
  localRecording: UseLocalRecordingReturn;
  checkPreflight: () => Promise<PreflightResult | null>;
  start: (
    saveLocally: boolean,
    assistantMode?: AssistantMode,
    assistantProfileId?: string | null,
    sourceLang?: string,
    targetLang?: string,
    sourceLangCode?: string,
    // Resume a dropped session (from preflight.resumable_session_id) instead
    // of creating a new one — same credits, same transcript, same clock.
    resumeSessionId?: string | null,
    // Spoken language for plain transcript / coach modes (AAI-6 only; the
    // server falls back to English for anything else). '' = English default.
    transcriptLangCode?: string,
  ) => Promise<void>;
  stop: () => void;
  // Finalize an orphaned (dropped) session so the user can start fresh. Returns
  // true on success; the caller then re-runs preflight.
  stopOrphaned: () => Promise<boolean>;
}

export function useLiveTranscription(): UseLiveTranscriptionResult {
  const [status, setStatus] = useState<LiveStatus>('idle');
  const [segments, setSegments] = useState<LiveSegment[]>([]);
  const [elapsed, setElapsed] = useState(0);
  const [creditInfo, setCreditInfo] = useState<CreditInfo | null>(null);
  const [warnings, setWarnings] = useState<CreditWarning[]>([]);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [translations, setTranslations] = useState<Translation[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [completedTaskId, setCompletedTaskId] = useState<string | null>(null);
  const [preflight, setPreflight] = useState<PreflightResult | null>(null);
  const suggestionIdRef = useRef(0);

  const localRecording = useLocalRecording();

  const wsRef = useRef<WebSocket | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const recordingStreamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const chunkTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const startTimeRef = useRef<number>(0);
  const warningIdRef = useRef(0);

  // Mirror `status` into a ref so async callbacks (ws.onclose, track.onended,
  // the audio watchdog) always read the CURRENT status. Reading `status`
  // directly inside those handlers captured a stale value (the handlers are
  // created in `start`, whose deps don't include `status`), which is why a
  // dropped session never surfaced "Connection lost" and just froze.
  const statusRef = useRef<LiveStatus>(status);
  useEffect(() => { statusRef.current = status; }, [status]);

  // Tracks the last time the audio worklet produced PCM data. The watchdog
  // compares against this to detect a silently-dead capture device.
  const lastAudioTsRef = useRef<number>(0);
  const audioWatchdogRef = useRef<ReturnType<typeof setInterval> | null>(null);
  // Guards against handleAudioLost firing more than once per session.
  const audioLostRef = useRef<boolean>(false);
  // Tracks the last time ANY message arrived FROM the server (transcript,
  // partial, or the periodic ping). If this goes stale while we're recording,
  // the socket is half-open (e.g. WiFi dropped) even though the browser never
  // fired onclose — the connection watchdog then forces a reconnect.
  const lastServerMsgRef = useRef<number>(0);
  const connWatchdogRef = useRef<ReturnType<typeof setInterval> | null>(null);
  // Safety timeout for Stop & Save: if the server never confirms (e.g. api is
  // down during a deploy), we must not hang on "Saving…" forever.
  const stoppingTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // ── Reconnect state (Part C) ──
  // session_id from the server's `ready` — needed to RESUME the same session.
  const sessionIdRef = useRef<string | null>(null);
  // coach config captured at start, replayed on the resume `start` message.
  const coachCfgRef = useRef<{
    mode: AssistantMode; profileId: string | null;
    sourceLang: string; targetLang: string; sourceLangCode: string;
    transcriptLangCode: string;
  }>({
    mode: 'off', profileId: null, sourceLang: '', targetLang: '', sourceLangCode: '',
    transcriptLangCode: '',
  });
  const translationIdRef = useRef(0);
  const reconnectAttemptsRef = useRef<number>(0);
  const reconnectingRef = useRef<boolean>(false);
  const reconnectDeadlineRef = useRef<number>(0);
  // Keep retrying for ~5 min — matched to the server's STALE_SESSION_GRACE_SEC
  // and the session TTL. A disconnect doesn't mean a fast reconnect (tunnel,
  // elevator, brief outage), so we stay patient. Beyond this the server's sweep
  // finalizes (saves) the session, so retrying longer is pointless.
  const RECONNECT_WINDOW_MS = 300000;  // 5 minutes
  // Stable handle to the latest processPayload (defined inside start) so the
  // reconnect handler can dispatch server messages without a stale closure.
  const processPayloadRef = useRef<(data: any) => void>(() => {});

  // Clean up on unmount
  useEffect(() => {
    return () => {
      cleanup();
    };
  }, []);

  const cleanup = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (chunkTimerRef.current) {
      clearInterval(chunkTimerRef.current);
      chunkTimerRef.current = null;
    }
    if (audioWatchdogRef.current) {
      clearInterval(audioWatchdogRef.current);
      audioWatchdogRef.current = null;
    }
    if (connWatchdogRef.current) {
      clearInterval(connWatchdogRef.current);
      connWatchdogRef.current = null;
    }
    if (stoppingTimeoutRef.current) {
      clearTimeout(stoppingTimeoutRef.current);
      stoppingTimeoutRef.current = null;
    }

    // We delegate MediaRecorder logic to useLocalRecording hook, so we don't manage recorderRef here.
    
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(t => t.stop());
      streamRef.current = null;
    }
    if (recordingStreamRef.current) {
      recordingStreamRef.current.getTracks().forEach(t => t.stop());
      recordingStreamRef.current = null;
    }
    // Clean up AudioContext nodes
    try {
      const ctx = (wsRef as any)?._audioContext;
      const proc = (wsRef as any)?._processor;
      const src = (wsRef as any)?._source;
      const url = (wsRef as any)?._workletUrl;
      if (proc) proc.disconnect();
      if (src) src.disconnect();
      if (ctx && ctx.state !== 'closed') ctx.close();
      if (url) URL.revokeObjectURL(url);
    } catch {}
    if (wsRef.current) {
      try { wsRef.current.close(); } catch {}
      wsRef.current = null;
    }
  }, []);

  // ── Stop & Save safety net ──────────────────────────────────────────
  // Re-armed on EVERY server message while stopping, and generous, because the
  // server's shutdown is genuinely slow on a translator session: Whisper tail
  // flush -> the accumulator's forced translate -> content-type detection ->
  // Supabase write. Measured in prod at 14s, 24s, 30s and once 73s.
  //
  // This used to be a flat 10s armed once. The server was still working, but
  // the client gave up, showed a RED ERROR, and closed the socket — after
  // which the server's own sends died with `Cannot call "send" once a close
  // message has been sent`. The transcript saved correctly every time, so the
  // user got an error message for a successful save. Any sign of life from the
  // server now pushes the deadline out; it only fires if the server really has
  // gone quiet.
  const STOPPING_TIMEOUT_MS = 45000;
  const armStoppingTimeout = useCallback(() => {
    if (stoppingTimeoutRef.current) clearTimeout(stoppingTimeoutRef.current);
    stoppingTimeoutRef.current = setTimeout(() => {
      if (statusRef.current === 'stopping') {
        setError('Saved on the server — your transcript will appear in Transcripts shortly.');
        setStatus('error');
        cleanup();
      }
    }, STOPPING_TIMEOUT_MS);
  }, [cleanup]);

  // Called when the audio source dies mid-session — either a capture track
  // ends/mutes (device unplugged, tab-share stopped, OS audio device changed)
  // or the watchdog sees no PCM for too long. Surfaces a clear message and
  // tears the session down cleanly instead of letting it freeze silently.
  // The server auto-saves whatever was transcribed up to this point.
  const handleAudioLost = useCallback((reason: string) => {
    if (audioLostRef.current) return;            // fire once per session
    if (statusRef.current !== 'recording' && statusRef.current !== 'connecting') return;
    audioLostRef.current = true;
    console.error(`[LiveHook] Audio source lost: ${reason}`);
    // Tell the server to finalize/save before we tear down, best-effort.
    try {
      const w = wsRef.current;
      if (w && w.readyState === WebSocket.OPEN) {
        w.send(JSON.stringify({ type: 'stop' }));
      }
    } catch {}
    setError(
      'Audio source was lost (the microphone or shared tab stopped sending ' +
      'audio). Your transcript up to this point has been saved. Please start ' +
      'a new session to continue.'
    );
    setStatus('error');
    cleanup();
  }, [cleanup]);

  // ── Part C: auto-reconnect to the SAME session after an unexpected drop ──
  // Reuses the existing audio pipeline (the worklet sends via wsRef.current, so
  // swapping the socket is enough — no need to re-request mic/audio). Opens a
  // resume WS with a fresh token; the server re-attaches to the same session
  // (no new credit) and the transcript on screen is preserved. Bounded retries
  // with backoff; if all fail, surface "connection lost" and clean up.
  const reconnect = useCallback(async () => {
    if (reconnectingRef.current) return;          // single in-flight reconnect
    const sid = sessionIdRef.current;
    if (!sid) { return; }                          // nothing to resume
    if (statusRef.current !== 'recording') return; // only while recording
    if (audioLostRef.current) return;              // audio already gone — don't fight it

    reconnectingRef.current = true;
    // Keep trying until the ~90s window elapses (matched to the server grace),
    // not a fixed attempt count — so a 1-2 min outage is survivable as long as
    // the network returns before the server finalizes the session.
    if (!reconnectDeadlineRef.current) {
      reconnectDeadlineRef.current = Date.now() + RECONNECT_WINDOW_MS;
    }
    try {
      while (Date.now() < reconnectDeadlineRef.current) {
        reconnectAttemptsRef.current += 1;
        const attempt = reconnectAttemptsRef.current;
        const backoffMs = Math.min(1000 * 2 ** (attempt - 1), 8000); // 1,2,4,8,8…s
        const secsLeft = Math.max(0, Math.round((reconnectDeadlineRef.current - Date.now()) / 1000));
        setError(`Reconnecting… (retrying, ${secsLeft}s left)`);
        await new Promise((r) => setTimeout(r, backoffMs));

        // Bail out if the session ended or audio died while we waited.
        if (statusRef.current !== 'recording' || audioLostRef.current) break;

        // F-001: mint a fresh single-use ticket for THIS attempt. Tickets are
        // cheap (one XHR) and 30s-lived, so every retry needs its own; the
        // ticket XHR itself rides the auth cookie, and if the access cookie
        // expired mid-outage the centralized 401 interceptor refreshes ONCE.
        let ticket = '';
        try { ticket = await fetchWsTicket(); } catch {}
        if (!ticket) break;

        const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsHost = import.meta.env.VITE_API_URL
          ? new URL(import.meta.env.VITE_API_URL).host
          : window.location.host;
        const wsUrl = `${wsProtocol}//${wsHost}/ws/live?ticket=${encodeURIComponent(ticket)}`;

        const ok = await new Promise<boolean>((resolve) => {
          let settled = false;
          const ws = new WebSocket(wsUrl);
          const to = setTimeout(() => { if (!settled) { settled = true; try { ws.close(); } catch {} resolve(false); } }, 10000);
          ws.onopen = () => {
            ws.send(JSON.stringify({
              type: 'start',
              resume: true,
              session_id: sid,
              coach_mode: coachCfgRef.current.mode,
              coach_profile_id: coachCfgRef.current.profileId,
              source_lang: coachCfgRef.current.sourceLang,
              target_lang: coachCfgRef.current.targetLang,
              source_lang_code: coachCfgRef.current.sourceLangCode,
              transcript_lang_code: coachCfgRef.current.transcriptLangCode,
            }));
          };
          ws.onmessage = (event) => {
            try {
              const data = JSON.parse(event.data);
              if (data.type === 'ready') {
                if (settled) return;
                settled = true;
                clearTimeout(to);
                // Swap the live socket — the audio worklet reads wsRef.current,
                // so PCM resumes flowing immediately. Re-install ongoing handlers.
                wsRef.current = ws;
                lastServerMsgRef.current = Date.now();  // reset conn watchdog
                lastAudioTsRef.current = Date.now();    // reset audio watchdog too
                // CRITICAL: the browser SUSPENDS the AudioContext when the
                // network/tab changes (e.g. WiFi off). A suspended context stops
                // calling the worklet's process(), so NO PCM is produced and the
                // server sees silence → it closes → reconnect loops every 30s.
                // Resume it so audio actually flows again after reconnect.
                try {
                  const ctx = (wsRef as any)?._audioContext as AudioContext | undefined;
                  if (ctx && ctx.state === 'suspended') {
                    ctx.resume().catch(() => {});
                  }
                } catch { /* ignore */ }
                ws.onmessage = (e2) => {
                  try { processPayloadRef.current(JSON.parse(e2.data)); }
                  catch (err) { console.warn('[LiveHook] WS parse (resumed):', err); }
                };
                ws.onclose = () => {
                  if (statusRef.current === 'recording' && !audioLostRef.current) {
                    reconnect();   // dropped again → retry
                  }
                };
                ws.onerror = () => {};
                resolve(true);
              } else if (data.type === 'error') {
                if (settled) return;
                settled = true; clearTimeout(to); try { ws.close(); } catch {}
                resolve(false);
              }
            } catch { /* ignore */ }
          };
          ws.onerror = () => { if (!settled) { settled = true; clearTimeout(to); resolve(false); } };
          ws.onclose = () => { if (!settled) { settled = true; clearTimeout(to); resolve(false); } };
        });

        if (ok) {
          reconnectAttemptsRef.current = 0;     // success → reset counter
          reconnectDeadlineRef.current = 0;     // fresh 90s window for next drop
          setError(null);
          reconnectingRef.current = false;
          return;
        }
        // else loop and try again after backoff
      }

      // Window elapsed without reconnecting.
      reconnectDeadlineRef.current = 0;
      if (statusRef.current === 'recording') {
        setStatus('error');
        setError('Connection lost and could not reconnect. Your transcript has been saved automatically.');
        cleanup();
      }
    } finally {
      reconnectingRef.current = false;
    }
  }, [cleanup]);

  const checkPreflight = useCallback(async (): Promise<PreflightResult | null> => {
    try {
      setStatus('preflight');
      const res = await api.get('/api/live/preflight');
      setPreflight(res.data);
      setStatus('idle');
      return res.data;
    } catch (err: any) {
      console.error('[LiveHook] Preflight error:', err);
      setError('Failed to check session availability.');
      setStatus('error');
      return null;
    }
  }, []);

  // Finalize an orphaned (dropped) session so the user can start a new one.
  const stopOrphaned = useCallback(async (): Promise<boolean> => {
    try {
      await api.post('/api/live/stop-orphaned');
      return true;
    } catch (err: any) {
      console.error('[LiveHook] stop-orphaned error:', err);
      setError('Could not stop the previous session. Please try again.');
      return false;
    }
  }, []);

  const start = useCallback(async (
    saveLocally: boolean,
    assistantMode: AssistantMode = 'off',
    assistantProfileId: string | null = null,
    sourceLang: string = '',
    targetLang: string = '',
    sourceLangCode: string = '',
    resumeSessionId: string | null = null,
    transcriptLangCode: string = '',
  ) => {
    setError(null);
    setSegments([]);
    setWarnings([]);
    setSuggestions([]);
    setTranslations([]);
    setElapsed(0);
    setCompletedTaskId(null);
    audioLostRef.current = false;       // reset audio-loss guard for new session
    // Reset reconnect state + capture coach config for replay on resume.
    sessionIdRef.current = null;
    reconnectAttemptsRef.current = 0;
    reconnectingRef.current = false;
    reconnectDeadlineRef.current = 0;
    coachCfgRef.current = {
      mode: assistantMode, profileId: assistantProfileId,
      sourceLang, targetLang, sourceLangCode, transcriptLangCode,
    };
    // Persist the session config: the server reads coach/lang config from the
    // client's start message (not from Redis), so a page-refresh resume must
    // replay it — localStorage is the only thing that survives the refresh.
    try {
      window.localStorage.setItem('si_live_last_cfg', JSON.stringify({
        mode: assistantMode, profileId: assistantProfileId,
        sourceLang, targetLang, sourceLangCode, transcriptLangCode,
      }));
    } catch {}

    let fileStream: any = null;

    if (saveLocally && localRecording.isSupported) {
      try {
        fileStream = await localRecording.requestFileStream();
      } catch (err: any) {
        if (err.name === 'AbortError') {
          // User cancelled the file picker, abort session start gracefully
          setStatus('idle');
          return;
        }
        console.error('[LiveHook] Failed to get file stream:', err);
      }
    }

    // ── Step 1: Request audio permissions ──
    setStatus('requesting_permissions');

    let combinedStream: MediaStream;

    try {
      // Try to get both system audio + mic
      let systemStream: MediaStream | null = null;
      let micStream: MediaStream | null = null;

      // System audio via getDisplayMedia is desktop-only. Only attempt it where
      // the browser actually supports it (real desktops); phones fall straight
      // through to mic-only. Feature detection avoids UA false-positives that
      // previously hid the tab/screen-audio picker on desktop.
      if (CAN_CAPTURE_DISPLAY) {
        try {
          // System audio via getDisplayMedia (Chrome/Edge)
          systemStream = await navigator.mediaDevices.getDisplayMedia({
            video: true, // Required by API, we'll stop it immediately
            audio: {
              // @ts-ignore — systemAudio is a newer property
              systemAudio: 'include',
            } as any,
          });

          // Stop video track immediately — we only need audio
          systemStream.getVideoTracks().forEach(t => t.stop());
        } catch (displayErr) {
          console.warn('[LiveHook] getDisplayMedia failed or denied:', displayErr);
          // Fall back to mic-only
        }
      }

      try {
        // Best-effort constraints: do NOT force sampleRate. Mobile mics reject a
        // hard 16kHz constraint (NotFoundError/OverconstrainedError); we let the
        // device pick its native rate and downsample to 16kHz in the worklet.
        micStream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
          },
        });
      } catch (micErr: any) {
        console.error('[LiveHook] getUserMedia failed:', micErr);
        if (!systemStream) {
          setError(micErrorMessage(micErr));
          setStatus('error');
          return;
        }
      }

      // Mix streams if both available
      if (systemStream && micStream) {
        // Don't force 16kHz — let the context use the device rate; the streaming
        // worklet downsamples to 16kHz. (Forcing the rate throws on some devices.)
        const ctx = new AudioContext();

        // CRITICAL: resume AudioContext — browsers suspend it after async
        // permission prompts. Without this, MediaRecorder records silence.
        if (ctx.state === 'suspended') {
          await ctx.resume();
        }

        const dest = ctx.createMediaStreamDestination();

        const systemAudioTracks = systemStream.getAudioTracks();
        if (systemAudioTracks.length > 0) {
          const systemSource = ctx.createMediaStreamSource(
            new MediaStream(systemAudioTracks)
          );
          systemSource.connect(dest);
        }

        const micSource = ctx.createMediaStreamSource(micStream);
        micSource.connect(dest);

        combinedStream = dest.stream;

        // Store ALL tracks for cleanup, plus a ref to combinedStream for
        // the recorder guard (streamRef holds the physical tracks,
        // recordingStreamRef holds what MediaRecorder actually uses)
        streamRef.current = new MediaStream([
          ...systemStream.getTracks(),
          ...micStream.getTracks(),
        ]);
        recordingStreamRef.current = combinedStream;
      } else if (systemStream) {
        const audioTracks = systemStream.getAudioTracks();
        if (audioTracks.length === 0) {
          // The picker returned a stream with no audio track. On Linux/GNOME
          // this usually means the user picked "Entire screen" without
          // enabling the "Share system audio" / "Play system audio" toggle
          // in the picker dialog (off by default on GNOME). On Windows the
          // audio share is automatic and this branch is rarely hit.
          const isLinux = /linux/i.test(navigator.platform || '') ||
                          /linux/i.test(navigator.userAgent || '');
          if (isLinux) {
            setError(
              'No audio track was shared. In the screen picker, make sure ' +
              'the "Share system audio" / "Play system audio" toggle is on ' +
              'before confirming. On GNOME this option is hidden under the ' +
              'screen source — try a Chrome tab with audio if the toggle ' +
              'doesn\'t appear.'
            );
          } else {
            setError('No audio track found. Please share a tab with audio.');
          }
          setStatus('error');
          systemStream.getTracks().forEach(t => t.stop());
          return;
        }
        combinedStream = new MediaStream(audioTracks);
        streamRef.current = systemStream;
        recordingStreamRef.current = combinedStream;
      } else if (micStream) {
        combinedStream = micStream;
        streamRef.current = micStream;
        recordingStreamRef.current = micStream;
      } else {
        setError('No audio source available. Please allow microphone or system audio access.');
        setStatus('error');
        return;
      }
    } catch (err: any) {
      console.error('[LiveHook] Permission error:', err);
      setError('Failed to access audio. Please check your browser permissions.');
      setStatus('error');
      return;
    }

    // ── Detect a dying audio source ──
    // Attach ended/mute listeners to the PHYSICAL capture tracks (mic / system
    // audio). When the device disappears mid-session (unplugged, tab-share
    // stopped, OS default device switched) the browser fires `ended` on the
    // track — without this the worklet just goes quiet and the session froze.
    try {
      const physicalTracks = streamRef.current?.getAudioTracks() || [];
      physicalTracks.forEach((track) => {
        track.addEventListener('ended', () =>
          handleAudioLost(`track "${track.label || 'audio'}" ended`));
        // `mute` can be transient (browser may unmute), so only treat a
        // mute that PERSISTS as a loss — re-check after a short grace period.
        track.addEventListener('mute', () => {
          setTimeout(() => {
            if (track.muted && statusRef.current === 'recording') {
              handleAudioLost(`track "${track.label || 'audio'}" muted`);
            }
          }, 3000);
        });
      });
    } catch (listenErr) {
      console.warn('[LiveHook] Could not attach track-loss listeners:', listenErr);
    }

    // ── Step 1.5: Start local recording if opted in ──
    if (saveLocally) {
      try {
        await localRecording.startRecording(combinedStream, fileStream);
      } catch (err: any) {
        console.error('[LiveHook] Local recording failed to start:', err);
        // We'll continue without recording if it's an unexpected error
      }
    }

    // ── Step 2: Connect to transcription service ──
    setStatus('connecting');

    try {
      // F-001: mint a single-use WS ticket. The XHR rides the httpOnly auth
      // cookie (and the 401 interceptor refreshes it once if stale), so this
      // also guarantees the session starts with fresh auth — replacing the
      // old pre-connect silentRefresh + localStorage token read.
      let wsTicket = '';
      try {
        wsTicket = await fetchWsTicket();
      } catch (ticketErr) {
        console.warn('[LiveHook] WS ticket mint failed:', ticketErr);
      }

      if (!wsTicket) {
        setError('Could not authenticate the live session. Please log in again.');
        setStatus('error');
        cleanup();
        return;
      }

      // ── Shared handler for server payloads ──────────────────────────
      // Used by the WebSocket path to process
      // incoming transcript events without duplicating the switch.
      // Defined inside start() so it closes over the state setters
      // (which are stable React refs) and warningIdRef.
      const processPayload = (data: any) => {
        // Any message from the server proves the connection is alive — stamp it
        // for the connection watchdog (detects half-open sockets / WiFi drops).
        lastServerMsgRef.current = Date.now();
        // Same proof of life applies to the Stop & Save deadline: while the
        // server is still talking to us it has not hung, so don't declare the
        // save failed underneath it.
        if (statusRef.current === 'stopping') armStoppingTimeout();
        // Periodic server keepalive — nothing to render, just liveness.
        if (data.type === 'ping') return;
        // ignore the `resumed` flag on a resume `ready` — handled by reconnect()
        if (data.type === 'ready' && data.resumed) return;
        switch (data.type) {
          case 'partial':
            // Update interim text in place — don't append as a new segment
            setSegments(prev => {
              if (prev.length === 0) {
                // First partial — create a new interim segment
                return [{ start: 0, end: 0, text: data.text, _interim: true } as any];
              }
              const last = prev[prev.length - 1];
              // If last segment is interim, replace it
              if (last._interim) {
                return [...prev.slice(0, -1), { ...last, text: data.text, _interim: true }];
              }
              // Otherwise add a new interim segment
              return [...prev, { start: 0, end: 0, text: data.text, _interim: true } as any];
            });
            break;

          case 'transcript':
            // Final transcript — replace any interim and commit permanently
            if (data.segments && data.segments.length > 0) {
              setSegments(prev => {
                // Remove trailing interim segment if present
                const withoutInterim = prev.length > 0 && (prev[prev.length - 1] as any)._interim
                  ? prev.slice(0, -1)
                  : prev;
                return [...withoutInterim, ...data.segments];
              });
            }
            if (data.elapsed_seconds !== undefined) {
              setElapsed(data.elapsed_seconds);
            }
            break;

          case 'credit_warning': {
            const warnId = ++warningIdRef.current;
            setWarnings(prev => [...prev, {
              id: warnId,
              message: data.message,
              type: 'credit_warning',
              timestamp: Date.now(),
            }]);
            setTimeout(() => {
              setWarnings(prev => prev.filter(w => w.id !== warnId));
            }, 8000);
            if (data.credits_remaining !== undefined) {
              setCreditInfo(prev => prev ? {
                ...prev,
                creditsRemaining: data.credits_remaining,
              } : prev);
            }
            break;
          }

          case 'credit_consumed':
            setCreditInfo(prev => prev ? {
              ...prev,
              creditsUsed: data.credits_used,
              creditsRemaining: data.credits_remaining,
              minutesPerCredit: data.next_credit_minutes,
              creditType: data.credit_type,
            } : prev);
            break;

          case 'credit_depleted': {
            const depId = ++warningIdRef.current;
            setWarnings(prev => [...prev, {
              id: depId,
              message: data.message,
              type: 'credit_depleted',
              timestamp: Date.now(),
            }]);
            setTimeout(() => {
              setWarnings(prev => prev.filter(w => w.id !== depId));
            }, 12000);
            break;
          }

          case 'complete':
            // Server confirmed the save — cancel the Stop & Save safety timeout.
            if (stoppingTimeoutRef.current) {
              clearTimeout(stoppingTimeoutRef.current);
              stoppingTimeoutRef.current = null;
            }
            if (data.segment_count === 0) {
              setError('No audio captured. Session discarded and credits refunded.');
              setStatus('error');
            } else {
              setCompletedTaskId(data.task_id);
              setCreditInfo(prev => prev ? {
                ...prev,
                creditsUsed: data.credits_used,
              } : prev);
              setStatus('complete');
            }
            // Defer cleanup to ensure we don't drop any straggling messages in the event loop
            setTimeout(() => cleanup(), 500);
            break;

          case 'suggestion': {
            const suggId = ++suggestionIdRef.current;
            setSuggestions(prev => {
              const next = [...prev, {
                id: suggId,
                category: data.category as Suggestion['category'],
                text: data.text,
                timestamp: data.timestamp ?? Date.now() / 1000,
              }];
              // Keep at most 6 most recent suggestions
              return next.length > 6 ? next.slice(next.length - 6) : next;
            });
            break;
          }

          case 'translation': {
            // Live Translator (Feature 1): one translated segment. Append and
            // keep a rolling window so the pane doesn't grow unbounded.
            const trId = ++translationIdRef.current;
            setTranslations(prev => {
              const next = [...prev, {
                id: trId,
                sourceText: data.source_text ?? '',
                translatedText: data.translated_text ?? '',
                sourceLang: data.source_lang ?? '',
                targetLang: data.target_lang ?? '',
                timestamp: data.elapsed_seconds ?? Date.now() / 1000,
              }];
              return next.length > 50 ? next.slice(next.length - 50) : next;
            });
            break;
          }

          case 'interim':
            // Processing delay indicator — could display somewhere
            break;

          case 'saving':
            // Server acked the stop and started its shutdown work (tail flush →
            // forced translate → content detect → save). Nothing to render: the
            // liveness stamp above already re-armed the Stop & Save deadline,
            // which is the entire point of this message.
            break;

          case 'error':
            setError(data.message);
            break;
        }
      };

      // ── WebSocket path: app owns the socket directly ──

      const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsHost = import.meta.env.VITE_API_URL
          ? new URL(import.meta.env.VITE_API_URL).host
          : window.location.host;
        const wsUrl = `${wsProtocol}//${wsHost}/ws/live?ticket=${encodeURIComponent(wsTicket)}`;

        const ws = new WebSocket(wsUrl);
        wsRef.current = ws;

        await new Promise<void>((resolve, reject) => {
          const timeout = setTimeout(() => {
            reject(new Error('WebSocket connection timed out'));
          }, 10000);

          ws.onopen = () => {
            clearTimeout(timeout);
            // Send start message — includes coach config when active.
            // The server's live.py reads coach_mode and coach_profile_id
            // and uses them to drive the AI coach fire-and-forget loop.
            ws.send(JSON.stringify({
              type: 'start',
              // Resume path (page refresh): re-attach to the dropped session —
              // no new credit, no new slot, same transcript & clock.
              ...(resumeSessionId ? { resume: true, session_id: resumeSessionId } : {}),
              coach_mode: assistantMode,
              coach_profile_id: assistantProfileId,
              source_lang: sourceLang,
              target_lang: targetLang,
              source_lang_code: sourceLangCode,
              transcript_lang_code: transcriptLangCode,
            }));
          };

          ws.onmessage = (event) => {
            try {
              const data = JSON.parse(event.data);
              
              if (data.type === 'ready') {
                // Remember session_id so an unexpected drop can RESUME it.
                if (data.session_id) sessionIdRef.current = data.session_id;
                // Page-refresh resume: the server replays the persisted
                // transcript so the panel doesn't come back empty.
                if (data.resumed && Array.isArray(data.segments) && data.segments.length > 0) {
                  setSegments(data.segments);
                  const last = data.segments[data.segments.length - 1];
                  if (last && typeof last.end === 'number') setElapsed(last.end);
                }
                setCreditInfo({
                  creditsUsed: data.credits_consumed || 1,
                  creditsRemaining: data.credits_remaining,
                  minutesPerCredit: data.minutes_per_credit,
                  creditType: data.credit_type,
                });
                clearTimeout(timeout);
                resolve();
                return;
              }

              if (data.type === 'error') {
                clearTimeout(timeout);
                reject(new Error(data.message));
                return;
              }
            } catch {}
          };

          ws.onerror = () => {
            clearTimeout(timeout);
            reject(new Error('WebSocket connection failed'));
          };

          ws.onclose = (event) => {
            clearTimeout(timeout);
            if (event.code >= 4000) {
              reject(new Error(event.reason || 'Connection rejected'));
            }
          };
        });

        // ── Set up message handlers for ongoing communication ──
        const ws2 = wsRef.current;
        if (!ws2) return;

        // Expose processPayload via a stable ref so reconnect() can dispatch.
        processPayloadRef.current = processPayload;

        ws2.onmessage = (event) => {
          try {
            processPayload(JSON.parse(event.data));
          } catch (err) {
            console.warn('[LiveHook] Failed to parse WS message:', err);
          }
        };

        ws2.onclose = () => {
          // Read the LIVE status via the ref — `status` captured here is stale
          // (this handler is created in `start`, whose deps don't include
          // `status`), which previously skipped this branch and froze the UI.
          if (statusRef.current === 'recording' && !audioLostRef.current) {
            // Unexpected close. Don't give up immediately — try to RESUME the
            // same session (Part C). reconnect() keeps the transcript and only
            // surfaces "connection lost" if all retries fail.
            if (sessionIdRef.current) {
              reconnect();
            } else {
              setStatus('error');
              setError('Connection lost. Your transcript has been saved automatically.');
              cleanup();
            }
          }
        };

        ws2.onerror = () => {
          setError('WebSocket error occurred.');
        };

      // ── Step 4: Stream raw PCM16 audio via AudioWorkletNode ──
      // AssemblyAI real-time API expects raw PCM16 mono 16kHz audio.
      // This section is shared between both paths — only the send
      // mechanism differs (sendPcmRef dispatches to WS or postMessage).
      setStatus('recording');
      startTimeRef.current = Date.now();

      // Don't force 16kHz on the context — mobile browsers reject it and throw
      // (which previously dropped the socket right after it opened). Use the
      // device's native rate and downsample to 16kHz inside the worklet.
      const audioContext = new AudioContext();
      if (audioContext.state === 'suspended') {
        await audioContext.resume();
      }
      const TARGET_SAMPLE_RATE = 16000;
      const inputSampleRate = audioContext.sampleRate;

      const source = audioContext.createMediaStreamSource(combinedStream);
      
      // The worklet downsamples the device's native rate (e.g. 48000 on mobile)
      // to the 16kHz mono PCM16 that AssemblyAI requires. On desktop the input
      // rate is usually already 16kHz, so ratio ≈ 1 and this is a no-op passthrough.
      const workletCode = `
class PCMProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opts = (options && options.processorOptions) || {};
    this.inputRate = opts.inputRate || sampleRate;   // 'sampleRate' is a worklet global
    this.targetRate = opts.targetRate || 16000;
    this.ratio = this.inputRate / this.targetRate;    // input samples per output sample
    this.bufferSize = 4096;                            // OUTPUT (16kHz) frames per chunk
    this.buffer = new Float32Array(this.bufferSize);
    this.bytesWritten = 0;
    this.srcPos = 0;                                   // fractional read position in the input stream
  }

  process(inputs, outputs, parameters) {
    const input = inputs[0];
    if (input && input.length > 0) {
      const channelData = input[0];

      if (this.ratio <= 1.0001) {
        // Already at (or below) target rate — passthrough, no resampling.
        for (let i = 0; i < channelData.length; i++) {
          this.buffer[this.bytesWritten++] = channelData[i];
          if (this.bytesWritten >= this.bufferSize) this._flush();
        }
      } else {
        // Linear-interpolation decimation to the target rate.
        // srcPos walks the input block; emit one output sample every 'ratio' inputs.
        while (this.srcPos < channelData.length) {
          const idx = Math.floor(this.srcPos);
          const frac = this.srcPos - idx;
          const s0 = channelData[idx];
          const s1 = idx + 1 < channelData.length ? channelData[idx + 1] : s0;
          this.buffer[this.bytesWritten++] = s0 + (s1 - s0) * frac;
          if (this.bytesWritten >= this.bufferSize) this._flush();
          this.srcPos += this.ratio;
        }
        this.srcPos -= channelData.length;  // carry the fractional remainder to the next block
      }
    }
    return true;
  }

  _flush() {
    const pcm16 = new Int16Array(this.bufferSize);
    for (let j = 0; j < this.bufferSize; j++) {
      const s = Math.max(-1, Math.min(1, this.buffer[j]));
      pcm16[j] = s < 0 ? s * 0x8000 : s * 0x7FFF;
    }
    this.port.postMessage(pcm16.buffer, [pcm16.buffer]);
    this.buffer = new Float32Array(this.bufferSize);
    this.bytesWritten = 0;
  }
}
registerProcessor('pcm-processor', PCMProcessor);
`;
      const blob = new Blob([workletCode], { type: 'application/javascript' });
      const workletUrl = URL.createObjectURL(blob);
      await audioContext.audioWorklet.addModule(workletUrl);

      const processor = new AudioWorkletNode(audioContext, 'pcm-processor', {
        processorOptions: { inputRate: inputSampleRate, targetRate: TARGET_SAMPLE_RATE },
      });
      processor.port.onmessage = (event) => {
        lastAudioTsRef.current = Date.now();   // heartbeat: real audio flowed
        const w = wsRef.current;
        if (w && w.readyState === WebSocket.OPEN) w.send(event.data);
      };

      source.connect(processor);
      processor.connect(audioContext.destination);

      // Store refs for cleanup
      (wsRef as any)._audioContext = audioContext;
      (wsRef as any)._processor = processor;
      (wsRef as any)._source = source;
      (wsRef as any)._workletUrl = workletUrl;

      // Start elapsed timer
      timerRef.current = setInterval(() => {
        setElapsed(Math.floor((Date.now() - startTimeRef.current) / 1000));
      }, 1000);

      // ── Audio watchdog ──
      // Belt-and-suspenders backstop: even if no track 'ended'/'mute' event
      // fires (some platforms/devices don't emit it reliably), a dead capture
      // means the worklet stops posting PCM. If we've seen NO audio for the
      // grace window while still recording, treat the source as lost.
      lastAudioTsRef.current = Date.now();
      const AUDIO_SILENCE_LIMIT_MS = 12000;  // < server's 15s receive timeout
      audioWatchdogRef.current = setInterval(() => {
        if (statusRef.current !== 'recording') return;
        if (Date.now() - lastAudioTsRef.current > AUDIO_SILENCE_LIMIT_MS) {
          handleAudioLost(`no audio for ${AUDIO_SILENCE_LIMIT_MS / 1000}s`);
        }
      }, 2000);

      // ── Connection watchdog ──
      // Detects a HALF-OPEN socket (WiFi dropped: audio flows OUT, the worklet
      // keeps posting PCM, but the browser never fires onclose and nothing comes
      // back). The server pings every ~10s, so if we've heard NOTHING from the
      // server for SERVER_SILENCE_LIMIT_MS while recording, the connection is
      // dead → force a reconnect (which the onclose path would otherwise miss).
      lastServerMsgRef.current = Date.now();
      const SERVER_SILENCE_LIMIT_MS = 18000;  // > server ping interval (~10s)
      connWatchdogRef.current = setInterval(() => {
        if (statusRef.current !== 'recording') return;
        if (reconnectingRef.current || audioLostRef.current) return;
        if (Date.now() - lastServerMsgRef.current > SERVER_SILENCE_LIMIT_MS) {
          console.warn('[LiveHook] No server messages for >18s — connection looks dead, reconnecting');
          // Proactively close the dead socket so the reconnect path is clean.
          try { wsRef.current?.close(); } catch { /* ignore */ }
          if (sessionIdRef.current) reconnect();
        }
      }, 3000);

    } catch (err: any) {
      console.error('[LiveHook] Start error:', err);
      setError(err.message || 'Failed to start live transcription.');
      setStatus('error');
      cleanup();
    }
  }, [cleanup, localRecording, handleAudioLost, reconnect, armStoppingTimeout]);

  const stop = useCallback(async () => {
    setStatus('stopping');

    // Stop local recording first
    await localRecording.stopAndFinalize();

    // Stop elapsed timer
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }

    // Disconnect audio nodes
    try {
      const proc = (wsRef as any)?._processor;
      const src = (wsRef as any)?._source;
      const ctx = (wsRef as any)?._audioContext;
      const url = (wsRef as any)?._workletUrl;
      if (proc) proc.disconnect();
      if (src) src.disconnect();
      if (ctx && ctx.state !== 'closed') ctx.close();
      if (url) URL.revokeObjectURL(url);
    } catch {}

    // Stop tracks
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(t => t.stop());
    }

    // Commit any partial text by stripping _interim flags before sending to server
    const finalSegments = segments.map(s => {
      const copy = { ...s };
      delete (copy as any)._interim;
      return copy;
    });

    // Signal stop. If the WS is open, the server will reply with `complete`
    // (handled elsewhere) and we clear the safety timeout there.
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'stop', final_segments: finalSegments }));
      // Safety net: if the server goes SILENT (api died mid-save), don't hang on
      // "Saving…". The transcript is safe — segments were persisted live and the
      // server's sweep finalizes the session — so resolve to a clear terminal
      // state instead of a frozen spinner. The server acks the stop immediately
      // with {type:'saving'}, and every subsequent message re-arms this, so a
      // slow-but-alive save no longer trips it.
      armStoppingTimeout();
    } else {
      // WS is NOT open (api down / connection already dropped). The stop message
      // can't be sent, but the session is safe server-side (persisted segments +
      // grace sweep). Unblock the UI immediately rather than hanging on "Saving…".
      setError('Saved on the server — your transcript will appear in Transcripts shortly.');
      setStatus('error');
      cleanup();
    }
  }, [localRecording, segments, cleanup, armStoppingTimeout]);

  return {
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
  };
}
