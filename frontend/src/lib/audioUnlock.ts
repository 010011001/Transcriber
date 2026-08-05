// Cross-platform audio playback for mobile (Android Chrome + iOS Safari).
//
// History of what did NOT work:
//  - Shared <audio> + .src swap  → race → MediaError on Android.
//  - Fresh <audio> per clip      → still MediaError code 4 (SRC_NOT_SUPPORTED)
//    on Android Chrome, even though the WAV is a standard pcm_s16le 24kHz mono
//    file. Android Chrome's HTMLMediaElement is finicky about our WAV/blob;
//    element-based playback is unreliable here.
//
// What works: decode the raw bytes with the Web Audio API (decodeAudioData) and
// play through a shared AudioContext that we RESUME on the user's tap. This:
//   * decodes the PCM WAV ourselves (no dependence on the element's demuxer),
//   * plays through an unlocked context (bypasses the autoplay policy),
//   * is the same, reliable path on Android Chrome AND iOS Safari.
// A fresh <audio> element remains only as a last-ditch fallback.

let ctx: AudioContext | null = null;

/** Get (lazily create) the shared AudioContext. */
export function getSharedAudioContext(): AudioContext | null {
  try {
    if (!ctx) {
      const Ctor = window.AudioContext || (window as any).webkitAudioContext;
      if (Ctor) ctx = new Ctor();
    }
  } catch {
    /* Web Audio unavailable */
  }
  return ctx;
}

/**
 * Call SYNCHRONOUSLY inside a user-gesture handler (button onClick), before any
 * await. Resumes the shared AudioContext so later decode/playback is allowed.
 * Safe to call repeatedly.
 */
export function unlockAudio(): void {
  const c = getSharedAudioContext();
  if (c && c.state === 'suspended') {
    c.resume().catch(() => {});
  }
}

function decodeAudioData(c: AudioContext, buf: ArrayBuffer): Promise<AudioBuffer> {
  return new Promise((resolve, reject) => {
    try {
      // Some Safari versions only support the callback form; support both.
      const maybe = c.decodeAudioData(buf, resolve, reject);
      if (maybe && typeof (maybe as any).then === 'function') {
        (maybe as Promise<AudioBuffer>).then(resolve).catch(reject);
      }
    } catch (e) {
      reject(e);
    }
  });
}

function base64ToArrayBuffer(b64: string): ArrayBuffer {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes.buffer;
}

/** Play an AudioBuffer through the shared context. Resolves when it finishes. */
function playBuffer(c: AudioContext, audioBuffer: AudioBuffer): Promise<void> {
  return new Promise((resolve) => {
    const src = c.createBufferSource();
    src.buffer = audioBuffer;
    src.connect(c.destination);
    src.onended = () => resolve();
    src.start(0);
  });
}

/**
 * PRIMARY playback path: decode raw audio bytes with Web Audio and play through
 * the shared (unlocked) context. Resolves when playback FINISHES. Throws with a
 * descriptive error if Web Audio is unavailable or decode fails.
 */
export async function playBytes(bytes: ArrayBuffer): Promise<void> {
  const c = getSharedAudioContext();
  if (!c) throw new Error('Web Audio unavailable');
  if (c.state === 'suspended') {
    try { await c.resume(); } catch { /* ignore */ }
  }
  // decodeAudioData detaches the buffer — pass a copy so callers can retry.
  const audioBuffer = await decodeAudioData(c, bytes.slice(0));
  await playBuffer(c, audioBuffer);
}

/** Play a base64 WAV (Voice/Chat AI Assistant replies) via Web Audio. */
export function playBase64(b64: string): Promise<void> {
  return playBytes(base64ToArrayBuffer(b64));
}

/** Play a Blob (TTS /speak response) via Web Audio. */
export async function playBlob(blob: Blob): Promise<void> {
  const buf = await blob.arrayBuffer();
  return playBytes(buf);
}

// ── Last-resort HTMLMediaElement fallback (only if Web Audio decode fails) ──
export function playUrlElement(
  url: string,
  { onended, onerror }: { onended?: () => void; onerror?: () => void } = {},
): Promise<void> {
  return new Promise((resolve, reject) => {
    const a = new Audio();
    a.setAttribute('playsinline', 'true');
    let settled = false;
    a.onerror = () => {
      if (settled) return; settled = true;
      onerror?.();
      reject(new Error(`element load failed (MediaError ${a.error?.code ?? '?'})`));
    };
    a.onended = () => onended?.();
    a.src = url;
    a.play().then(() => { if (!settled) { settled = true; resolve(); } })
            .catch((e) => { if (!settled) { settled = true; onerror?.(); reject(e); } });
  });
}
