import { api } from './api';
import { UPLOAD } from './plans';

export interface R2UploadOptions {
  onProgress?: (percent: number) => void;
}

const FAIL_PATH = '/transcribe/file/r2/fail';

/** Tell the server the upload died — in a way that survives the page closing.
 *
 * This used to be `await api.post(...)`, with a comment claiming keepalive.
 * It never had it: `api` is axios, axios is XMLHttpRequest, and XHR has no
 * keepalive — a request issued while the page is unloading is simply
 * cancelled. So the one case the report exists for (the tab going away
 * mid-upload) was the exact case it could not cover.
 *
 * Diagnosed 2026-08-25 from "Sale Force.mp4": /r2/init 200, no /r2/finalize,
 * no /r2/fail, and the page's 60s notification poll stopping dead mid-upload.
 * Across the whole retained log window: 6 uploads started, 5 finalized,
 * 0 failure reports EVER received. The user waited 2h for the sweeper to
 * write it off with a message that cannot say why, because nothing told us.
 *
 * fetch(keepalive) is the primary: it keeps the JSON content-type the
 * endpoint's pydantic model needs, and credentials:'include' carries the
 * httpOnly si_access cookie exactly as axios' withCredentials does.
 * sendBeacon is the fallback — same guarantee, but the body must be a Blob
 * with an explicit type or it is sent as text/plain and the endpoint 422s.
 *
 * Fire-and-forget by design: the upload has already failed, and a failure to
 * report a failure must never replace the real error the caller is about to
 * throw. The sweeper remains the backstop for whatever still gets through.
 */
export function reportUploadFailure(task_id: string, reason: string): void {
  const url = `${api.defaults.baseURL || ''}${FAIL_PATH}`;
  const body = JSON.stringify({ task_id, reason });

  try {
    if (typeof fetch === 'function') {
      void fetch(url, {
        method: 'POST',
        body,
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        keepalive: true,
      }).catch(() => undefined);
      return;
    }
  } catch { /* fall through to the beacon */ }

  try {
    navigator.sendBeacon?.(url, new Blob([body], { type: 'application/json' }));
  } catch { /* the sweeper is the backstop */ }
}

// ── "you have an upload in flight" guard ──────────────────────────────────
// Most strandings are somebody closing the tab without realising the upload
// dies with it. The browser shows its own generic wording; custom text has
// been ignored since 2016, so we only need to opt in.
let inFlightUploads = 0;

function unloadGuard(event: BeforeUnloadEvent) {
  event.preventDefault();
  event.returnValue = '';
  return '';
}

function holdUnloadGuard() {
  inFlightUploads += 1;
  if (inFlightUploads === 1 && typeof window !== 'undefined') {
    window.addEventListener('beforeunload', unloadGuard);
  }
}

function releaseUnloadGuard() {
  inFlightUploads = Math.max(0, inFlightUploads - 1);
  if (inFlightUploads === 0 && typeof window !== 'undefined') {
    window.removeEventListener('beforeunload', unloadGuard);
  }
}

/** Test seam: how many uploads currently hold the unload guard. */
export function _inFlightUploadCount(): number {
  return inFlightUploads;
}

export async function r2Upload(file: File, options?: R2UploadOptions): Promise<{ task_id: string }> {
  // 0. Client-side file size check. Courtesy only — it saves a wasted round
  // trip on an obviously oversized file. The real enforcement is server-side:
  // the limit is checked before signing, the byte count is baked into the
  // presigned URL so R2 will not store more, and finalize re-checks what
  // actually landed. Keep this in step with R2_MAX_UPLOAD_MB.
  const MAX_FILE_BYTES = UPLOAD.maxBytes;
  if (file.size > MAX_FILE_BYTES) {
    throw new Error('FILE_TOO_LARGE');
  }

  const sourceName = file.name;
  
  // 1. Init
  const initResp = await api.post('/transcribe/file/r2/init', {
    filename: file.name,
    content_type: file.type || 'application/octet-stream',
    content_length: file.size,
    source_name: sourceName,
  });
  
  const { task_id, presigned_url, object_key } = initResp.data;
  
  // 2. Upload directly to R2 using XMLHttpRequest to get accurate progress
  //
  // The bytes go browser -> Cloudflare, so the SERVER never sees this leg and
  // cannot tell whether it worked. If it breaks, only we know — and until
  // 2026-08-05 we told the user ("Transcription failed") and told the server
  // nothing, leaving the task at pending/uploading for a week while the person
  // had already been shown a failure. So a rejection is reported before it is
  // re-thrown.
  holdUnloadGuard();
  try {
    await new Promise<void>((resolve, reject) => {
      const xhr = new XMLHttpRequest();

      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && options?.onProgress) {
          const percent = Math.round((event.loaded / event.total) * 100);
          options.onProgress(percent);
        }
      };

      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve();
        } else {
          reject(new Error(`Upload failed with status ${xhr.status}: ${xhr.responseText}`));
        }
      };

      xhr.onerror = () => reject(new Error('Network error during upload'));
      xhr.onabort = () => reject(new Error('Upload aborted'));

      xhr.open('PUT', presigned_url, true);
      xhr.setRequestHeader('Content-Type', file.type || 'application/octet-stream');
      xhr.send(file);
    });
  } catch (uploadErr: any) {
    // Best effort, and deliberately swallowed: the upload has already failed,
    // and a failed report must not replace the real reason with its own.
    const reason = String(uploadErr?.message || 'The upload did not complete.').slice(0, 300);
    reportUploadFailure(task_id, reason);
    throw uploadErr;
  } finally {
    releaseUnloadGuard();
  }

  // 3. Finalize
  const finalizeResp = await api.post('/transcribe/file/r2/finalize', {
    task_id,
    object_key,
  });
  
  return { task_id: finalizeResp.data.task_id };
}
