import { useCallback, useRef, useState } from 'react';
import { fetchWsTicket } from '../lib/api';
import { PCM_WORKLET_CODE } from '../lib/pcmWorklet';
import { requestMic, MicError } from '../lib/mic';

// TTS Translator live transcribe (Feature 2 live-text): streams mic PCM16 to
// /ws/tts-translator and accumulates the live transcript text as the user speaks.
// The WS gates entry on usable credits (paid, or free for trial users); the
// capture itself is billed by the translate step after stop.

export type TranscribeStatus = 'idle' | 'connecting' | 'recording' | 'stopped';

export interface UseTtsLiveTranscribeResult {
  status: TranscribeStatus;
  liveText: string;         // accumulated transcript so far
  error: string | null;
  start: (sourceLangCode: string) => Promise<void>;
  stop: () => Promise<string>;  // resolves with the final transcript
}

export function useTtsLiveTranscribe(): UseTtsLiveTranscribeResult {
  const [status, setStatus] = useState<TranscribeStatus>('idle');
  const [liveText, setLiveText] = useState('');
  const [error, setError] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const workletUrlRef = useRef<string | null>(null);
  const textRef = useRef('');                    // authoritative accumulated text
  const doneResolveRef = useRef<((t: string) => void) | null>(null);

  const cleanup = useCallback(() => {
    try { wsRef.current?.close(); } catch { /* noop */ }
    wsRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (audioCtxRef.current) { try { void audioCtxRef.current.close(); } catch { /* noop */ } }
    audioCtxRef.current = null;
    if (workletUrlRef.current) { URL.revokeObjectURL(workletUrlRef.current); workletUrlRef.current = null; }
  }, []);

  const appendText = useCallback((chunk: string) => {
    const t = chunk.trim();
    if (!t) return;
    textRef.current = textRef.current ? `${textRef.current} ${t}` : t;
    setLiveText(textRef.current);
  }, []);

  const start = useCallback(async (sourceLangCode: string) => {
    setError(null);
    setLiveText('');
    textRef.current = '';
    setStatus('connecting');
    try {
      // Mic FIRST — if it's blocked/missing we bail with an actionable
      // message and never open the session.
      const stream = await requestMic();
      streamRef.current = stream;

      // F-001: single-use 30s ticket instead of a JWT in the URL (the auth
      // cookie is httpOnly — JS can't read it, and tickets don't leak in logs).
      const ticket = await fetchWsTicket();
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const host = import.meta.env.VITE_API_URL
        ? new URL(import.meta.env.VITE_API_URL).host
        : window.location.host;
      const ws = new WebSocket(`${proto}//${host}/ws/tts-translator?ticket=${encodeURIComponent(ticket)}`);
      wsRef.current = ws;

      const ready = await new Promise<boolean>((resolve) => {
        const to = setTimeout(() => resolve(false), 10000);
        ws.onopen = () => ws.send(JSON.stringify({ type: 'start', source_lang_code: sourceLangCode }));
        ws.onmessage = (ev) => {
          let data: any;
          try { data = JSON.parse(ev.data); } catch { return; }
          if (data.type === 'ready') { clearTimeout(to); resolve(true); }
          else if (data.type === 'error') { clearTimeout(to); setError(data.message || 'Transcribe error'); resolve(false); }
        };
        ws.onerror = () => { clearTimeout(to); resolve(false); };
      });

      if (!ready) {
        setStatus('idle');
        if (!error) setError('Could not start live transcription. Please try again.');
        cleanup();
        return;
      }

      // Ongoing handler: accumulate transcript chunks; resolve stop() on 'done'.
      ws.onmessage = (ev) => {
        let data: any;
        try { data = JSON.parse(ev.data); } catch { return; }
        if (data.type === 'transcript') appendText(data.text || '');
        else if (data.type === 'done') {
          doneResolveRef.current?.(textRef.current);
          doneResolveRef.current = null;
        }
      };
      ws.onclose = () => {
        // If a stop() is awaiting and the socket closed without 'done', resolve anyway.
        doneResolveRef.current?.(textRef.current);
        doneResolveRef.current = null;
      };

      // Mic → PCM16 worklet → WS.
      const audioContext = new AudioContext();
      if (audioContext.state === 'suspended') await audioContext.resume();
      audioCtxRef.current = audioContext;
      const source = audioContext.createMediaStreamSource(stream);
      const blob = new Blob([PCM_WORKLET_CODE], { type: 'application/javascript' });
      const workletUrl = URL.createObjectURL(blob);
      workletUrlRef.current = workletUrl;
      await audioContext.audioWorklet.addModule(workletUrl);
      const processor = new AudioWorkletNode(audioContext, 'pcm-processor', {
        processorOptions: { inputRate: audioContext.sampleRate, targetRate: 16000 },
      });
      processor.port.onmessage = (e) => {
        const w = wsRef.current;
        if (w && w.readyState === WebSocket.OPEN) w.send(e.data);
      };
      source.connect(processor);
      processor.connect(audioContext.destination);

      setStatus('recording');
    } catch (e: any) {
      setStatus('idle');
      setError(e instanceof MicError ? e.message : 'Could not start recording. Please try again.');
      cleanup();
    }
  }, [cleanup, error, appendText]);

  const stop = useCallback(async (): Promise<string> => {
    setStatus('stopped');
    const ws = wsRef.current;
    const finalText = await new Promise<string>((resolve) => {
      doneResolveRef.current = resolve;
      // Stop the mic immediately so no more audio is captured.
      streamRef.current?.getTracks().forEach((t) => t.stop());
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: 'stop' }));
      } else {
        resolve(textRef.current);
      }
      // Safety: never hang if the server doesn't send 'done'.
      setTimeout(() => {
        if (doneResolveRef.current) { doneResolveRef.current(textRef.current); doneResolveRef.current = null; }
      }, 6000);
    });
    cleanup();
    return finalText;
  }, [cleanup]);

  return { status, liveText, error, start, stop };
}
