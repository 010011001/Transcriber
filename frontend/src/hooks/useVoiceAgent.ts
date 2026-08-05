import { useCallback, useRef, useState } from 'react';
import { fetchWsTicket } from '../lib/api';
import { unlockAudio, playBase64, playUrlElement } from '../lib/audioUnlock';
import { requestMic, MicError } from '../lib/mic';

// Voice Agent (Feature 3) hook: a self-built spoken conversation loop.
//   mic (PCM16 16kHz) --WS--> /ws/voice-agent
//     -> AssemblyAI STT -> Ollama reply -> Orpheus TTS -> played back here.
//
// v1 scope: no reconnect/resilience (that lives in the live hook). If the
// socket drops, the session ends and the user restarts.

export type VoiceStatus = 'idle' | 'connecting' | 'active' | 'error';

export interface ConversationTurn {
  id: number;
  role: 'user' | 'agent';
  text: string;
}

const WORKLET_CODE = `
class PCMProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opts = (options && options.processorOptions) || {};
    this.inputRate = opts.inputRate || sampleRate;
    this.targetRate = opts.targetRate || 16000;
    this.ratio = this.inputRate / this.targetRate;
    this.bufferSize = 4096;
    this.buffer = new Float32Array(this.bufferSize);
    this.bytesWritten = 0;
    this.srcPos = 0;
  }
  process(inputs) {
    const input = inputs[0];
    if (input && input.length > 0) {
      const ch = input[0];
      if (this.ratio <= 1.0001) {
        for (let i = 0; i < ch.length; i++) {
          this.buffer[this.bytesWritten++] = ch[i];
          if (this.bytesWritten >= this.bufferSize) this._flush();
        }
      } else {
        while (this.srcPos < ch.length) {
          const idx = Math.floor(this.srcPos);
          const frac = this.srcPos - idx;
          const s0 = ch[idx];
          const s1 = idx + 1 < ch.length ? ch[idx + 1] : s0;
          this.buffer[this.bytesWritten++] = s0 + (s1 - s0) * frac;
          if (this.bytesWritten >= this.bufferSize) this._flush();
          this.srcPos += this.ratio;
        }
        this.srcPos -= ch.length;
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

export interface UseVoiceAgentResult {
  status: VoiceStatus;
  turns: ConversationTurn[];
  partial: string;
  error: string | null;
  agentSpeaking: boolean;
  start: (profileId: string | null) => Promise<void>;
  stop: () => void;
}

export function useVoiceAgent(): UseVoiceAgentResult {
  const [status, setStatus] = useState<VoiceStatus>('idle');
  const [turns, setTurns] = useState<ConversationTurn[]>([]);
  const [partial, setPartial] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [agentSpeaking, setAgentSpeaking] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const workletUrlRef = useRef<string | null>(null);
  const turnIdRef = useRef(0);
  const audioQueueRef = useRef<string[]>([]);
  const playingRef = useRef(false);
  // Mirrors agentSpeaking for the worklet callback, which is wired up once and
  // would otherwise close over the initial state value forever. `playingRef`
  // alone is not enough: it dips to false BETWEEN queued chunks, which would
  // briefly unmute the mic mid-reply.
  const speakingRef = useRef(false);

  const cleanup = useCallback(() => {
    try { wsRef.current?.close(); } catch { /* noop */ }
    wsRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (audioCtxRef.current) { try { void audioCtxRef.current.close(); } catch { /* noop */ } }
    audioCtxRef.current = null;
    if (workletUrlRef.current) { URL.revokeObjectURL(workletUrlRef.current); workletUrlRef.current = null; }
    audioQueueRef.current = [];
    playingRef.current = false;
    // Must clear too, or a session that ended mid-reply leaves the gate shut
    // and the NEXT session's mic is dead on arrival.
    speakingRef.current = false;
  }, []);

  // Play queued agent audio replies one at a time so they don't overlap.
  // PRIMARY path: decode + play through the mic's AudioContext (created + resumed
  // on the Start tap → guaranteed unlocked on Android Chrome + iOS, bypasses the
  // HTMLMediaElement autoplay policy). FALLBACK: a fresh <audio> element.
  const playNext = useCallback(() => {
    if (playingRef.current) return;
    const b64 = audioQueueRef.current.shift();
    if (!b64) {
      // Queue drained AND nothing playing — the agent has genuinely stopped
      // making sound, which is the only moment the mic may reopen.
      speakingRef.current = false;
      setAgentSpeaking(false);
      return;
    }
    playingRef.current = true;
    speakingRef.current = true;
    setAgentSpeaking(true);
    const done = () => { playingRef.current = false; playNext(); };

    // PRIMARY: Web Audio decode+play via the shared unlocked context. FALLBACK:
    // HTMLMediaElement from a data URI. Surface the root (Web Audio) error if both fail.
    playBase64(b64)
      .then(done)
      .catch((webAudioErr) => {
        playUrlElement(`data:audio/wav;base64,${b64}`, { onended: done, onerror: done })
          .then(done)
          .catch((elErr) => {
            setError(`Audio playback failed (webaudio: ${webAudioErr?.message || webAudioErr}; element: ${elErr?.message || elErr})`);
            done();
          });
      });
  }, []);

  /**
   * End the session — but let the assistant answer what it already heard.
   *
   * AssemblyAI only finalises a turn after a pause, so closing the socket the
   * instant End is pressed threw away the last thing said: no final, no reply,
   * and from the user's side the assistant simply ignored them. The server
   * drains the pending turn (drain_final_turn) and closes when it is delivered;
   * we release the mic straight away so the recording indicator goes out, keep
   * the socket open to receive that reply, and hard-close on a backstop timer
   * so a stuck turn cannot strand the UI.
   */
  const stop = useCallback(() => {
    // Mic off immediately — the indicator must respond to the click.
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;

    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify({ type: 'stop' }));
        setStatus('idle');
        ws.addEventListener('close', () => cleanup(), { once: true });
        window.setTimeout(() => cleanup(), 20000);
        return;
      } catch { /* fall through to an immediate close */ }
    }
    cleanup();
    setStatus('idle');
  }, [cleanup]);

  const start = useCallback(async (profileId: string | null) => {
    // Unlock audio playback on this tap (mobile/iOS): agent replies arrive later
    // over the WebSocket, outside any gesture, so we must prime the shared audio
    // element NOW while we still have the user's activation.
    unlockAudio();
    setError(null);
    setTurns([]);
    setPartial('');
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
      const ws = new WebSocket(`${proto}//${host}/ws/voice-agent?ticket=${encodeURIComponent(ticket)}`);
      wsRef.current = ws;

      const ready = await new Promise<boolean>((resolve) => {
        const to = setTimeout(() => resolve(false), 10000);
        ws.onopen = () => {
          ws.send(JSON.stringify({ type: 'start', profile_id: profileId }));
        };
        ws.onmessage = (ev) => {
          let data: any;
          try { data = JSON.parse(ev.data); } catch { return; }
          if (data.type === 'ready') { clearTimeout(to); resolve(true); }
          else if (data.type === 'error') {
            clearTimeout(to);
            setError(data.message || 'Voice/Chat AI Assistant error');
            resolve(false);
          }
        };
        ws.onerror = () => { clearTimeout(to); resolve(false); };
        // A server close BEFORE `ready` (e.g. 4003 "No credits available" or the
        // Pro gate) arrives here, not via onmessage — surface its reason instead
        // of the generic "Could not start" text below.
        ws.onclose = (ev) => {
          clearTimeout(to);
          if (ev.code >= 4000 && ev.reason) setError(ev.reason);
          resolve(false);
        };
      });

      if (!ready) {
        setStatus('error');
        if (!error) setError('Could not start Voice/Chat AI Assistant. Please try again.');
        cleanup();
        return;
      }

      // Ongoing message handler for the live conversation.
      ws.onmessage = (ev) => {
        let data: any;
        try { data = JSON.parse(ev.data); } catch { return; }
        switch (data.type) {
          case 'partial_user':
            setPartial(data.text || '');
            break;
          case 'transcript_user':
            setPartial('');
            setTurns((prev) => [...prev, { id: ++turnIdRef.current, role: 'user', text: data.text }]);
            break;
          case 'agent_reply':
          // Idle nudges ("Are you still there?") arrive as fillers. They belong
          // on screen alongside the speech, but the server deliberately keeps
          // them out of history — they are stage direction, not conversation.
          case 'agent_filler':
            setTurns((prev) => [...prev, { id: ++turnIdRef.current, role: 'agent', text: data.text }]);
            break;
          case 'session_ending':
            // The server is winding a silent session down and says so before
            // closing, so this reads as intended rather than as a dropped call.
            setError('Ended — no one was speaking. Press Start to talk again.');
            break;
          case 'agent_audio':
            audioQueueRef.current.push(data.audio_b64);
            playNext();
            break;
          case 'voice_degraded':
            // Speech synthesis broke; the conversation has NOT. Replies keep
            // arriving as text and the mic still works, so this is a notice on
            // the transcript rather than an error that stops the session —
            // ending it here would throw away a working conversation.
            setTurns((prev) => [...prev, {
              id: ++turnIdRef.current, role: 'agent',
              text: data.message ||
                "My voice isn't working right now, so I'll reply in text from here. "
                + 'You can keep speaking or type — I can still hear you.',
            }]);
            // The gate keys off playback, and no audio is coming — release it
            // or the mic stays shut for the rest of the call.
            speakingRef.current = false;
            setAgentSpeaking(false);
            break;
          case 'error':
            setError(data.message || 'Voice/Chat AI Assistant error');
            break;
        }
      };
      // Server-initiated drop mid-session: tear down the mic/audio and return to
      // idle. The previous check read a STALE `status` from this callback's
      // closure (captured at start(), when it was still 'connecting'), so it
      // never reset AND never called cleanup() — leaving the mic open until the
      // user pressed End. Always clean up; surface an app-level close reason.
      ws.onclose = (ev) => {
        cleanup();
        setStatus((prev) => (prev === 'active' || prev === 'connecting' ? 'idle' : prev));
        if (ev.code >= 4000 && ev.reason) setError(ev.reason);
      };

      // Mic -> PCM16 worklet -> WS.
      const audioContext = new AudioContext();
      if (audioContext.state === 'suspended') await audioContext.resume();
      audioCtxRef.current = audioContext;
      const source = audioContext.createMediaStreamSource(stream);
      const blob = new Blob([WORKLET_CODE], { type: 'application/javascript' });
      const workletUrl = URL.createObjectURL(blob);
      workletUrlRef.current = workletUrl;
      await audioContext.audioWorklet.addModule(workletUrl);
      const processor = new AudioWorkletNode(audioContext, 'pcm-processor', {
        processorOptions: { inputRate: audioContext.sampleRate, targetRate: 16000 },
      });
      processor.port.onmessage = (e) => {
        // HARD MIC GATE. Nothing leaves this browser while the agent is still
        // audibly speaking.
        //
        // The server also refuses audio during its REPLYING state, but it can
        // only ESTIMATE when playback ends — it releases the turn as soon as
        // the audio has been SENT. The browser is the only place that knows
        // when the sound actually stopped (decode time, autoplay unlock and
        // network jitter all shift it). Without this gate the mic was live
        // while the reply was still coming out of the speakers, so the user
        // could talk over it and, worse, the mic re-transcribed the agent's
        // own voice back into the conversation.
        //
        // A ref, not the agentSpeaking state: this closure is created once when
        // the worklet is wired up and would capture the initial `false` forever.
        if (speakingRef.current) return;
        const w = wsRef.current;
        if (w && w.readyState === WebSocket.OPEN) w.send(e.data);
      };
      source.connect(processor);
      processor.connect(audioContext.destination);

      setStatus('active');
    } catch (e: any) {
      setStatus('error');
      setError(e instanceof MicError ? e.message : 'Could not start Voice/Chat AI Assistant. Please try again.');
      cleanup();
    }
  }, [cleanup, error, playNext, status]);

  return { status, turns, partial, error, agentSpeaking, start, stop };
}
