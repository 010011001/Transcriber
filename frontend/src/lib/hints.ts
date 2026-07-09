// First-time-user hints — "seen" tracking.
// One localStorage key holds the list of hint ids the user has dismissed
// (via X, Esc, or an auto-dismiss trigger). Device-local by design: a user
// on a new device sees each hint once more, which is acceptable.

const SEEN_KEY = 'soundink_hints_seen';

export type HintId = 'url_upload' | 'processing' | 'ai_cards' | 'voice_ai';

export function getSeenHints(): string[] {
  try {
    const raw = localStorage.getItem(SEEN_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function isHintSeen(id: HintId): boolean {
  return getSeenHints().includes(id);
}

export function markHintSeen(id: HintId): void {
  try {
    const seen = getSeenHints();
    if (seen.includes(id)) return;
    localStorage.setItem(SEEN_KEY, JSON.stringify([...seen, id]));
  } catch {
    // Storage unavailable (private mode quota etc.) — hint will show again.
  }
}
