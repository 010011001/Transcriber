/**
 * chunkedUpload.ts
 *
 * Implements the client-side half of the chunked upload protocol.
 * For files exceeding LARGE_FILE_THRESHOLD_MB the caller should use
 * `chunkedUpload()` instead of posting directly to /transcribe/file.
 *
 * Protocol:
 *   1. POST /transcribe/file/chunk/init  → { session_id, task_id }
 *   2. For each chunk: POST /transcribe/file/chunk/{session_id}
 *      (FormData with fields: chunk_index, chunk)
 *   3. POST /transcribe/file/chunk/{session_id}/finalize → { task_id }
 *   4. On any unrecoverable error: DELETE /transcribe/file/chunk/{session_id}
 *
 * Design notes:
 * - Chunks are uploaded sequentially to allow simple server-side append.
 * - Each chunk is retried up to MAX_CHUNK_RETRIES times with exponential
 *   backoff before the whole upload is aborted.
 * - The duplicate-chunk idempotency guarantee on the server means retries
 *   are always safe, even if the previous attempt partially succeeded.
 * - CHUNK_SIZE_BYTES (75 MB) keeps each request well under Cloudflare's
 *   100 MB and the server's 80 MB hard limit.
 */

import { api } from './api';

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

/** Size of each uploaded chunk. Keep below server MAX_CHUNK_SIZE_MB (80 MB). */
export const CHUNK_SIZE_BYTES = 75 * 1024 * 1024; // 75 MB

/** Files above this threshold use the chunked flow. */
export const LARGE_FILE_THRESHOLD_BYTES = 95 * 1024 * 1024; // 95 MB

/** How many times to retry a single failed chunk before aborting. */
const MAX_CHUNK_RETRIES = 3;

/** Base delay for exponential backoff on chunk retries (ms). */
const RETRY_BASE_MS = 1000;

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface ChunkedUploadOptions {
  /** Called after each chunk lands successfully. value: 0–100 */
  onProgress: (percent: number) => void;
  /** Optional source name (display title) to forward to the backend. */
  sourceName?: string;
  /** AbortSignal to cancel mid-upload (e.g. user clicks cancel button). */
  signal?: AbortSignal;
}

export interface ChunkedUploadResult {
  task_id: string;
  session_id: string;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Upload a single chunk with retry-with-backoff.
 * Returns on success; throws on permanent failure.
 */
async function uploadChunk(
  sessionId: string,
  chunkIndex: number,
  chunkBlob: Blob,
  signal?: AbortSignal,
): Promise<void> {
  let lastError: unknown;

  for (let attempt = 0; attempt < MAX_CHUNK_RETRIES; attempt++) {
    if (signal?.aborted) throw new DOMException('Upload cancelled', 'AbortError');

    try {
      const form = new FormData();
      form.append('chunk_index', String(chunkIndex));
      form.append('chunk', chunkBlob, `chunk_${chunkIndex}`);

      await api.post(`/transcribe/file/chunk/${sessionId}`, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        // Generous timeout: 80 MB over a slow home connection can take a while
        timeout: 300_000,
        signal,
      });
      return; // success
    } catch (err: unknown) {
      lastError = err;

      // Don't retry on cancellation or definitive client/server errors
      if (
        (err as any)?.name === 'AbortError' ||
        (err as any)?.code === 'ERR_CANCELED' ||
        [400, 403, 404, 413].includes((err as any)?.response?.status)
      ) {
        throw err;
      }

      if (attempt < MAX_CHUNK_RETRIES - 1) {
        const delay = RETRY_BASE_MS * Math.pow(2, attempt);
        console.warn(
          `[ChunkedUpload] Chunk ${chunkIndex} attempt ${attempt + 1} failed — ` +
            `retrying in ${delay}ms`,
          err,
        );
        await sleep(delay);
      }
    }
  }

  throw lastError;
}

// ---------------------------------------------------------------------------
// Main export
// ---------------------------------------------------------------------------

/**
 * Upload `file` using the chunked protocol and return the Celery task_id.
 *
 * @throws Rethrows any unrecoverable error after attempting to cancel the
 *         server-side session so orphaned temp files don't accumulate.
 */
export async function chunkedUpload(
  file: File,
  { onProgress, sourceName, signal }: ChunkedUploadOptions,
): Promise<ChunkedUploadResult> {
  const totalChunks = Math.ceil(file.size / CHUNK_SIZE_BYTES);

  // ── Step 1: Init session ─────────────────────────────────────────────────
  const initForm = new FormData();
  initForm.append('filename', file.name);
  initForm.append('total_size', String(file.size));
  initForm.append('total_chunks', String(totalChunks));
  if (sourceName) initForm.append('source_name', sourceName);

  const initResp = await api.post<{ session_id: string; task_id: string }>(
    '/transcribe/file/chunk/init',
    initForm,
    {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 30_000,
      signal,
    },
  );

  const { session_id: sessionId, task_id: taskId } = initResp.data;

  // ── Step 2: Upload chunks sequentially ───────────────────────────────────
  try {
    for (let i = 0; i < totalChunks; i++) {
      if (signal?.aborted) throw new DOMException('Upload cancelled', 'AbortError');

      const start = i * CHUNK_SIZE_BYTES;
      const end = Math.min(start + CHUNK_SIZE_BYTES, file.size);
      const chunkBlob = file.slice(start, end);

      await uploadChunk(sessionId, i, chunkBlob, signal);

      // Progress maps chunks 0→40% of the overall progress bar
      // (40% is the upload phase budget in Processing.tsx)
      onProgress(Math.round(((i + 1) / totalChunks) * 100));
    }

    // ── Step 3: Finalize ────────────────────────────────────────────────────
    await api.post(
      `/transcribe/file/chunk/${sessionId}/finalize`,
      {},
      { timeout: 30_000, signal },
    );

    return { task_id: taskId, session_id: sessionId };
  } catch (err) {
    // ── Cleanup on failure ─────────────────────────────────────────────────
    // Best-effort: tell the server to remove the partial temp file.
    // Don't await — we're already in an error path.
    api
      .delete(`/transcribe/file/chunk/${sessionId}`, { timeout: 10_000 })
      .catch(() => {
        // Ignore — server TTL + cleanup task will handle it eventually
      });

    throw err;
  }
}
