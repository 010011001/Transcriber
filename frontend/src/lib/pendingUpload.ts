// Simple module-level store to pass a File object between pages without serialization.
// The file is consumed (cleared) on first read to prevent stale uploads.

let pendingFile: File | null = null;

export function setPendingUpload(file: File) {
  pendingFile = file;
}

export function peekPendingUpload(): File | null {
  return pendingFile;
}

export function clearPendingUpload() {
  pendingFile = null;
}
