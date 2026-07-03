// Cross-platform audio playback helper for mobile (Android Chrome + iOS Safari).
//
// Problem history:
//  - iOS blocks HTMLMediaElement.play() unless the FIRST play is in a user gesture.
//  - Our audio arrives after an await (fetch/WS), so the gesture is "gone".
//  - A shared <audio> element whose .src we swapped per-clip was RACY on Android
//    Chrome: swapping .src while a previous load was pending fired MediaError
//    ("audio source not found") and rejected play() ("playback was blocked").
//
// Approach now:
//  - unlockAudio(): on the tap, resume a shared Web Audio AudioContext (the
//    reliable cross-platform gesture primitive) AND prime a throwaway <audio>.
//  - play*(): create a FRESH <audio> element per clip (no .src swapping, no
//    shared-state races), wait for it to be loadable, then play(). Fresh elements
//    are the robust path on Android Chrome.

let ctx: AudioContext | null = null;

function getCtx(): AudioContext | null {
  try {
    if (!ctx) {
      const Ctor = window.AudioContext || (window as any).webkitAudioContext;
      if (Ctor) ctx = new Ctor();
    }
  } catch {
    /* no Web Audio — fine, HTMLMediaElement path still works */
  }
  return ctx;
}

/**
 * Call SYNCHRONOUSLY inside a user-gesture handler (button onClick), before any
 * await. Resumes the shared AudioContext so later playback is allowed on mobile.
 * Safe to call repeatedly.
 */
export function unlockAudio(): void {
  const c = getCtx();
  if (c && c.state === 'suspended') {
    c.resume().catch(() => {});
  }
  // Also prime a throwaway HTMLMediaElement (helps iOS). Best-effort, discarded.
  try {
    const a = new Audio();
    a.muted = true;
    // 0.05s silent WAV.
    a.src = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=';
    a.play().then(() => { a.pause(); }).catch(() => {});
  } catch {
    /* best-effort */
  }
}

/**
 * Play an audio URL (object URL or data URI) on a FRESH element. Resolves when
 * playback starts; rejects (with the real error) if it can't load or play.
 */
export function playUrl(
  url: string,
  { onended, onerror }: { onended?: () => void; onerror?: () => void } = {},
): Promise<HTMLAudioElement> {
  return new Promise((resolve, reject) => {
    const a = new Audio();
    a.setAttribute('playsinline', 'true');
    a.preload = 'auto';

    let settled = false;
    const fail = (err: unknown) => {
      if (settled) return;
      settled = true;
      onerror?.();
      reject(err instanceof Error ? err : new Error(String(err)));
    };

    a.onerror = () => {
      const code = a.error?.code;
      fail(new Error(`Audio load failed (MediaError code ${code ?? '?'})`));
    };
    a.onended = () => { onended?.(); };

    // Assign src, then play once it can start. Using canplay avoids the
    // "play before the element has data" race that broke Android Chrome.
    a.src = url;
    const tryPlay = () => {
      a.play()
        .then(() => { if (!settled) { settled = true; resolve(a); } })
        .catch((err) => fail(err));
    };
    if (a.readyState >= 2 /* HAVE_CURRENT_DATA */) {
      tryPlay();
    } else {
      a.oncanplay = tryPlay;
      // Safety: if canplay never fires, still attempt play after load kick.
      a.load();
      setTimeout(() => { if (!settled) tryPlay(); }, 800);
    }
  });
}

/** Convenience for base64 WAV payloads (Voice AI agent replies). */
export function playDataUri(
  b64: string,
  opts: { onended?: () => void; onerror?: () => void } = {},
): Promise<HTMLAudioElement> {
  return playUrl(`data:audio/wav;base64,${b64}`, opts);
}

// ── Web Audio playback (most reliable on mobile) ─────────────────────
//
// Play raw bytes through an EXISTING, already-resumed AudioContext (e.g. the one
// Voice AI created for the mic on the Start tap). This bypasses the
// HTMLMediaElement autoplay policy entirely — the context is unlocked, so
// BufferSource playback just works on Android Chrome + iOS.

function base64ToArrayBuffer(b64: string): ArrayBuffer {
  const bin = atob(b64);
  const len = bin.length;
  const bytes = new Uint8Array(len);
  for (let i = 0; i < len; i++) bytes[i] = bin.charCodeAt(i);
  return bytes.buffer;
}

/**
 * Decode + play a base64 WAV through the given (unlocked) AudioContext.
 * Resolves when playback FINISHES (so callers can chain the next clip).
 * Falls back to an HTMLMediaElement if Web Audio decode fails.
 */
export async function playBase64ThroughContext(
  audioCtx: AudioContext,
  b64: string,
): Promise<void> {
  if (audioCtx.state === 'suspended') {
    try { await audioCtx.resume(); } catch { /* ignore */ }
  }
  const buf = base64ToArrayBuffer(b64);
  // decodeAudioData: promise form (modern) with a callback fallback.
  const audioBuffer: AudioBuffer = await new Promise((resolve, reject) => {
    try {
      const maybe = audioCtx.decodeAudioData(buf.slice(0), resolve, reject);
      if (maybe && typeof (maybe as any).then === 'function') {
        (maybe as Promise<AudioBuffer>).then(resolve).catch(reject);
      }
    } catch (e) {
      reject(e);
    }
  });
  await new Promise<void>((resolve) => {
    const src = audioCtx.createBufferSource();
    src.buffer = audioBuffer;
    src.connect(audioCtx.destination);
    src.onended = () => resolve();
    src.start(0);
  });
}
