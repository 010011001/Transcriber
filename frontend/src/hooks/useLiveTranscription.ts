import { useState, useRef, useCallback, useEffect } from 'react';
import { api } from '../lib/api';

export interface LiveSegment {
  start: number;
  end: number;
  text: string;
}

export interface CreditInfo {
  creditsUsed: number;
  creditsRemaining: number;
  minutesPerCredit: number;
  creditType: 'free' | 'basic' | 'pro';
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
  credits_available: number;
  credit_type: string;
  minutes_available: number;
  minutes_per_credit: number;
  active_sessions: number;
  max_sessions: number;
  tier: string;
}

export interface UseLiveTranscriptionResult {
  status: LiveStatus;
  segments: LiveSegment[];
  elapsed: number;
  creditInfo: CreditInfo | null;
  warnings: CreditWarning[];
  error: string | null;
  completedTaskId: string | null;
  preflight: PreflightResult | null;
  checkPreflight: () => Promise<PreflightResult | null>;
  start: () => Promise<void>;
  stop: () => void;
}

export function useLiveTranscription(): UseLiveTranscriptionResult {
  const [status, setStatus] = useState<LiveStatus>('idle');
  const [segments, setSegments] = useState<LiveSegment[]>([]);
  const [elapsed, setElapsed] = useState(0);
  const [creditInfo, setCreditInfo] = useState<CreditInfo | null>(null);
  const [warnings, setWarnings] = useState<CreditWarning[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [completedTaskId, setCompletedTaskId] = useState<string | null>(null);
  const [preflight, setPreflight] = useState<PreflightResult | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const recordingStreamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const chunkTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const startTimeRef = useRef<number>(0);
  const warningIdRef = useRef(0);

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
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      try { recorderRef.current.stop(); } catch {}
    }
    recorderRef.current = null;
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(t => t.stop());
      streamRef.current = null;
    }
    if (recordingStreamRef.current) {
      recordingStreamRef.current.getTracks().forEach(t => t.stop());
      recordingStreamRef.current = null;
    }
    if (wsRef.current) {
      try { wsRef.current.close(); } catch {}
      wsRef.current = null;
    }
  }, []);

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

  const start = useCallback(async () => {
    setError(null);
    setSegments([]);
    setWarnings([]);
    setElapsed(0);
    setCompletedTaskId(null);

    // ── Step 1: Request audio permissions ──
    setStatus('requesting_permissions');

    let combinedStream: MediaStream;

    try {
      // Try to get both system audio + mic
      let systemStream: MediaStream | null = null;
      let micStream: MediaStream | null = null;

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

      try {
        micStream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            sampleRate: 16000,
          },
        });
      } catch (micErr) {
        console.error('[LiveHook] getUserMedia failed:', micErr);
        if (!systemStream) {
          setError('Microphone access denied. Please allow microphone access and try again.');
          setStatus('error');
          return;
        }
      }

      // Mix streams if both available
      if (systemStream && micStream) {
        const ctx = new AudioContext({ sampleRate: 16000 });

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
          setError('No audio track found. Please share a tab with audio.');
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

    // ── Step 2: Connect WebSocket ──
    setStatus('connecting');

    try {
      // Get auth token
      const token = localStorage.getItem('soundink_token') || '';

      if (!token) {
        setError('Authentication token not found. Please log in again.');
        setStatus('error');
        cleanup();
        return;
      }

      const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsHost = import.meta.env.VITE_API_URL
        ? new URL(import.meta.env.VITE_API_URL).host
        : window.location.host;
      const wsUrl = `${wsProtocol}//${wsHost}/ws/live?token=${token}`;

      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      await new Promise<void>((resolve, reject) => {
        const timeout = setTimeout(() => {
          reject(new Error('WebSocket connection timed out'));
        }, 10000);

        ws.onopen = () => {
          clearTimeout(timeout);
          // Send start message
          ws.send(JSON.stringify({ type: 'start' }));
        };

        ws.onmessage = (event) => {
          try {
            const data = JSON.parse(event.data);
            
            if (data.type === 'ready') {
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

      // ── Step 3: Set up message handlers for ongoing communication ──
      const ws2 = wsRef.current;
      if (!ws2) return;

      ws2.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);

          switch (data.type) {
            case 'transcript':
              if (data.segments && data.segments.length > 0) {
                setSegments(prev => [...prev, ...data.segments]);
              }
              if (data.elapsed_seconds !== undefined) {
                setElapsed(data.elapsed_seconds);
              }
              break;

            case 'credit_warning':
              setWarnings(prev => [...prev, {
                id: ++warningIdRef.current,
                message: data.message,
                type: 'credit_warning',
                timestamp: Date.now(),
              }]);
              if (data.credits_remaining !== undefined) {
                setCreditInfo(prev => prev ? {
                  ...prev,
                  creditsRemaining: data.credits_remaining,
                } : prev);
              }
              break;

            case 'credit_consumed':
              setCreditInfo(prev => prev ? {
                ...prev,
                creditsUsed: data.credits_used,
                creditsRemaining: data.credits_remaining,
                minutesPerCredit: data.next_credit_minutes,
                creditType: data.credit_type,
              } : prev);
              setWarnings(prev => [...prev, {
                id: ++warningIdRef.current,
                message: data.message,
                type: 'credit_consumed',
                timestamp: Date.now(),
              }]);
              break;

            case 'credit_depleted':
              setWarnings(prev => [...prev, {
                id: ++warningIdRef.current,
                message: data.message,
                type: 'credit_depleted',
                timestamp: Date.now(),
              }]);
              break;

            case 'complete':
              setCompletedTaskId(data.task_id);
              setCreditInfo(prev => prev ? {
                ...prev,
                creditsUsed: data.credits_used,
              } : prev);
              setStatus('complete');
              cleanup();
              break;

            case 'interim':
              // Processing delay indicator — could display somewhere
              break;

            case 'error':
              setError(data.message);
              break;
          }
        } catch (err) {
          console.warn('[LiveHook] Failed to parse WS message:', err);
        }
      };

      ws2.onclose = () => {
        if (status === 'recording') {
          // Unexpected close
          setStatus('error');
          setError('Connection lost. Your transcript has been saved automatically.');
          cleanup();
        }
      };

      ws2.onerror = () => {
        setError('WebSocket error occurred.');
      };

      // ── Step 4: Start MediaRecorder with stop/restart cycle ──
      // MediaRecorder.start(timeslice) produces chunks where only the first
      // has a valid WebM EBML header. Subsequent chunks can't be decoded
      // independently. Instead, we use stop→collect→restart cycles so each
      // blob is a complete, standalone WebM file.
      setStatus('recording');
      startTimeRef.current = Date.now();

      // Determine supported mime type
      const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : MediaRecorder.isTypeSupported('audio/webm')
          ? 'audio/webm'
          : 'audio/ogg';

      const CHUNK_INTERVAL_MS = 5000; // 5 seconds per chunk

      const startRecording = () => {
        const guardStream = recordingStreamRef.current || streamRef.current;
        if (!guardStream || guardStream.getTracks().every(t => t.readyState === 'ended')) {
          return; // Stream was stopped
        }

        const recorder = new MediaRecorder(combinedStream, {
          mimeType,
          audioBitsPerSecond: 64000,
        });
        recorderRef.current = recorder;

        const chunks: Blob[] = [];

        recorder.ondataavailable = (event) => {
          if (event.data.size > 0) {
            chunks.push(event.data);
          }
        };

        recorder.onstop = () => {
          // Combine all chunks into a single complete WebM blob
          if (chunks.length > 0 && ws2.readyState === WebSocket.OPEN) {
            const blob = new Blob(chunks, { type: mimeType });
            blob.arrayBuffer().then(buffer => {
              if (ws2.readyState === WebSocket.OPEN) {
                ws2.send(buffer);
              }
            });
          }
        };

        recorder.onerror = (event: any) => {
          console.error('[LiveHook] MediaRecorder error:', event);
        };

        recorder.start(); // No timeslice — we'll stop it manually
      };

      // Start the first recording
      startRecording();

      // Set up the cycle timer: stop → send → restart
      chunkTimerRef.current = setInterval(() => {
        const recorder = recorderRef.current;
        if (recorder && recorder.state === 'recording') {
          recorder.stop(); // Triggers ondataavailable + onstop
          // Start a new recorder after a brief delay
          setTimeout(() => {
            startRecording();
          }, 50);
        }
      }, CHUNK_INTERVAL_MS);

      // Start elapsed timer (client-side for smooth UI)
      timerRef.current = setInterval(() => {
        const now = Date.now();
        setElapsed(Math.floor((now - startTimeRef.current) / 1000));
      }, 1000);

    } catch (err: any) {
      console.error('[LiveHook] Start error:', err);
      setError(err.message || 'Failed to start live transcription.');
      setStatus('error');
      cleanup();
    }
  }, [cleanup]);

  const stop = useCallback(() => {
    setStatus('stopping');

    // Stop chunk cycle timer
    if (chunkTimerRef.current) {
      clearInterval(chunkTimerRef.current);
      chunkTimerRef.current = null;
    }

    // Stop recorder
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      recorderRef.current.stop();
    }

    // Stop elapsed timer
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }

    // Stop tracks
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(t => t.stop());
    }

    // Send stop command to server
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'stop' }));
    }
  }, []);

  return {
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
  };
}
