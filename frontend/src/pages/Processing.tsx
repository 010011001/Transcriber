import { useState, useEffect } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { api } from '../lib/api';
import { Loader2, AudioLines, Upload, RefreshCw, FileText, Save, CheckCircle, ShieldCheck, Cpu } from 'lucide-react';
import SaaSCard from '../components/SaaSCard';

export default function Processing() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [task, setTask] = useState<any>(null);
  const [error, setError] = useState('');
  
  useEffect(() => {
    let isMounted = true;
    
    const pollStatus = async () => {
      try {
        const response = await api.get(`/status/${id}`);
        if (!isMounted) return;
        
        setTask(response.data);
        
        if (response.data.status === 'completed') {
          // Add a tiny delay to show the 100% Complete state before redirect
          setTimeout(() => navigate(`/transcript/${id}`), 1000);
        } else if (response.data.status === 'failed') {
          setError(response.data.error || 'Transcription failed.');
        }
      } catch (err: any) {
        if (isMounted) {
            // Ignore 404s on first poll, sometimes redis is a bit slow
            if (err.response?.status !== 404) {
               setError(err.response?.data?.detail || 'Failed to fetch status.');
            }
        }
      }
    };

    if (id) {
       pollStatus();
       const interval = setInterval(() => {
         if (task?.status !== 'completed' && task?.status !== 'failed' && !error) {
           pollStatus();
         }
       }, 2000); 
       return () => {
           isMounted = false;
           clearInterval(interval);
       };
    }
  }, [id, task?.status, error, navigate]);

  // Derive Progress Mapping
  let progress = 5;
  let activeStep = 0; // 0=Upload, 1=Analyze, 2=Finalize, 3=Save, 4=Done
  
  const step = task?.step || '';
  if (step === 'queued' || step === 'uploading' || step === 'downloading') {
    progress = 25;
    activeStep = 0;
  } else if (step === 'extracting') {
    progress = 40;
    activeStep = 1;
  } else if (step === 'transcribing') {
    progress = 65;
    activeStep = 1;
  } else if (step === 'saving') {
    progress = 90;
    activeStep = 3;
  }
  
  if (task?.status === 'completed') {
    progress = 100;
    activeStep = 4;
  }

  const steps = [
    { label: 'UPLOADED', icon: Upload },
    { label: 'ANALYZING', icon: RefreshCw },
    { label: 'FINALIZING', icon: FileText },
    { label: 'SAVING', icon: Save },
    { label: 'DONE', icon: CheckCircle },
  ];

  if (error) {
    return (
       <div className="w-full flex-1 flex items-center justify-center p-6">
         <SaaSCard className="max-w-md w-full text-center p-8 bg-error/5 border-error/20">
           <div className="w-16 h-16 bg-error/10 text-error rounded-full flex items-center justify-center mx-auto mb-4">
             <span className="font-bold text-2xl">!</span>
           </div>
           <h2 className="text-xl font-bold text-on-surface mb-2">Processing Failed</h2>
           <p className="text-sm text-on-surface-variant mb-6">{error}</p>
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
                {task?.source_name || `task_${id?.substring(0,8)}...`}
              </div>
              <h2 className="text-2xl lg:text-3xl font-display font-bold text-on-surface mb-3">
                 {task?.status === 'completed' ? 'Transcription Complete!' : 'Transcribing your file...'}
              </h2>
              <p className="text-sm text-on-surface-variant max-w-sm mx-auto leading-relaxed">
                 This may take a few moments. We are processing your audio through our high-fidelity architectural engine.
              </p>
            </div>

            {/* Progress Bar Container */}
            <div className="w-full max-w-md mx-auto mb-10">
               <div className="flex justify-between items-end mb-2">
                 <span className="text-[10px] font-bold tracking-widest uppercase text-on-surface-variant opacity-70">
                   {step ? `STEP: ${step}` : 'DOWNLOADING & TRANSCRIBING...'}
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
