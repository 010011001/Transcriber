import { api } from './api';
import { UPLOAD } from './plans';

export interface R2UploadOptions {
  onProgress?: (percent: number) => void;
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
    // keepalive so it still goes out if the page is on its way down.
    try {
      const reason = String(uploadErr?.message || 'The upload did not complete.').slice(0, 300);
      await api.post('/transcribe/file/r2/fail', { task_id, reason });
    } catch { /* the sweeper is the backstop */ }
    throw uploadErr;
  }

  // 3. Finalize
  const finalizeResp = await api.post('/transcribe/file/r2/finalize', {
    task_id,
    object_key,
  });
  
  return { task_id: finalizeResp.data.task_id };
}
