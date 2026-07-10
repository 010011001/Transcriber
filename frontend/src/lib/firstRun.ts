// First-run welcome state — same device-local localStorage pattern as
// lib/hints.ts. Two independent facts:
//   soundink_first_run_seen   — the welcome banner was dismissed
//   soundink_has_transcripts  — this browser has seen the user own >=1
//                               transcript (drives "Welcome" vs "Welcome back"
//                               in the header; set by the dashboard once it
//                               learns the count)
import { useSyncExternalStore } from 'react';

const FIRST_RUN_KEY = 'soundink_first_run_seen';
const HAS_TRANSCRIPTS_KEY = 'soundink_has_transcripts';
const CHANGE_EVENT = 'soundink:first-run-changed';

function safeGet(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeSet(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
    window.dispatchEvent(new Event(CHANGE_EVENT));
  } catch {
    // Storage unavailable — greeting/banner just won't persist.
  }
}

export function isFirstRunSeen(): boolean {
  return safeGet(FIRST_RUN_KEY) !== null;
}

export function markFirstRunSeen(): void {
  safeSet(FIRST_RUN_KEY, new Date().toISOString());
}

export function hasTranscriptsMarker(): boolean {
  return safeGet(HAS_TRANSCRIPTS_KEY) === 'true';
}

export function setHasTranscriptsMarker(): void {
  if (!hasTranscriptsMarker()) safeSet(HAS_TRANSCRIPTS_KEY, 'true');
}

function subscribe(cb: () => void): () => void {
  window.addEventListener(CHANGE_EVENT, cb);
  window.addEventListener('storage', cb);
  return () => {
    window.removeEventListener(CHANGE_EVENT, cb);
    window.removeEventListener('storage', cb);
  };
}

/** Reactive "has this browser seen the user own transcripts?" —
 *  re-renders the header greeting when the dashboard sets the marker. */
export function useHasTranscripts(): boolean {
  return useSyncExternalStore(subscribe, hasTranscriptsMarker, () => false);
}

/** Reactive "was the welcome banner dismissed?" */
export function useFirstRunSeen(): boolean {
  return useSyncExternalStore(subscribe, isFirstRunSeen, () => true);
}
