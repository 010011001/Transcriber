/**
 * chunkedUpload.ts
 *
 * Implements the client-side half of the chunked upload protocol.
 * For files exceeding LARGE_FILE_THRESHOLD_MB the caller should use
 * `chunkedUpload()` instead of posting directly to /transcribe/file.
 *
 * Protocol:
 *   1. POST /transcribe/file/chunk/init  → { session_id, task_id }
 *   2. For each chunk (up to MAX_CONCURRENT in parallel):
 *      POST /transcribe/file/chunk/{session_id}
 *      (FormData with fields: chunk_index, chunk)
 *   3. POST /transcribe/file/chunk/{session_id}/finalize → { task_id }
 *   4. On any unrecoverable error: DELETE /transcribe/file/chunk/{session_id}
 *
 * Design notes:
 * - Chunks are uploaded concurrently (pool of MAX_CONCURRENT = 4) so that
 *   multiple TCP connections run simultaneously, saturating available bandwidth
 *   despite per-connection throughput limits imposed by Cloudflare/NGINX.
 * - Each chunk is retried up to MAX_CHUNK_RETRIES times with exponential
 *   backoff before the whole upload is aborted.
 * - The duplicate-chunk idempotency guarantee on the server means retries
 *   are always safe, even if the previous attempt partially succeeded.
 * - The server saves each chunk as an independent file, so uploads are
 *   completely order-independent and thread-safe on the backend.
 */

import { api } from './api';

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

/** Size of each uploaded chunk. Keep below server MAX_CHUNK_SIZE_MB (80 MB). */
export const CHUNK_SIZE_BYTES = 5 * 1024 * 1024; // 5 MB chunks

/** Files above this threshold use the chunked flow. */
export const LARGE_FILE_THRESHOLD_BYTES = 5 * 1024 * 1024; // 5 MB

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
      timeout: 30_000,
      signal,
    },
  );

  const { session_id: sessionId, task_id: taskId } = initResp.data;

  // ── Step 2: Upload chunks concurrently (pool of MAX_CONCURRENT) ─────────
  const MAX_CONCURRENT = 2;

  try {
    let chunksCompleted = 0;
    let currentIndex = 0;
    let activeUploads = 0;

    await new Promise<void>((resolve, reject) => {
      function startNext() {
        if (signal?.aborted) {
          return reject(new DOMException('Upload cancelled', 'AbortError'));
        }

        if (currentIndex >= totalChunks) {
          // No more chunks to dispatch — resolve once all in-flight finish
          if (activeUploads === 0) resolve();
          return;
        }

        const i = currentIndex++;
        activeUploads++;

        const start = i * CHUNK_SIZE_BYTES;
        const end = Math.min(start + CHUNK_SIZE_BYTES, file.size);
        const chunkBlob = file.slice(start, end);

        uploadChunk(sessionId, i, chunkBlob, signal)
          .then(() => {
            chunksCompleted++;
            // Progress: each completed chunk advances the bar proportionally
            onProgress(Math.round((chunksCompleted / totalChunks) * 100));
            activeUploads--;
            startNext();
          })
          .catch((err) => {
            // Retry logic is fully isolated inside uploadChunk().
            // If all retries exhausted, propagate here to cancel the upload.
            reject(err);
          });
      }

      // Bootstrap the pool with up to MAX_CONCURRENT initial uploads
      for (let i = 0; i < MAX_CONCURRENT && i < totalChunks; i++) {
        startNext();
      }
    });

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
