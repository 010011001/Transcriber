import { useState, useEffect, useRef } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { parseApiError, sanitizeErrorMessage } from '../utils/errorMessages';
import { AudioLines, Upload, RefreshCw, FileText, Save, CheckCircle, ShieldCheck, Cpu, XCircle } from 'lucide-react';
import { SaaSCard } from '../components';
import { useTaskPolling } from '../hooks';
import { peekPendingUpload, clearPendingUpload } from '../lib/pendingUpload';
import { api } from '../lib/api';
import { chunkedUpload, LARGE_FILE_THRESHOLD_BYTES } from '../lib/chunkedUpload';
import { useNotificationContext } from '../contexts/NotificationContext';

export default function Processing() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { updateCredits, refreshUser } = useAuth();
  const { showToast } = useToast();
  const { pushLocalNotification, fetchNotifications } = useNotificationContext();
  const [cancelling, setCancelling] = useState(false);

  // Upload state (only used when id === 'uploading')
  const [uploadPhase, setUploadPhase] = useState<'uploading' | 'processing' | null>(
    id === 'uploading' ? 'uploading' : null
  );
  const [uploadProgress, setUploadProgress] = useState(0);
  // Chunk-level progress tracking (only populated during chunked uploads)
  const [chunkProgress, setChunkProgress] = useState<{ done: number; total: number } | null>(null);
  const [realTaskId, setRealTaskId] = useState<string | null>(id === 'uploading' ? null : id || null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  // Only poll when we have a real task ID
  const { task, error } = useTaskPolling(realTaskId || undefined);

  const hasStartedRef = useRef(false);

  // Handle the file upload flow
  useEffect(() => {
    if (id !== 'uploading') return;
    if (hasStartedRef.current) return;
    
    const file = peekPendingUpload();
    if (!file) {
      navigate('/transcripts');
      return;
    }
    
    hasStartedRef.current = true;
    clearPendingUpload();

    const doUpload = async () => {
      // Server has FFmpeg installed — it handles video-to-audio extraction
      // automatically, so we just upload the original file directly.
      // For files over LARGE_FILE_THRESHOLD_BYTES we use the chunked path to
      // bypass Cloudflare's 100 MB single-request limit.  Files under the
      // threshold continue to use the existing single-request /file endpoint.

      setUploadPhase('uploading');
      setUploadProgress(0);
      setChunkProgress(null);

      try {
        let taskId: string;

        if (file.size >= LARGE_FILE_THRESHOLD_BYTES) {
          // ── Chunked path (large files) ────────────────────────────────────
          const totalChunks = Math.ceil(file.size / (75 * 1024 * 1024));
          setChunkProgress({ done: 0, total: totalChunks });

          const result = await chunkedUpload(file, {
            onProgress: (chunkPercent) => {
              // chunkPercent is 0–100 over all chunks
              setUploadProgress(chunkPercent);
              // Compute how many chunks are done from the percentage
              const done = Math.round((chunkPercent / 100) * totalChunks);
              setChunkProgress({ done, total: totalChunks });
              if (chunkPercent >= 100) {
                setUploadPhase('processing');
                setChunkProgress(null);
              }
            },
          });
          taskId = result.task_id;
        } else {
          // ── Single-request path (existing, unchanged) ─────────────────────
          const formData = new FormData();
          formData.append('file', file);

          const response = await api.post('/transcribe/file', formData, {
            headers: { 'Content-Type': 'multipart/form-data' },
            timeout: 300000,
            onUploadProgress: (progressEvent) => {
              if (progressEvent.total) {
                const pct = Math.round((progressEvent.loaded * 100) / progressEvent.total);
                setUploadProgress(pct);
                if (pct >= 100) {
                  setUploadPhase('processing');
                }
              }
            }
          });
          taskId = response.data.task_id;
        }

        if (taskId) {
          setRealTaskId(taskId);
          setUploadPhase(null);
          // Update URL without reload so polling picks up the real task
          window.history.replaceState(null, '', `/processing/${taskId}`);
        }
      } catch (err: any) {
        console.error("Upload error", err);
        if (err.response?.status === 401 || err.name === 'AbortError') {
          navigate('/login');
        } else if (err.response?.status === 402) {
          const toastData = parseApiError(err);
          showToast(toastData);
          // Backend already created a notification for 402
          fetchNotifications();
          navigate('/pricing');
        } else {
          const toastData = parseApiError(err);
          showToast(toastData);
          pushLocalNotification({
            type: 'transcription',
            title: 'Transcription failed',
            message: toastData.message,
            link: '/transcripts',
          });
          setTimeout(() => navigate('/transcripts'), 2000);
        }
      }
    };

    doUpload();
  }, []);

  // Cancel handler
  const handleCancel = async () => {
    if (!realTaskId || cancelling) return;
    setCancelling(true);
    try {
      await api.post(`/api/transcripts/${realTaskId}/cancel`);
      showToast({ type: 'success', message: 'Transcription cancelled.' });
      navigate('/transcripts');
    } catch (err: any) {
      const msg = err.response?.data?.detail || 'Failed to cancel.';
      showToast({ type: 'error', message: msg });
      setCancelling(false);
    }
  };

  // Navigate to transcript on completion
  useEffect(() => {
    if (task?.status === 'completed' && realTaskId) {
      if (task.updated_balance) {
        updateCredits(task.updated_balance);
      }
      // Refresh user profile to get latest tier and credits from backend
      refreshUser();
      setTimeout(() => navigate(`/transcript/${realTaskId}`), 1000);
      
      // Backend already creates a notification upon success, so we just fetch it
      fetchNotifications();
    }
  }, [task?.status]);

  // Derive progress & step display
  let progress = 5;
  let activeStep = 0;
  let stepLabel = '';

  if (uploadPhase) {
    // We're still in the upload flow
    if (uploadPhase === 'uploading') {
      progress = Math.round(uploadProgress * 0.4); // 0-40%
      activeStep = 0;
      // Show chunk-level label when in chunked mode
      if (chunkProgress) {
        stepLabel = `UPLOADING PART ${chunkProgress.done + 1} OF ${chunkProgress.total}`;
      } else {
        stepLabel = 'UPLOADING';
      }
    } else if (uploadPhase === 'processing') {
      progress = 40;
      activeStep = 1;
      stepLabel = 'PROCESSING ON SERVER';
    }
  } else {
    // Normal polling flow
    const step = task?.step || '';
    if (step === 'queued' || step === 'uploading' || step === 'downloading') {
      progress = 50;
      activeStep = 1;
      stepLabel = step.toUpperCase();
    } else if (step === 'extracting' || step === 'chunking') {
      progress = 60;
      activeStep = 1;
      stepLabel = step.toUpperCase();
    } else if (step.startsWith('chunk') || step === 'transcribing') {
      // Backend step is often "chunk 1 of 5"
      progress = 80;
      activeStep = 2;
      stepLabel = 'TRANSCRIBING';
    } else if (step === 'stitching' || step === 'saving') {
      progress = 95;
      activeStep = 3;
      stepLabel = 'FINALIZING';
    }

    if (task?.status === 'completed') {
      progress = 100;
      activeStep = 4;
      stepLabel = 'DONE';
    }
  }

  const steps = [
    { label: 'UPLOAD', icon: Upload },
    { label: 'ANALYZING', icon: RefreshCw },
    { label: 'TRANSCRIBING', icon: AudioLines },
    { label: 'FINALIZING', icon: FileText },
    { label: 'DONE', icon: CheckCircle },
  ];

  const displayError = uploadError || error;

  if (displayError) {
    // Sanitize raw backend errors (yt-dlp, ffmpeg, etc.) into user-friendly messages
    const cleanError = sanitizeErrorMessage(displayError);

    return (
       <div className="w-full flex-1 flex items-center justify-center p-6">
         <SaaSCard className="max-w-md w-full text-center p-8 bg-error/5 border-error/20">
           <div className="w-16 h-16 bg-error/10 text-error rounded-full flex items-center justify-center mx-auto mb-4">
             <span className="font-bold text-2xl">!</span>
           </div>
           <h2 className="text-xl font-bold text-on-surface mb-2">Processing Failed</h2>
           <p className="text-sm text-on-surface-variant mb-6">{cleanError}</p>
           <button onClick={() => navigate('/')} className="px-6 py-2 bg-primary text-on-primary rounded-lg font-bold">Go Back Home</button>
         </SaaSCard>
       </div>
    );
  }

  return (
    <div className="w-full flex-1 flex flex-col items-center justify-center p-6 bg-background">
       <SaaSCard className="w-full max-w-2xl bg-surface p-10 flex flex-col items-center shadow-ambient relative overflow-hidden">
         
         {/* Subtle background glow */}
         <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[80%] h-[80%] bg-primary/5 rounded-full blur-[100px] pointer-events-none" />

         <div className="relative z-10 w-full flex flex-col items-center">
            {/* Top Avatar */}
            <div className="w-16 h-16 rounded-full bg-primary/10 flex items-center justify-center text-primary mb-6 shadow-glow transition-transform hover:scale-105">
              <AudioLines size={28} className={task?.status !== 'completed' ? "animate-pulse" : ""} />
            </div>

            {/* Title & Source */}
            <div className="text-center mb-8 w-full">
              <div className="text-xs font-semibold text-on-surface-variant truncate max-w-sm mx-auto mb-2 opacity-80">
                {task?.source_name || (realTaskId ? `task_${realTaskId?.substring(0,8)}...` : 'Preparing upload...')}
              </div>
              <h2 className="text-2xl lg:text-3xl font-display font-bold text-on-surface mb-3">
                 {task?.status === 'completed' ? 'Transcription Complete!' : uploadPhase ? 'Preparing your file...' : 'Transcribing your file...'}
              </h2>
              <p className="text-sm text-on-surface-variant max-w-sm mx-auto leading-relaxed">
                 {uploadPhase 
                   ? 'We are preparing your audio for transcription. This may take a moment for large files.'
                   : 'This may take a few moments. We are processing your audio through our high-fidelity architectural engine.'}
              </p>
            </div>

            {/* Progress Bar Container */}
            <div className="w-full max-w-md mx-auto mb-10">
               <div className="flex justify-between items-end mb-2">
                 <span className="text-[10px] font-bold tracking-widest uppercase text-on-surface-variant opacity-70">
                   {stepLabel || 'DOWNLOADING & TRANSCRIBING...'}
                 </span>
                 <span className="text-xs font-bold text-primary">{progress}%</span>
               </div>
               <div className="h-1.5 w-full bg-surface-container rounded-full overflow-hidden">
                 <div 
                   className="h-full bg-primary rounded-full transition-all duration-500 ease-out relative"
                   style={{ width: `${progress}%` }}
                 >
                    {progress > 5 && progress < 100 && (
                      <div className="absolute inset-0 bg-white/20 animate-pulse relative" />
                    )}
                 </div>
               </div>
            </div>

            {/* Row of Stages */}
            <div className="flex items-center justify-center gap-2 lg:gap-4 w-full max-w-lg mx-auto mb-12">
               {steps.map((s, idx) => {
                  const Icon = s.icon;
                  const isActive = idx === activeStep;
                  const isDone = idx < activeStep;
                  
                  return (
                    <div key={s.label} className={`flex flex-col items-center flex-1 py-3 px-1 rounded-xl transition-all duration-300 ${isActive ? 'bg-primary/5 border border-primary/20 shadow-glow' : 'bg-surface-container border border-transparent'}`}>
                       <Icon size={18} className={`mb-2 ${isActive ? 'text-primary animate-pulse' : isDone ? 'text-green' : 'text-on-surface-variant opacity-40'}`} />
                       <span className={`text-[9px] font-bold tracking-wider ${isActive ? 'text-primary' : isDone ? 'text-green' : 'text-on-surface-variant opacity-50'}`}>
                         {s.label}
                       </span>
                    </div>
                  );
               })}
            </div>
            
            {/* Legend / Workflow Tags */}
            <div className="flex items-center justify-center gap-3 text-xs font-semibold text-on-surface-variant mb-12">
               <span className="flex items-center gap-1"><Upload size={14}/> Upload</span>
               <span className="opacity-40">•</span>
               <span className="flex items-center gap-1"><AudioLines size={14}/> Whisper</span>
               <span className="opacity-40">•</span>
               <span className="flex items-center gap-1"><Cpu size={14}/> Ollama</span>
               <span className="opacity-40">•</span>
               <span className="flex items-center gap-1"><Save size={14}/> Save</span>
            </div>

            {/* Cancel Button — only show when actively processing, not during upload or after completion */}
            {!uploadPhase && task?.status !== 'completed' && realTaskId && (
              <div className="flex justify-center mb-8">
                {(() => {
                  const pastPointOfNoReturn = stepLabel === 'TRANSCRIBING' || stepLabel === 'FINALIZING';
                  
                  return (
                    <button
                      onClick={!pastPointOfNoReturn ? handleCancel : undefined}
                      disabled={pastPointOfNoReturn || cancelling}
                      className={`flex items-center gap-2 px-5 py-2 text-[13px] font-semibold border rounded-xl transition-all duration-200 ${
                        pastPointOfNoReturn
                          ? 'text-on-surface-variant/40 border-outline/20 bg-surface-variant/10 cursor-not-allowed'
                          : 'text-on-surface-variant hover:text-error border-outline/40 hover:border-error/40 hover:bg-error/5 cursor-pointer disabled:opacity-50'
                      }`}
                    >
                      <XCircle size={15} />
                      {pastPointOfNoReturn 
                        ? 'Transcription in progress — cannot cancel'
                        : cancelling ? 'Cancelling...' : 'Cancel transcription'
                      }
                    </button>
                  );
                })()}
              </div>
            )}

            {/* Divider */}
            <div className="w-full h-px bg-gradient-to-r from-transparent via-outline to-transparent mb-8" />

            {/* Two Lower Cards */}
            <div className="w-full flex flex-col sm:flex-row gap-6 text-left">
               <div className="flex-1 flex items-start gap-4 p-4 rounded-xl bg-surface-container-lowest border border-outline/50 hover:border-primary/20 transition-colors">
                  <div className="w-8 h-8 rounded-full bg-secondary/10 text-secondary flex items-center justify-center shrink-0">
                    <ShieldCheck size={16} />
                  </div>
                  <div>
                    <h5 className="text-sm font-bold text-on-surface mb-1">Secure Isolation</h5>
                    <p className="text-xs text-on-surface-variant leading-relaxed opacity-80">Your data is processed in a temporary encrypted environment and purged after export.</p>
                  </div>
               </div>
               <div className="flex-1 flex items-start gap-4 p-4 rounded-xl bg-surface-container-lowest border border-outline/50 hover:primary/20 transition-colors">
                  <div className="w-8 h-8 rounded-full bg-primary/10 text-primary flex items-center justify-center shrink-0">
                    <Cpu size={16} />
                  </div>
                  <div>
                    <h5 className="text-sm font-bold text-on-surface mb-1">Neural Engine</h5>
                    <p className="text-xs text-on-surface-variant leading-relaxed opacity-80">Using proprietary models trained for acoustic clarity and architectural terminology.</p>
                  </div>
               </div>
            </div>

         </div>
       </SaaSCard>
    </div>
  );
}
