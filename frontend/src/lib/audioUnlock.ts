// Mobile audio-playback unlock helper.
//
// iOS/Safari (and some mobile Chrome) block HTMLMediaElement.play() unless the
// FIRST play happens synchronously inside a user gesture. Our TTS/Voice-AI audio
// arrives AFTER a network fetch / WebSocket message, so by then the gesture has
// expired and play() is rejected with NotAllowedError — no sound, volume irrelevant.
//
// The fix: on the user's tap (Speak / Start), synchronously "unlock" a single
// reusable <audio> element by starting a silent play. Once unlocked, that same
// element can be re-used to play real audio later (swap its .src) without a new
// gesture. This module keeps ONE shared unlocked element.
//
// Usage:
//   onTap:            unlockAudio();               // call synchronously in the click handler
//   later (playback): playUrl(url) / playDataUri(b64)

// A 0.05s silent WAV (44-byte header + a little silence), base64. Playing this on
// the first tap satisfies iOS's "play must start in a gesture" rule.
const SILENT_WAV =
  'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=';

let el: HTMLAudioElement | null = null;
let unlocked = false;

function getEl(): HTMLAudioElement {
  if (!el) {
    el = new Audio();
    el.setAttribute('playsinline', 'true'); // iOS: play inline, don't go fullscreen
    el.preload = 'auto';
  }
  return el;
}

/**
 * Call SYNCHRONOUSLY inside a user-gesture handler (button onClick) — before any
 * await. Primes the shared audio element so later programmatic play() works on iOS.
 * Safe to call repeatedly; only the first does real work.
 */
export function unlockAudio(): void {
  const a = getEl();
  try {
    a.muted = true;
    a.src = SILENT_WAV;
    const p = a.play();
    if (p && typeof p.then === 'function') {
      p.then(() => {
        a.pause();
        a.muted = false;
        unlocked = true;
      }).catch(() => {
        // Even a rejected silent play often still "activates" the element on iOS.
        a.muted = false;
      });
    } else {
      a.muted = false;
      unlocked = true;
    }
  } catch {
    /* best-effort */
  }
}

/** True once the shared element has successfully started a (silent) play. */
export function isAudioUnlocked(): boolean {
  return unlocked;
}

/**
 * Play an audio URL (object URL or data URI) on the shared unlocked element.
 * Returns the element so callers can attach onended/onerror. Rejects if play() is
 * blocked (so callers can surface the error instead of failing silently).
 */
export function playUrl(
  url: string,
  { onended, onerror }: { onended?: () => void; onerror?: () => void } = {},
): Promise<HTMLAudioElement> {
  const a = getEl();
  a.muted = false;
  a.src = url;
  a.onended = () => onended?.();
  a.onerror = () => onerror?.();
  const p = a.play();
  return Promise.resolve(p)
    .then(() => a)
    .catch((err) => {
      onerror?.();
      throw err;
    });
}

/** Convenience for base64 WAV payloads (Voice AI agent replies). */
export function playDataUri(
  b64: string,
  opts: { onended?: () => void; onerror?: () => void } = {},
): Promise<HTMLAudioElement> {
  return playUrl(`data:audio/wav;base64,${b64}`, opts);
}
