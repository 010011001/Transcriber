const key = 'soundinked.signinDestination';

export function rememberDestination(path: string) {
  try { sessionStorage.setItem(key, path); } catch { /* Storage may be disabled. */ }
}

export function signinDestination() {
  try {
    const path = sessionStorage.getItem(key);
    if (path?.startsWith('/') && new URL(path, location.origin).origin === location.origin) return path;
  } catch { /* Use the dashboard when storage is unavailable. */ }
  return '/transcripts';
}

export function clearDestination() {
  try { sessionStorage.removeItem(key); } catch { /* Storage may be disabled. */ }
}
