import { useState, useEffect } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import { FileText, ArrowLeft, Loader2, Sparkles, CheckSquare, Wand2, Download, Copy, Code, FileDown, Lock, Zap } from 'lucide-react';
import { api } from '../lib/api';
import SaaSCard from '../components/SaaSCard';
import { useAuth } from '../contexts/AuthContext';

export default function TranscriptView() {
  const { id } = useParams<{ id: string }>();
  const [task, setTask] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  
  const { user } = useAuth();
  const navigate = useNavigate();
  
  // Mobile Tab State
  const [mobileTab, setMobileTab] = useState<'transcript' | 'studio'>('transcript');
  
  // Ollama Synthesis States
  const [processingAction, setProcessingAction] = useState<string | null>(null);
  const [synthesisResult, setSynthesisResult] = useState<{ action: string, text: string, question?: string } | null>(null);
  const [customQuestion, setCustomQuestion] = useState('');

  const getYoutubeVideoId = (url: string) => {
    if (!url) return null;
    try {
      const parsed = new URL(url);
      if (parsed.hostname.includes('youtube.com') || parsed.hostname.includes('youtu.be')) {
        return parsed.searchParams.get('v') || parsed.pathname.slice(1);
      }
    } catch {}
    return null;
  };

  const chunkTranscript = (text: string) => {
    if (!text) return [];
    const blocks = text.split('\n').filter(b => b.trim());
    const chunks: string[] = [];
    
    blocks.forEach(block => {
       const sentences = block.match(/[^.!?]+[.!?]+/g) || [block];
       let currentChunk = '';
       sentences.forEach((sentence, i) => {
          currentChunk += sentence.trim() + ' ';
          if ((i + 1) % 4 === 0 || i === sentences.length - 1) {
             chunks.push(currentChunk.trim());
             currentChunk = '';
          }
       });
    });
    return chunks;
  };

  const videoId = task?.source_name ? getYoutubeVideoId(task.source_name) : null;

  useEffect(() => {
    const fetchTranscript = async () => {
      try {
        const response = await api.get(`/status/${id}`);
        setTask(response.data);
      } catch (err: any) {
        setError(err.response?.data?.detail || 'Failed to load transcript');
      } finally {
        setLoading(false);
      }
    };
    if (id) fetchTranscript();
  }, [id]);

  const handleAction = async (action: string, question?: string) => {
    if (!task?.transcript) return;
    setProcessingAction(action);
    try {
      const payload: any = {
        transcript: task.transcript,
        action: action
      };
      if (question) {
        payload.question = question;
      }

      const res = await api.post('/transcribe/process', payload);
      setSynthesisResult({
        action: action,
        text: res.data.result,
        question: question
      });
      if (action === 'qna') {
        setCustomQuestion('');
      }
    } catch (err: any) {
      alert("Failed to process with Ollama: " + (err.response?.data?.detail || "Unknown error"));
    } finally {
      setProcessingAction(null);
    }
  };

  const getActionTitle = (action: string, question?: string) => {
    switch(action) {
      case 'summarise': return 'Executive Summary';
      case 'clean': return 'Cleaned & Polished Transcript';
      case 'action_items': return 'Extracted Action Items';
      case 'qna': return `Answer to: "${question}"`;
      default: return 'Synthesis Result';
    }
  };

  const copyToClipboard = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      // Optional: Add a temporary toast notification here in future
    } catch (err) {
      console.error('Failed to copy', err);
      alert('Failed to copy to clipboard');
    }
  };

  const downloadFile = (content: string, extension: string, mimeType: string) => {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${task?.source_name || 'transcript'}_ai_result.${extension}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (loading) {
    return (
      <div className="w-full flex-1 flex items-center justify-center">
        <Loader2 className="animate-spin text-primary" size={48} />
      </div>
    );
  }

  if (error || !task) {
    return (
      <div className="w-full max-w-[1200px] mx-auto px-6 py-8">
        <div className="text-error bg-error/10 p-6 rounded-lg border border-error/30 text-center font-semibold">
          {error || 'Transcript not found'}
        </div>
      </div>
    );
  }

  return (
    <div className="w-full max-w-[1400px] mx-auto px-6 py-8 flex flex-col h-[calc(100vh-64px)] overflow-hidden">
      
      {/* Header */}
      <div className="flex items-center justify-between mb-6 shrink-0">
        <div className="flex items-center gap-4">
          <Link to="/transcripts" className="w-10 h-10 rounded-full border border-outline flex items-center justify-center text-on-surface hover:bg-surface-container transition-colors">
            <ArrowLeft size={20} />
          </Link>
          <div>
            <h1 className="text-2xl font-bold font-display text-on-surface">{task.source_name || task.task_id}</h1>
            <div className="text-sm text-on-surface-variant flex items-center gap-2 mt-1">
              <span>{task.duration || '--'}</span>
              <span>•</span>
              <span className={`px-2 py-0.5 rounded-full text-xs font-bold uppercase ${task.status === 'completed' ? 'bg-green/10 text-green' : 'bg-secondary/10 text-secondary'}`}>
                {task.status}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Mobile Tabs */}
      <div className="flex lg:hidden bg-surface-container rounded-lg p-1 shrink-0 mb-4 border border-outline/30">
        <button
          onClick={() => setMobileTab('transcript')}
          className={`flex-1 py-2 text-sm font-bold rounded-md transition-all ${mobileTab === 'transcript' ? 'bg-primary text-on-primary shadow-sm' : 'text-on-surface-variant hover:text-on-surface'}`}
        >
          Raw Transcript
        </button>
        <button
          onClick={() => setMobileTab('studio')}
          className={`flex-1 py-2 text-sm font-bold rounded-md transition-all ${mobileTab === 'studio' ? 'bg-secondary text-on-secondary shadow-sm' : 'text-on-surface-variant hover:text-on-surface'}`}
        >
           <div className="flex items-center justify-center gap-2">
              <Sparkles size={14} /> Studio AI
           </div>
        </button>
      </div>

      <div className="flex flex-col lg:flex-row gap-6 flex-1 min-h-0 relative">
        
        {/* Left Column: Raw Transcript */}
        <div className={`flex-1 flex col flex-col bg-surface rounded-xl border border-outline shadow-sm overflow-hidden min-h-0 relative ${mobileTab !== 'transcript' ? 'hidden lg:flex' : 'flex'}`}>
          
          {videoId && (
             <div className="w-full aspect-video border-b border-outline bg-black shrink-0 relative z-10">
               <iframe 
                 src={`https://www.youtube.com/embed/${videoId}?rel=0`} 
                 className="w-full h-full" 
                 allowFullScreen 
                 allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" 
               />
             </div>
          )}

          <div className="h-14 border-b border-outline px-6 flex items-center justify-between bg-surface-container-lowest shrink-0 relative z-10">
            <div className="flex items-center gap-2 text-on-surface font-semibold">
              <FileText size={18} className="text-primary" />
              Raw Transcript
            </div>
            {task.transcript && (
              <div className="flex items-center gap-4">
                <button 
                  onClick={() => copyToClipboard(task.transcript)}
                  className="flex items-center gap-2 text-sm font-semibold text-on-surface-variant hover:text-primary transition-colors">
                  <Copy size={16} /> <span>Copy</span>
                </button>
                <button 
                  onClick={() => downloadFile(task.transcript, 'txt', 'text/plain')}
                  className="flex items-center gap-2 text-sm font-semibold text-on-surface-variant hover:text-primary transition-colors">
                  <Download size={16} /> <span>TXT</span>
                </button>
              </div>
            )}
          </div>
          <div className="flex-1 overflow-y-auto p-6 bg-background/50 relative z-0 scroll-smooth">
             {task.transcript ? (
               <div className="prose prose-sm dark:prose-invert max-w-none font-sans text-on-surface">
                 {chunkTranscript(task.transcript).map((chunk: string, idx: number) => (
                    <p 
                      key={idx} 
                      className="mb-6 pl-4 border-l-4 border-transparent hover:border-primary/40 hover:bg-surface-container-lowest transition-all duration-300 leading-loose text-[15px] py-1 rounded-r-md"
                    >
                      {chunk}
                    </p>
                 ))}
               </div>
             ) : (
               <div className="h-full flex items-center justify-center text-on-surface-variant italic">
                 Transcript is still generating or empty...
               </div>
             )}
          </div>
        </div>

        {/* Right Column: AI Cards */}
        <div className={`w-full lg:w-[450px] flex col flex-col gap-4 overflow-y-auto shrink-0 pr-1 pb-4 relative ${mobileTab !== 'studio' ? 'hidden lg:flex' : 'flex'}`}>
           
           {/* Ambient AI Background Glow */}
           <div className="absolute inset-0 bg-gradient-to-b from-primary/5 via-secondary/5 to-transparent pointer-events-none rounded-xl blur-3xl z-0" />
           
           <div className="relative z-10 w-full flex flex-col gap-4">
             {user?.subscription_tier === 'free' && (
                 <div className="absolute inset-0 z-50 bg-background/60 backdrop-blur-[2px] rounded-xl flex flex-col items-center justify-center p-6 text-center border px-4 py-8 pointer-events-auto shadow-2xl mt-8">
                    <div className="bg-primary text-on-primary w-12 h-12 rounded-full flex items-center justify-center mb-4 shadow-glow">
                      <Lock size={24} />
                    </div>
                    <h3 className="text-xl font-bold font-display text-on-surface mb-2">Studio AI Locked</h3>
                    <p className="text-sm text-on-surface-variant mb-6 hidden sm:block">
                      Free tier includes daily transcriptions only. Upgrade to any Pack to unlock permanent access to neural summarization, polishing, and Q&A.
                    </p>
                    <button onClick={() => navigate('/pricing')} className="px-6 py-3 bg-primary text-on-primary rounded-xl font-bold hover:brightness-110 transition-all flex items-center gap-2">
                       <Zap size={18} /> View Packs
                    </button>
                 </div>
             )}
             
             <div className={`relative flex flex-col gap-4 transition-all ${user?.subscription_tier === 'free' ? 'opacity-30 pointer-events-none select-none blur-[1px]' : ''}`}>
             {!synthesisResult ? (
               <>
                  <h3 className="text-lg font-bold font-display text-on-surface mb-2">SoundInk Studio AI</h3>
                  
                  <button 
                    onClick={() => handleAction('summarise')}
                    disabled={!!processingAction || !task.transcript}
                    className="group relative overflow-hidden bg-primary/10 border border-primary/20 p-5 rounded-xl hover:bg-primary/20 backdrop-blur-md transition-all text-left disabled:opacity-50 disabled:cursor-not-allowed shadow-[0_4px_24px_-4px_rgba(99,102,241,0.1)]">
                    <div className="flex items-start gap-4">
                      <div className="w-10 h-10 rounded-lg bg-primary text-on-primary flex items-center justify-center shadow-glow shrink-0 transition-transform group-hover:scale-110">
                        {processingAction === 'summarise' ? <Loader2 className="animate-spin" size={20} /> : <Sparkles size={20} />}
                      </div>
                      <div>
                        <h4 className="font-bold text-on-surface text-base group-hover:text-primary transition-colors">Executive Summary</h4>
                        <p className="text-sm text-on-surface-variant mt-1">Generate a high-level concise summary using Ollama.</p>
                      </div>
                    </div>
                  </button>

                  <button 
                    onClick={() => handleAction('action_items')}
                    disabled={!!processingAction || !task.transcript}
                    className="group relative overflow-hidden bg-surface-container border border-outline/50 p-5 rounded-xl hover:bg-surface-container-high hover:border-secondary/30 backdrop-blur-md transition-all text-left disabled:opacity-50 disabled:cursor-not-allowed">
                    <div className="flex items-start gap-4">
                      <div className="w-10 h-10 rounded-lg bg-secondary text-on-secondary flex items-center justify-center shrink-0 transition-transform group-hover:scale-110">
                        {processingAction === 'action_items' ? <Loader2 className="animate-spin" size={20} /> : <CheckSquare size={20} />}
                      </div>
                      <div>
                        <h4 className="font-bold text-on-surface text-base group-hover:text-secondary transition-colors">Action Items</h4>
                        <p className="text-sm text-on-surface-variant mt-1">Extract tasks, deliverables, and follow-ups from the text.</p>
                      </div>
                    </div>
                  </button>

                  <button 
                    onClick={() => handleAction('clean')}
                    disabled={!!processingAction || !task.transcript}
                    className="group relative overflow-hidden bg-surface-container border border-outline/50 p-5 rounded-xl hover:bg-surface-container-high hover:border-on-surface-variant/30 backdrop-blur-md transition-all text-left disabled:opacity-50 disabled:cursor-not-allowed">
                    <div className="flex items-start gap-4">
                      <div className="w-10 h-10 rounded-lg bg-on-surface-variant text-surface flex items-center justify-center shrink-0 transition-transform group-hover:scale-110">
                        {processingAction === 'clean' ? <Loader2 className="animate-spin" size={20} /> : <Wand2 size={20} />}
                      </div>
                      <div>
                        <h4 className="font-bold text-on-surface text-base">Clean & Polish</h4>
                        <p className="text-sm text-on-surface-variant mt-1">Remove filler words, fix grammar, and improve readability.</p>
                      </div>
                    </div>
                  </button>

                  <div className="mt-4 p-5 bg-surface/60 backdrop-blur-xl border border-primary/20 rounded-xl relative overflow-hidden">
                    <div className="absolute inset-0 bg-primary/5 pointer-events-none" />
                    
                    <h4 className="relative font-bold text-on-surface text-sm mb-3 text-primary flex items-center gap-2">
                      <Sparkles size={16}/> Ask Anything
                    </h4>
                    <p className="relative text-xs text-on-surface-variant mb-4">Chat with the transcript directly to pull out extremely specific insights.</p>
                    <div className="relative flex flex-col gap-3">
                      <input 
                        type="text" 
                        value={customQuestion} 
                        onChange={(e) => setCustomQuestion(e.target.value)} 
                        onKeyDown={(e) => { if (e.key === 'Enter') handleAction('qna', customQuestion); }}
                        placeholder="E.g. What is the main deadline discussed?" 
                        className="w-full px-4 py-3 bg-surface border border-outline/50 shadow-inner rounded-lg text-sm text-on-surface focus:border-primary focus:outline-none transition-colors" 
                      />
                      <button 
                        onClick={() => handleAction('qna', customQuestion)} 
                        disabled={!!processingAction || !customQuestion.trim()} 
                        className="w-full bg-gradient-to-r from-primary to-primary/80 hover:from-primary/90 hover:to-primary text-on-primary px-4 py-3 rounded-lg font-bold text-sm disabled:opacity-50 disabled:grayscale flex justify-center items-center gap-2 transition-all shadow-glow">
                        {processingAction === 'qna' ? <Loader2 className="animate-spin" size={16} /> : <Sparkles size={16} />}
                        Generate Answer
                      </button>
                    </div>
                  </div>
               </>
           ) : (
             <div className="flex flex-col bg-surface/80 backdrop-blur-xl border border-primary/30 rounded-xl shadow-ambient h-full">
               <div className="p-4 border-b border-primary/20 bg-surface flex flex-col gap-4 shrink-0 rounded-t-xl">
                 
                 <div className="flex items-start justify-between gap-4">
                   <div className="font-bold text-on-surface flex items-start gap-2">
                     <Sparkles size={18} className="text-primary mt-0.5 shrink-0" />
                     <span className="leading-tight">{getActionTitle(synthesisResult.action, synthesisResult.question)}</span>
                   </div>
                   <button 
                     onClick={() => setSynthesisResult(null)}
                     className="text-xs font-bold text-on-surface-variant hover:text-on-surface bg-surface-container hover:bg-surface-container-high px-4 py-1.5 rounded-full transition-colors shrink-0">
                     Close
                   </button>
                 </div>

                 <div className="flex flex-wrap gap-2">
                   <button onClick={() => copyToClipboard(synthesisResult.text)} className="flex items-center gap-1.5 px-3 py-1.5 bg-surface-container border border-outline rounded text-xs font-semibold hover:border-primary/50 text-on-surface-variant hover:text-primary transition-all">
                      <Copy size={14} /> Copy
                   </button>
                   <button onClick={() => downloadFile(synthesisResult.text, 'md', 'text/markdown')} className="flex items-center gap-1.5 px-3 py-1.5 bg-surface-container border border-outline rounded text-xs font-semibold hover:border-primary/50 text-on-surface-variant hover:text-primary transition-all">
                      <FileDown size={14} /> .MD
                   </button>
                   <button onClick={() => downloadFile(JSON.stringify({result:synthesisResult.text, action:synthesisResult.action}, null, 2), 'json', 'application/json')} className="flex items-center gap-1.5 px-3 py-1.5 bg-surface-container border border-outline rounded text-xs font-semibold hover:border-primary/50 text-on-surface-variant hover:text-primary transition-all">
                      <Code size={14} /> .JSON
                   </button>
                 </div>
               </div>
               
               <div className="flex-1 overflow-y-auto p-6 bg-background/20 relative z-10 scroll-smooth">
                 <div className="prose prose-sm dark:prose-invert text-on-surface font-sans leading-relaxed whitespace-pre-wrap">
                   {synthesisResult.text}
                 </div>
               </div>
             </div>
            )}
            </div>
           </div>

        </div>
      </div>
    </div>
  );
}
