import { useState, useEffect } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import { ArrowLeft, Loader2, Sparkles, CheckSquare, FileDown, Lock, Clock, ChevronDown, ChevronUp, Plus, Star, Copy } from 'lucide-react';
import { api } from '../lib/api';
import { useAuth } from '../contexts/AuthContext';
import { useTaskPolling } from '../hooks';

export default function TranscriptView() {
  const { id } = useParams<{ id: string }>();
  const { task, loading, error } = useTaskPolling(id, { pollInterval: 0 });
  
  const { user } = useAuth();
  const navigate = useNavigate();
  
  // Mobile Tab State
  const [mobileTab, setMobileTab] = useState<'transcript' | 'studio'>('transcript');
  
  // Ollama Synthesis States
  const [processingAction, setProcessingAction] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, string>>({});
  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({
    'summarise': true,
    'action_items': true
  });
  
  const toggleCard = (card: string) => {
    setExpandedCards(prev => ({ ...prev, [card]: !prev[card] }));
  };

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

  type Segment = { start: number; end: number; text: string };

  /**
   * Parse the transcript field.
   * New format: JSON array of {start, end, text} segments.
   * Legacy format: plain text — split into pseudo-segments.
   */
  const parseTranscript = (raw: string): Segment[] => {
    if (!raw) return [];
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed) && parsed.length > 0 && 'text' in parsed[0]) {
        return parsed as Segment[];
      }
    } catch {}
    // Legacy plain-text fallback: split into ~4-sentence pseudo-segments
    const sentences = raw.match(/[^.!?]+[.!?]+/g) || [raw];
    const segments: Segment[] = [];
    let chunk = '';
    sentences.forEach((s, i) => {
      chunk += s.trim() + ' ';
      if ((i + 1) % 4 === 0 || i === sentences.length - 1) {
        segments.push({ start: 0, end: 0, text: chunk.trim() });
        chunk = '';
      }
    });
    return segments;
  };

  /**
   * Group segments into paragraphs using gap-based clustering.
   * - Calculate all gaps between consecutive segments
   * - Find the median gap
   * - threshold = clamp(median * 2.5, min=2, max=largestGap * 0.6)
   * - Group consecutive segments where gap < threshold
   */
  const groupIntoParagraphs = (segments: Segment[]): string[] => {
    if (segments.length === 0) return [];
    if (segments.length === 1) return [segments[0].text];

    // Calculate gaps between consecutive segments
    const gaps: number[] = [];
    for (let i = 1; i < segments.length; i++) {
      gaps.push(Math.max(0, segments[i].start - segments[i - 1].end));
    }

    // If no meaningful timestamps (all zeros), just group every ~5 segments
    const hasTimestamps = segments.some(s => s.start > 0 || s.end > 0);
    if (!hasTimestamps) {
      const paragraphs: string[] = [];
      let group: string[] = [];
      segments.forEach((seg, i) => {
        group.push(seg.text);
        if ((i + 1) % 5 === 0 || i === segments.length - 1) {
          paragraphs.push(group.join(' '));
          group = [];
        }
      });
      return paragraphs;
    }

    // Find median gap
    const sorted = [...gaps].sort((a, b) => a - b);
    const mid = Math.floor(sorted.length / 2);
    const median = sorted.length % 2 === 0
      ? (sorted[mid - 1] + sorted[mid]) / 2
      : sorted[mid];

    // Largest gap
    const largestGap = sorted[sorted.length - 1] || 1;

    // Threshold = clamp(median * 2.5, 2, largestGap * 0.6)
    const threshold = Math.max(2, Math.min(median * 2.5, largestGap * 0.6));

    // Group segments
    const paragraphs: string[] = [];
    let currentGroup: string[] = [segments[0].text];

    for (let i = 1; i < segments.length; i++) {
      const gap = gaps[i - 1];
      if (gap < threshold) {
        currentGroup.push(segments[i].text);
      } else {
        paragraphs.push(currentGroup.join(' '));
        currentGroup = [segments[i].text];
      }
    }
    if (currentGroup.length > 0) {
      paragraphs.push(currentGroup.join(' '));
    }

    return paragraphs;
  };

  const videoId = task?.source_name ? getYoutubeVideoId(task.source_name) : null;

  const handleAction = async (action: string, question?: string) => {
    if (!task?.transcript) return;
    setProcessingAction(action);
    setExpandedCards(prev => ({ ...prev, [action]: true }));
    try {
      const payload: { transcript: string; action: string; question?: string } = {
        transcript: task.transcript,
        action: action
      };
      if (question) {
        payload.question = question;
      }

      const res = await api.post('/transcribe/process', payload);
      setResults(prev => ({ ...prev, [action]: res.data.result }));
    } catch (err: unknown) {
      const axiosErr = err as { response?: { data?: { detail?: string } } };
      alert("Failed to process with Ollama: " + (axiosErr.response?.data?.detail || "Unknown error"));
    } finally {
      setProcessingAction(null);
    }
  };

  const copyToClipboard = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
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
    <div className="w-full h-full flex flex-col lg:flex-row bg-background">
      
      {/* Mobile Tabs */}
      <div className="flex lg:hidden bg-surface-container p-1 shrink-0 border-b border-outline/30">
        <button
          onClick={() => setMobileTab('transcript')}
          className={`flex-1 py-3 text-sm font-bold transition-all ${mobileTab === 'transcript' ? 'bg-primary/10 text-primary border-b-2 border-primary' : 'text-on-surface-variant'}`}
        >
          Transcript
        </button>
        <button
          onClick={() => setMobileTab('studio')}
          className={`flex-1 py-3 text-sm font-bold transition-all ${mobileTab === 'studio' ? 'bg-secondary/10 text-secondary border-b-2 border-secondary' : 'text-on-surface-variant'}`}
        >
           Studio AI
        </button>
      </div>

      {/* Left Column: Transcript View */}
      <div className={`flex-1 flex flex-col border-r border-outline/30 relative min-w-0 ${mobileTab !== 'transcript' ? 'hidden lg:flex' : 'flex'}`}>
        
        {/* Header inside Transcript Column */}
        <div className="px-6 lg:px-10 pt-8 pb-6 border-b border-outline/30 shrink-0 bg-surface">
           <Link 
             to="/transcripts" 
             className="text-xs font-semibold text-on-surface-variant hover:text-primary flex items-center gap-1.5 mb-4 w-fit transition-colors"
           >
             <ArrowLeft size={14} /> Transcripts
           </Link>
           
           <h1 className="text-2xl font-bold font-display text-on-surface mb-4 truncate">
             {task.source_name || 'Untitled Transcript'}
           </h1>
           
           <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
             {/* Badges */}
             <div className="flex flex-wrap items-center gap-2 lg:gap-3">
               <span className="flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold bg-green/10 text-green border border-green/20">
                 <CheckSquare size={12} /> Done
               </span>
               <span className="flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold text-on-surface-variant border border-outline/30">
                 <Clock size={12} /> {task.duration || '—'}
               </span>
             </div>
             
             {/* Actions */}
             <div className="flex flex-wrap items-center gap-2">
                <button 
                  onClick={() => task.transcript && copyToClipboard(task.transcript)}
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-semibold text-on-surface-variant hover:bg-surface-container hover:text-on-surface border border-outline/30 transition-colors"
                >
                  <Copy size={14} /> Copy
                </button>
                <button 
                  onClick={() => task.transcript && downloadFile(task.transcript, 'txt', 'text/plain')}
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-semibold text-on-surface-variant hover:bg-surface-container hover:text-on-surface border border-outline/30 transition-colors"
                >
                  <FileDown size={14} /> Export
                </button>
             </div>
           </div>
        </div>

        {videoId && (
           <div className="w-full aspect-video bg-black shrink-0 border-b border-outline/30 relative z-10">
             <iframe 
               src={`https://www.youtube.com/embed/${videoId}?rel=0`} 
               className="w-full h-full" 
               allowFullScreen 
               allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" 
             />
           </div>
        )}

        {/* Transcript Text */}
        <div className="flex-1 overflow-y-auto px-6 lg:px-10 py-8 bg-surface relative scroll-smooth">
           {task.transcript ? (
             <div className="max-w-4xl flex flex-col gap-6">
               {(() => {
                  const segments = parseTranscript(task.transcript);
                  const paragraphs = groupIntoParagraphs(segments);
                  return paragraphs.map((para: string, idx: number) => (
                    <p key={idx} className="text-[15px] text-on-surface leading-[1.8]">
                      {para}
                    </p>
                  ));
               })()}
             </div>
           ) : (
             <div className="h-full flex flex-col items-center justify-center text-on-surface-variant gap-4">
               <Loader2 className="animate-spin" size={32} />
               <p className="text-sm font-medium">Generating transcript...</p>
             </div>
           )}
        </div>
      </div>

      {/* Right Column: Studio AI */}
      <div className={`w-full lg:w-[400px] shrink-0 bg-surface-container-low flex flex-col border-l border-outline/30 ${mobileTab !== 'studio' ? 'hidden lg:flex' : 'flex'}`}>
         
         <div className="px-6 py-5 border-b border-outline/30 bg-surface-container-low shrink-0">
            <div className="flex items-center gap-2 text-primary mb-1">
               <Star size={18} className="fill-primary" />
               <h2 className="text-lg font-bold font-display text-on-surface">Studio AI</h2>
            </div>
            <p className="text-sm text-on-surface-variant">Run AI cards on this transcript</p>
         </div>

         {user?.subscription_tier === 'free' && (
             <div className="m-6 p-5 bg-background border border-primary/20 rounded-xl text-center shadow-sm">
                <div className="bg-primary/10 text-primary w-10 h-10 rounded-full flex items-center justify-center mx-auto mb-3">
                  <Lock size={18} />
                </div>
                <h3 className="text-sm font-bold text-on-surface mb-2">Studio AI Locked</h3>
                <p className="text-xs text-on-surface-variant mb-4">
                  Upgrade to any Pack to unlock summarization, action items, and Q&A.
                </p>
                <button onClick={() => navigate('/pricing')} className="w-full py-2 bg-primary text-white rounded-lg text-sm font-bold hover:brightness-110 transition-all">
                   View Packs
                </button>
             </div>
         )}

         <div className={`flex-1 overflow-y-auto p-6 flex flex-col gap-4 ${user?.subscription_tier === 'free' ? 'opacity-40 pointer-events-none select-none blur-[1px]' : ''}`}>
            
            {/* Executive Summary Card */}
            <div className="bg-surface border border-outline/40 rounded-xl overflow-hidden shadow-sm">
               <button 
                 onClick={() => toggleCard('summarise')}
                 className="w-full flex items-center justify-between p-4 hover:bg-surface-container-low transition-colors"
               >
                  <div className="flex items-center gap-3">
                     <div className="w-8 h-8 rounded-lg bg-surface-container flex items-center justify-center text-primary">
                        <Sparkles size={16} />
                     </div>
                     <span className="font-bold text-[15px] text-on-surface">Executive Summary</span>
                  </div>
                  {expandedCards['summarise'] ? <ChevronUp size={16} className="text-on-surface-variant" /> : <ChevronDown size={16} className="text-on-surface-variant" />}
               </button>
               {expandedCards['summarise'] && (
                 <div className="p-4 pt-0 border-t border-outline/10 text-[14px] text-on-surface-variant leading-relaxed">
                    <div className="mt-2 text-on-surface-variant">
                       {results['summarise'] || <span className="italic text-on-surface-variant/60">Click "Generate all cards" to produce a summary.</span>}
                    </div>
                 </div>
               )}
            </div>

            {/* Action Items Card */}
            <div className="bg-surface border border-outline/40 rounded-xl overflow-hidden shadow-sm">
               <button 
                 onClick={() => toggleCard('action_items')}
                 className="w-full flex items-center justify-between p-4 hover:bg-surface-container-low transition-colors"
               >
                  <div className="flex items-center gap-3">
                     <div className="w-8 h-8 rounded-lg bg-surface-container flex items-center justify-center text-primary">
                        <CheckSquare size={16} />
                     </div>
                     <span className="font-bold text-[15px] text-on-surface">Action items</span>
                  </div>
                  {expandedCards['action_items'] ? <ChevronUp size={16} className="text-on-surface-variant" /> : <ChevronDown size={16} className="text-on-surface-variant" />}
               </button>
               {expandedCards['action_items'] && (
                 <div className="p-4 pt-0 border-t border-outline/10 text-sm">
                    <div className="flex flex-col gap-4 w-full mt-3">
                       <label className="flex items-start gap-3 opacity-60">
                          <input type="checkbox" className="mt-1 rounded border-outline bg-surface" checked readOnly />
                          <span className="text-[14px] text-on-surface line-through">Customer to verify login is stable after the next session</span>
                       </label>
                       <label className="flex items-start gap-3">
                          <input type="checkbox" className="mt-1 rounded border-outline bg-surface" readOnly />
                          <span className="text-[14px] text-on-surface">Agent to log the session token issue for engineering review</span>
                       </label>
                       <label className="flex items-start gap-3">
                          <input type="checkbox" className="mt-1 rounded border-outline bg-surface" readOnly />
                          <span className="text-[14px] text-on-surface">Follow up email to customer confirming resolution</span>
                       </label>
                    </div>
                 </div>
               )}
            </div>

            {/* Add AI Card button */}
            <button className="w-full py-3 mt-2 border border-dashed border-outline/60 rounded-xl text-sm font-bold text-on-surface-variant hover:text-on-surface hover:border-outline hover:bg-surface-container transition-all flex items-center justify-center gap-2">
               <Plus size={16} /> Add AI card
            </button>

         </div>

         {/* Bottom Action */}
         <div className="p-6 border-t border-outline/30 bg-surface-container-low shrink-0 text-center">
            <button className="w-full py-3 bg-surface border border-outline/50 hover:bg-surface-container rounded-xl text-[15px] font-bold text-on-surface transition-all flex items-center justify-center gap-2 shadow-sm mb-3">
               <Star size={16} className="fill-on-surface" /> Generate all cards
            </button>
            <p className="text-[12px] text-on-surface-variant">Uses 1 AI credit per card</p>
         </div>

      </div>

    </div>
  );
}
