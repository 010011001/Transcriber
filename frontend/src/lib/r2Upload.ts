import { api } from './api';

export interface R2UploadOptions {
  onProgress?: (percent: number) => void;
}

export async function r2Upload(file: File, options?: R2UploadOptions): Promise<{ task_id: string }> {
  // 0. Client-side file size check
  const MAX_FILE_BYTES = 1500 * 1024 * 1024;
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
  
  // 3. Finalize
  const finalizeResp = await api.post('/transcribe/file/r2/finalize', {
    task_id,
    object_key,
  });
  
  return { task_id: finalizeResp.data.task_id };
}
