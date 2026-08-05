/**
 * Centralized error → user-friendly message mapping.
 * Used by ToastContext to translate API errors into readable toast messages.
 */

export type ToastType = 'error' | 'warning' | 'info' | 'success';

export interface ToastData {
  message: string;
  type: ToastType;
}

/* ── Error code map ─────────────────────────────────────────────── */
const ERROR_MAP: Record<string, ToastData> = {
  insufficient_credits:    { type: 'error',   message: 'Not enough credits. Purchase more to continue.' },
  ai_card_limit:           { type: 'warning', message: "You've reached your AI card limit for this transcript." },
  free_tier_locked:        { type: 'info',    message: 'This feature requires a paid plan. Upgrade to unlock it.' },
  server_busy:             { type: 'warning', message: 'Server is at capacity. Please try again shortly.' },
  all_keys_busy:           { type: 'warning', message: 'All translation servers are busy. Please try again in a few minutes.' },
  file_too_large:          { type: 'error',   message: 'File is too large. Maximum allowed size exceeded.' },
  empty_file:              { type: 'error',   message: 'The uploaded file is empty.' },
  unauthorized:            { type: 'error',   message: 'Session expired. Please log in again.' },
  forbidden:               { type: 'error',   message: "You don't have permission to do this." },
  translation_failed:      { type: 'error',   message: 'Translation failed. Please try again.' },
  translation_incomplete:  { type: 'warning', message: 'Translation was incomplete. Please try again.' },
  not_found:               { type: 'error',   message: 'Resource not found.' },
  processing_failed:       { type: 'error',   message: 'Processing failed. Please try again.' },
  invalid_url:             { type: 'error',   message: 'Invalid URL. Please check and try again.' },
  duration_limit:          { type: 'warning', message: 'File exceeds the maximum duration for your plan.' },
};

/* ── HTTP status fallback map ───────────────────────────────────── */
const STATUS_MAP: Record<number, ToastData> = {
  400: { type: 'error',   message: 'Invalid request. Please check your input.' },
  401: { type: 'error',   message: 'Session expired. Please log in again.' },
  403: { type: 'error',   message: "You don't have permission to do this." },
  402: { type: 'error',   message: 'Not enough credits. Purchase more to continue.' },
  404: { type: 'error',   message: 'Resource not found.' },
  413: { type: 'error',   message: 'File is too large. Maximum allowed size exceeded.' },
  429: { type: 'warning', message: 'Too many requests. Please wait a moment.' },
  500: { type: 'error',   message: 'Server error. Please try again later.' },
  502: { type: 'warning', message: 'Server is temporarily unavailable. Please try again.' },
  503: { type: 'warning', message: 'Server is at capacity. Please try again shortly.' },
};

/**
 * Pattern-based matching for raw API error messages.
 * Catches common backend error strings and maps them to clean messages
 * so internal details (file paths, stack traces) never leak to users.
 */
const PATTERN_MAP: Array<{ pattern: RegExp; result: ToastData }> = [
  // URL transcription temporarily disabled (server feature flag) — show the real guidance.
  { pattern: /temporarily unavailable/i,   result: { type: 'warning', message: 'URL/link transcription is temporarily unavailable. Please upload an audio or video file instead — file transcription is working normally.' } },
  // URL / download errors (yt-dlp)
  { pattern: /unsupported url/i,           result: { type: 'error',   message: 'This URL is not supported. Please use a YouTube, Vimeo, or direct media link.' } },
  { pattern: /failed to download/i,        result: { type: 'error',   message: 'Could not download the video. The link may be private, removed, or unsupported.' } },
  { pattern: /video.*unavailable/i,         result: { type: 'error',   message: 'This video is unavailable. It may be private, removed, or region-locked.' } },
  { pattern: /sign in to confirm/i,         result: { type: 'error',   message: 'This video requires authentication and cannot be downloaded.' } },
  { pattern: /private video/i,              result: { type: 'error',   message: 'This video is private and cannot be accessed.' } },
  { pattern: /age.?restrict/i,             result: { type: 'error',   message: 'This video is age-restricted and cannot be downloaded.' } },
  { pattern: /copyright/i,                  result: { type: 'error',   message: 'This video is blocked due to copyright restrictions.' } },
  { pattern: /geo.?restrict|geo.?block/i,  result: { type: 'error',   message: 'This video is not available in the server\'s region.' } },
  { pattern: /live.?stream|is live/i,       result: { type: 'warning', message: 'Live streams cannot be transcribed. Please wait until the stream ends.' } },
  { pattern: /invalid url/i,               result: { type: 'error',   message: 'Invalid URL. Please enter a valid YouTube or video link.' } },
  { pattern: /must use http/i,             result: { type: 'error',   message: 'Invalid URL. Only http and https links are supported.' } },

  // File / upload errors
  { pattern: /unsupported file/i,          result: { type: 'error',   message: 'Unsupported file type. Please upload MP3, WAV, MP4, or MOV.' } },
  { pattern: /empty file/i,                result: { type: 'error',   message: 'The uploaded file is empty.' } },
  { pattern: /file size exceeds/i,         result: { type: 'error',   message: 'File is too large. Maximum allowed size exceeded.' } },
  { pattern: /no audio/i,                  result: { type: 'error',   message: 'No audio track found in this file.' } },

  // Direct-to-R2 upload failures. Without these the browser's specific reason
  // ("Upload failed with status 403", "Network error during upload") fell
  // through to the generic "Something went wrong", so a real 2026-08-05 failure
  // could not be diagnosed afterwards — the only copy of the cause was in that
  // person's browser console.
  { pattern: /network error during upload/i, result: { type: 'error', message: 'The upload was interrupted — your connection dropped partway. Please try again.' } },
  { pattern: /upload failed with status/i,   result: { type: 'error', message: 'The upload was rejected by our file storage. Please try again; if it keeps happening, tell us.' } },
  { pattern: /upload aborted/i,              result: { type: 'error', message: 'The upload stopped before it finished. Please try again.' } },

  // Processing / worker errors
  { pattern: /ffmpeg|audio extract/i,      result: { type: 'error',   message: 'Failed to process the audio. The file may be corrupted.' } },
  { pattern: /transcription failed/i,      result: { type: 'error',   message: 'Transcription failed. Please try again.' } },
  { pattern: /insufficient credits/i,      result: { type: 'error',   message: 'Not enough credits. Purchase more to continue.' } },
  { pattern: /capacity|busy/i,             result: { type: 'warning', message: 'Server is at capacity. Please try again shortly.' } },
  { pattern: /timed? ?out/i,               result: { type: 'warning', message: 'Request timed out. Please try again.' } },
  { pattern: /not found/i,                 result: { type: 'error',   message: 'Resource not found.' } },
  { pattern: /rate.?limit/i,               result: { type: 'warning', message: 'Rate limit reached. Please try again in a moment.' } },
  { pattern: /connection.?(refused|error|reset)/i, result: { type: 'error', message: 'Could not connect to the processing server. Please try again.' } },
];

/**
 * Resolve an API error into a user-friendly toast.
 * Priority: errCode → HTTP status → errMsg → generic fallback.
 */
export function getErrorResult(
  errCode?: string,
  errMsg?: string,
  status?: number,
): ToastData {
  // 1. Known error code
  if (errCode && ERROR_MAP[errCode]) return ERROR_MAP[errCode];

  // 2. Pattern match on raw error message (catches "Invalid URL format: ...", etc.)
  if (errMsg) {
    for (const { pattern, result } of PATTERN_MAP) {
      if (pattern.test(errMsg)) return result;
    }
  }

  // 3. HTTP status fallback
  if (status && STATUS_MAP[status]) return STATUS_MAP[status];

  // 4. Generic fallback
  return {
    type: 'error',
    message: errMsg || 'Something went wrong. Please try again.',
  };
}

/**
 * Extract error details from an Axios-style error object.
 * Works with both axios and fetch-style error shapes.
 */
export function parseApiError(err: unknown): ToastData {
  const axiosErr = err as {
    response?: {
      status?: number;
      data?: { detail?: any; error?: string; message?: string };
    };
  };

  const detailObj = axiosErr.response?.data?.detail;
  const errCode =
    (typeof detailObj === 'object' ? detailObj?.error : undefined) ||
    axiosErr.response?.data?.error;
  const errMsg =
    (typeof detailObj === 'object' ? detailObj?.message : undefined) ||
    axiosErr.response?.data?.message ||
    (typeof detailObj === 'string' ? detailObj : undefined);
  const status = axiosErr.response?.status;

  return getErrorResult(errCode, errMsg, status);
}

/**
 * Sanitize a raw error string (e.g. from task status) into a user-friendly message.
 * Use this when you have a plain error string, not an Axios error object.
 */
export function sanitizeErrorMessage(raw: string): string {
  if (!raw) return 'Something went wrong. Please try again.';

  for (const { pattern, result } of PATTERN_MAP) {
    if (pattern.test(raw)) return result.message;
  }

  // If it still looks like a raw backend error (contains stack traces,
  // file paths, WARNING:, ERROR:, etc.), return a generic message
  if (/WARNING:|ERROR:|Traceback|File "|\/.+\//i.test(raw)) {
    return 'Processing failed. Please try again or use a different file/link.';
  }

  return raw;
}
