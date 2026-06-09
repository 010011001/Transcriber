import { useState, useRef, useCallback, useEffect } from 'react';
import { api } from '../lib/api';
import { useLocalRecording, UseLocalRecordingReturn } from './useLocalRecording';
import type { AssistantMode } from '../types/assistant';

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
  localRecording: UseLocalRecordingReturn;
  checkPreflight: () => Promise<PreflightResult | null>;
  start: (
    saveLocally: boolean,
    floatingPanelEnabled: boolean,
    assistantMode?: AssistantMode,
    assistantProfileId?: string | null,
  ) => Promise<void>;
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

  const localRecording = useLocalRecording();

  const wsRef = useRef<WebSocket | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const recordingStreamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const chunkTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const startTimeRef = useRef<number>(0);
  const warningIdRef = useRef(0);
  // Extension integration refs — used when __soundinkedExtension is true.
  // extensionListenerRef: the window 'message' handler for EXTENSION_TRANSCRIPT
  // sendPcmRef: callback that ships PCM to either WebSocket or extension
  const extensionListenerRef = useRef<((event: MessageEvent) => void) | null>(null);
  const sendPcmRef = useRef<((pcm: ArrayBuffer) => void) | null>(null);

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
    // Extension cleanup — remove the postMessage listener so we don't
    // leak handlers across sessions or accumulate stale listeners.
    if (extensionListenerRef.current) {
      window.removeEventListener('message', extensionListenerRef.current);
      extensionListenerRef.current = null;
    }
    sendPcmRef.current = null;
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

  const start = useCallback(async (
    saveLocally: boolean,
    floatingPanelEnabled: boolean,
    assistantMode: AssistantMode = 'off',
    assistantProfileId: string | null = null,
  ) => {
    setError(null);
    setSegments([]);
    setWarnings([]);
    setElapsed(0);
    setCompletedTaskId(null);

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
      // Get auth token
      const token = localStorage.getItem('soundink_token') || '';

      if (!token) {
        setError('Authentication token not found. Please log in again.');
        setStatus('error');
        cleanup();
        return;
      }

      // ── Shared handler for server payloads ──────────────────────────
      // Used by both the WebSocket and extension paths to process
      // incoming transcript events without duplicating the switch.
      // Defined inside start() so it closes over the state setters
      // (which are stable React refs) and warningIdRef.
      const processPayload = (data: any) => {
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
            setCompletedTaskId(data.task_id);
            setCreditInfo(prev => prev ? {
              ...prev,
              creditsUsed: data.credits_used,
            } : prev);
            setStatus('complete');
            // Defer cleanup to ensure we don't drop any straggling messages in the event loop
            setTimeout(() => cleanup(), 500);
            break;

          case 'interim':
            // Processing delay indicator — could display somewhere
            break;

          case 'error':
            setError(data.message);
            break;
        }
      };

      // ── Detect extension ──────────────────────────────────────────
      const useExtension = (window as any).__soundinkedExtension === true;

      if (useExtension) {
        // ── Extension path: delegate WebSocket to the browser extension ──
        //
        // The extension's background.js owns the single WebSocket. We send
        // EXTENSION_TAKEOVER with the auth token, stream PCM chunks via
        // postMessage (with transferable ArrayBuffers for zero-copy), and
        // receive transcript events back as EXTENSION_TRANSCRIPT.
        //
        // Data flow:
        //   app → postMessage(EXTENSION_TAKEOVER)   → content → background
        //   background opens wss://api.soundinked.com/ws/live
        //   app → postMessage(EXTENSION_PCM_CHUNK)  → content → background → ws
        //   ws  → background → content → postMessage(EXTENSION_TRANSCRIPT) → app
        //
        // The content script bridges window.postMessage ↔ chrome.runtime
        // on the soundinked.com tab. The floating panel on other tabs
        // receives SOUNDINKED_WS_MESSAGE separately (unchanged).

        // Resolve/reject callbacks for the ready-wait promise, hoisted
        // so the persistent listener can access them during both phases
        // (waiting for ready AND handling ongoing transcript events).
        let readyResolve: (() => void) | null = null;
        let readyReject: ((err: Error) => void) | null = null;

        const onExtensionMessage = (event: MessageEvent) => {
          if (event.source !== window) return;
          const msg = event.data;
          if (!msg || typeof msg !== 'object' || msg.source !== 'soundinked-extension') return;

          if (msg.type === 'EXTENSION_STOPPING') {
            setStatus(prev => prev === 'recording' ? 'stopping' : prev);
            return;
          }

          if (msg.type === 'EXTENSION_TRANSCRIPT' && msg.payload) {
            const p = msg.payload;

            // ── Phase 1: waiting for server 'ready' ──
            if (p.type === 'ready' && readyResolve) {
              setCreditInfo({
                creditsUsed: p.credits_consumed || 1,
                creditsRemaining: p.credits_remaining,
                minutesPerCredit: p.minutes_per_credit,
                creditType: p.credit_type,
              });
              const resolve = readyResolve;
              readyResolve = null;
              readyReject = null;
              resolve();
              return;
            }
            if (p.type === 'error' && readyReject) {
              const reject = readyReject;
              readyResolve = null;
              readyReject = null;
              reject(new Error(p.message));
              return;
            }

            // ── Phase 2: ongoing transcript events ──
            processPayload(p);
          }

          if (msg.type === 'EXTENSION_SESSION_END') {
            // The extension's background tore down the WebSocket.
            // If processPayload already handled 'complete' (via
            // EXTENSION_TRANSCRIPT), status is already set — don't
            // overwrite. Otherwise, determine from the reason field.
            if (readyReject) {
              // Session ended before we got 'ready' — fail the promise.
              const reject = readyReject;
              readyResolve = null;
              readyReject = null;
              reject(new Error(msg.message || 'Session ended before ready'));
              return;
            }

            // Only set status for error / unexpected close.
            if (msg.reason === 'error') {
              setStatus(prev => {
                if (prev === 'complete') return prev;
                setError(msg.message || 'Connection lost.');
                return 'error';
              });
            } else if (msg.reason !== 'complete') {
              // Unexpected close (e.g. 'closed', 'stop_timeout')
              setStatus(prev => {
                if (prev === 'complete' || prev === 'error' || prev === 'idle') return prev;
                setError(msg.message || 'Connection lost.');
                return 'error';
              });
            }
            // For reason === 'complete', don't touch status — processPayload handles it.

            // Defer cleanup to allow EXTENSION_TRANSCRIPT 'complete' event to process
            // in case they arrive out of order due to background script async races.
            setTimeout(async () => {
              try {
                // If stopped from extension, make sure we also stop local recording.
                if (localRecording && localRecording.isRecording) {
                  await localRecording.stopAndFinalize();
                }
              } catch (e) {
                console.error('[LiveHook] Error stopping local recording:', e);
              }
              cleanup();
            }, 1500);
          }
        };

        extensionListenerRef.current = onExtensionMessage;
        window.addEventListener('message', onExtensionMessage);

        // Ask the extension to take over the WebSocket session.
        // The `coach_mode` and `coach_profile_id` fields are forwarded
        // through to background.js (stored in chrome.storage.session)
        // and included in the {type:'start'} JSON the extension sends
        // to the server's WebSocket.
        window.postMessage({
          source: 'soundinked-app',
          type: floatingPanelEnabled ? 'EXTENSION_TAKEOVER' : 'SESSION_START_NO_PANEL',
          token,
          coach_mode: assistantMode,
          coach_profile_id: assistantProfileId,
        }, '*');

        // Wait for the server's 'ready' signal, relayed via the extension.
        // The onExtensionMessage listener (set up above) catches 'ready'
        // and resolves this promise. If it catches 'error' or SESSION_END,
        // it rejects. If nothing arrives within 10s, we timeout.
        await new Promise<void>((resolve, reject) => {
          readyResolve = resolve;
          readyReject = reject;
          setTimeout(() => {
            if (readyResolve) {
              readyResolve = null;
              readyReject = null;
              reject(new Error('Extension handoff timed out'));
            }
          }, 10000);
        });

        // PCM sender: stream audio to the extension via postMessage. We convert
        // the ArrayBuffer to a plain number array so it reliably survives
        // structured cloning through chrome.runtime.sendMessage in all browsers.
        sendPcmRef.current = (pcm: ArrayBuffer) => {
          const pcmArray = Array.from(new Int16Array(pcm));
          window.postMessage({
            source: 'soundinked-app',
            type: 'EXTENSION_PCM_CHUNK',
            pcm: pcmArray,
          }, '*');
        };

      } else {
        // ── WebSocket path (original): app owns the socket directly ──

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
            // Send start message — includes coach config when active.
            // The server's live.py reads coach_mode and coach_profile_id
            // and uses them to drive the AI coach fire-and-forget loop.
            ws.send(JSON.stringify({
              type: 'start',
              coach_mode: assistantMode,
              coach_profile_id: assistantProfileId,
            }));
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

        // ── Set up message handlers for ongoing communication ──
        const ws2 = wsRef.current;
        if (!ws2) return;

        ws2.onmessage = (event) => {
          try {
            processPayload(JSON.parse(event.data));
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

        // PCM sender: stream directly over the WebSocket.
        sendPcmRef.current = (pcm: ArrayBuffer) => {
          const w = wsRef.current;
          if (w && w.readyState === WebSocket.OPEN) w.send(pcm);
        };
      }

      // ── Step 4: Stream raw PCM16 audio via AudioWorkletNode ──
      // AssemblyAI real-time API expects raw PCM16 mono 16kHz audio.
      // This section is shared between both paths — only the send
      // mechanism differs (sendPcmRef dispatches to WS or postMessage).
      setStatus('recording');
      startTimeRef.current = Date.now();

      const audioContext = new AudioContext({ sampleRate: 16000 });
      if (audioContext.state === 'suspended') {
        await audioContext.resume();
      }

      const source = audioContext.createMediaStreamSource(combinedStream);
      
      const workletCode = `
class PCMProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.bufferSize = 4096;
    this.buffer = new Float32Array(this.bufferSize);
    this.bytesWritten = 0;
  }

  process(inputs, outputs, parameters) {
    const input = inputs[0];
    if (input && input.length > 0) {
      const channelData = input[0];
      
      for (let i = 0; i < channelData.length; i++) {
        this.buffer[this.bytesWritten++] = channelData[i];
        
        if (this.bytesWritten >= this.bufferSize) {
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
    }
    return true;
  }
}
registerProcessor('pcm-processor', PCMProcessor);
`;
      const blob = new Blob([workletCode], { type: 'application/javascript' });
      const workletUrl = URL.createObjectURL(blob);
      await audioContext.audioWorklet.addModule(workletUrl);

      const processor = new AudioWorkletNode(audioContext, 'pcm-processor');
      processor.port.onmessage = (event) => {
        // Route PCM to whichever transport is active — WebSocket (direct)
        // or extension (via postMessage). sendPcmRef is set by the branch
        // above and nulled by cleanup().
        if (sendPcmRef.current) sendPcmRef.current(event.data);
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

    } catch (err: any) {
      console.error('[LiveHook] Start error:', err);
      setError(err.message || 'Failed to start live transcription.');
      setStatus('error');
      cleanup();
    }
  }, [cleanup, localRecording]);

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

    // Signal stop to the appropriate service
    if ((window as any).__soundinkedExtension === true) {
      // Tell the extension to stop — it will forward SOUNDINKED_SESSION_STOP
      // to background, which sends {type:'stop'} to the server and waits
      // for the 'complete' response (carrying the task_id) before tearing
      // down. The 'complete' event flows back through EXTENSION_TRANSCRIPT
      // → processPayload → setCompletedTaskId + setStatus('complete').
      window.postMessage({ 
        source: 'soundinked-app', 
        type: 'EXTENSION_STOP',
        final_segments: finalSegments
      }, '*');
    } else if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'stop', final_segments: finalSegments }));
    }
  }, [localRecording, segments]);

  return {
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
  };
}
