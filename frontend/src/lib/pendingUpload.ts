// Simple module-level store to pass a File object between pages without serialization.
// The file is consumed (cleared) on first read to prevent stale uploads.

let pendingFile: File | null = null;

export function setPendingUpload(file: File) {
  pendingFile = file;
}

export function consumePendingUpload(): File | null {
  const f = pendingFile;
  pendingFile = null;
  return f;
}
