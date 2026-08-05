// Shared microphone acquisition for Live Transcription, TTS Translator and
// Voice/Chat AI Assistant. The browser only shows its permission popup while the choice is
// still "ask"; once the user has BLOCKED the mic (or the OS blocks it for the
// browser), getUserMedia rejects instantly with no prompt — so on failure we
// must tell the user exactly how to re-enable it.

/** Marks a failure as mic acquisition (message is user-friendly, show as-is). */
export class MicError extends Error {}

export function micErrorMessage(e: any): string {
  const name = e?.name || '';
  if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') {
    // Once blocked, the browser will NOT re-prompt — the user must unblock
    // manually, so spell out how per platform.
    return 'Microphone access is blocked for this site. To unblock it: ' +
      'On desktop, click the lock/tune icon in the address bar → Site settings → set Microphone to Allow. ' +
      'On Android, open your browser menu → Settings → Site settings → Microphone. ' +
      'On iPhone/iPad, open Settings → your browser (e.g. Safari or Chrome) → Microphone and allow it. ' +
      'Then reload this page and try again.';
  }
  if (name === 'NotFoundError' || name === 'OverconstrainedError' || name === 'DevicesNotFoundError') {
    return 'No microphone was found. Check that a mic is connected and enabled, then try again.';
  }
  if (name === 'NotReadableError' || name === 'TrackStartError') {
    return 'The microphone is in use by another app. Close the other app and try again.';
  }
  return 'Could not access the microphone. Please check your browser permissions and try again.';
}

/**
 * Request the mic, throwing a MicError with an actionable message on failure.
 * Callers MUST await this BEFORE starting any session/WebSocket so the
 * service never starts without a working microphone.
 */
export async function requestMic(
  audio: MediaTrackConstraints | boolean = true,
): Promise<MediaStream> {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new MicError('This browser cannot capture microphone audio. Use a modern browser over HTTPS.');
  }
  try {
    return await navigator.mediaDevices.getUserMedia({ audio });
  } catch (e) {
    throw new MicError(micErrorMessage(e));
  }
}
