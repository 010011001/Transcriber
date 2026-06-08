import { useState, useRef, useCallback } from 'react';

export interface UseLocalRecordingReturn {
  isRecording: boolean;
  isSavingLocally: boolean;
  bytesWritten: number;
  storageFull: boolean;
  isSupported: boolean;
  error: string | null;
  requestFileStream: () => Promise<any>;
  startRecording: (stream: MediaStream, fileStream: any) => Promise<void>;
  stopAndFinalize: () => Promise<void>;
  continueWithoutSaving: () => void;
  stopEverything: () => Promise<void>;
  dismissStorageFull: () => void;
}

export function useLocalRecording(): UseLocalRecordingReturn {
  const [isRecording, setIsRecording] = useState(false);
  const [isSavingLocally, setIsSavingLocally] = useState(false);
  const [bytesWritten, setBytesWritten] = useState(0);
  const [storageFull, setStorageFull] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // FSAA is only on desktop Chrome/Edge/Opera
  const isSupported = typeof window !== 'undefined' && 'showSaveFilePicker' in window;

  const recorderRef = useRef<MediaRecorder | null>(null);
  const fileStreamRef = useRef<any>(null); // FileSystemWritableFileStream
  const isRecordingRef = useRef(false);
  const isSavingLocallyRef = useRef(false);
  
  // For fallback (IndexedDB / Memory Array)
  const chunksRef = useRef<Blob[]>([]);

  // Flag to know if we should ignore ondataavailable after continuing without saving
  const ignoreDataRef = useRef(false);

  const cleanup = useCallback(async () => {
    setIsRecording(false);
    setIsSavingLocally(false);
    isRecordingRef.current = false;
    isSavingLocallyRef.current = false;
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      try { recorderRef.current.stop(); } catch {}
    }
    recorderRef.current = null;
    
    if (fileStreamRef.current) {
      try { await fileStreamRef.current.close(); } catch {}
      fileStreamRef.current = null;
    }
    chunksRef.current = [];
  }, []);

  const requestFileStream = useCallback(async () => {
    if (!isSupported) return null;
    try {
      const handle = await (window as any).showSaveFilePicker({
        suggestedName: `SoundInked_Live_${new Date().getTime()}.webm`,
        types: [{
          description: 'WebM Audio',
          accept: { 'audio/webm': ['.webm'] },
        }],
      });
      return await handle.createWritable();
    } catch (err: any) {
      if (err.name === 'AbortError') {
        throw err;
      }
      console.error('[LocalRecording] FSAA error', err);
      return null;
    }
  }, [isSupported]);

  const startRecording = useCallback(async (stream: MediaStream, fileStream: any) => {
    setError(null);
    setStorageFull(false);
    setBytesWritten(0);
    ignoreDataRef.current = false;
    chunksRef.current = [];

    fileStreamRef.current = fileStream;

    try {
      const options = { mimeType: 'audio/webm;codecs=opus' };
      const recorder = new MediaRecorder(stream, options);
      recorderRef.current = recorder;

      recorder.ondataavailable = async (e) => {
        if (ignoreDataRef.current || e.data.size === 0) return;

        if (fileStreamRef.current) {
          try {
            await fileStreamRef.current.write(e.data);
            setBytesWritten(prev => prev + e.data.size);
          } catch (writeErr: any) {
            console.error('[LocalRecording] Write error:', writeErr);
            if (writeErr.name === 'QuotaExceededError' || writeErr.name === 'NotAllowedError') {
              setStorageFull(true);
            }
          }
        } else {
          // Memory fallback
          try {
            chunksRef.current.push(e.data);
            setBytesWritten(prev => prev + e.data.size);
          } catch (memErr) {
            console.error('[LocalRecording] Memory fallback error:', memErr);
            setStorageFull(true);
          }
        }
      };

      recorder.start(1000); // 1-second chunks
      setIsRecording(true);
      setIsSavingLocally(true);
      isRecordingRef.current = true;
      isSavingLocallyRef.current = true;

    } catch (err: any) {
      console.error('[LocalRecording] MediaRecorder start error:', err);
      setError('Failed to start local recorder: ' + err.message);
      await cleanup();
    }
  }, [isSupported, cleanup]);

  const stopAndFinalize = useCallback(async () => {
    if (!isRecordingRef.current) return;
    
    // Stop recorder first to flush final chunk
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      try { recorderRef.current.stop(); } catch {}
    }
    
    // Slight delay to allow final ondataavailable to fire
    await new Promise(resolve => setTimeout(resolve, 200));

    if (fileStreamRef.current) {
      try {
        await fileStreamRef.current.close();
      } catch (err) {
        console.error('[LocalRecording] Error closing file stream', err);
      }
      fileStreamRef.current = null;
    } else if (chunksRef.current.length > 0 && isSavingLocallyRef.current && !ignoreDataRef.current) {
      // Trigger download for memory fallback
      try {
        const blob = new Blob(chunksRef.current, { type: 'audio/webm' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.style.display = 'none';
        a.href = url;
        a.download = `SoundInked_Live_${new Date().getTime()}.webm`;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => {
          document.body.removeChild(a);
          URL.revokeObjectURL(url);
        }, 100);
      } catch (err) {
        console.error('[LocalRecording] Error downloading fallback file', err);
      }
    }

    await cleanup();
  }, [cleanup]);

  const continueWithoutSaving = useCallback(async () => {
    // Keep MediaRecorder running (so it doesn't break the stream reference if it matters),
    // but stop writing data to disk/memory.
    ignoreDataRef.current = true;
    setIsSavingLocally(false);
    isSavingLocallyRef.current = false;
    setStorageFull(false);
    
    if (fileStreamRef.current) {
      try { await fileStreamRef.current.close(); } catch {}
      fileStreamRef.current = null;
    }
  }, []);

  const stopEverything = useCallback(async () => {
    // Stop saving locally
    await stopAndFinalize();
    setStorageFull(false);
  }, [stopAndFinalize]);

  const dismissStorageFull = useCallback(() => {
    setStorageFull(false);
  }, []);

  return {
    isRecording,
    isSavingLocally,
    bytesWritten,
    storageFull,
    isSupported,
    error,
    requestFileStream,
    startRecording,
    stopAndFinalize,
    continueWithoutSaving,
    stopEverything,
    dismissStorageFull
  };
}
