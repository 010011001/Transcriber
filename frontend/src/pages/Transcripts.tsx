import React, { useState, useRef } from 'react';
import { Search, Loader2, UploadCloud, Link as LinkIcon, Sparkles, Check, FileText, Clock, Activity } from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../lib/api';
import type { RecentTask } from '../types';
import { useTranscripts } from '../hooks';
import { useAuth } from '../contexts/AuthContext';

export default function Transcripts() {
  const { activeTasks, recentTasks, loadingMore, hasMore, loadMore, totalTranscripts, totalMinutes } = useTranscripts();
  const { user } = useAuth();
  const [searchQuery, setSearchQuery] = useState('');
  
  // Upload State
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [youtubeUrl, setYoutubeUrl] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();

  // Upload Logic
  const handleDrag = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === 'dragenter' || e.type === 'dragover') {
      setIsDragging(true);
    } else if (e.type === 'dragleave') {
      setIsDragging(false);
    }
  };

  const processFile = async (file: File) => {
    if (!file) return;
    setIsUploading(true);
    setError(null);

    const formData = new FormData();
    formData.append('file', file);

    try {
      const response = await api.post('/transcribe/file', formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      });
      navigate(`/processing/${response.data.task_id}`);
    } catch (err: any) {
      console.error("Upload error", err);
      if (err.response?.status === 401) {
        navigate('/login');
      } else if (err.response?.status === 402) {
        navigate('/pricing');
      } else {
        setError(err.response?.data?.detail || "Upload failed. Please try again.");
      }
    } finally {
      setIsUploading(false);
    }
  };

  const processUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!youtubeUrl) return;
    setIsUploading(true);
    setError(null);
    try {
      const response = await api.post('/transcribe/url', { video_url: youtubeUrl });
      navigate(`/processing/${response.data.task_id}`);
    } catch (err: any) {
      console.error("Upload error", err);
      if (err.response?.status === 401) {
        navigate('/login');
      } else if (err.response?.status === 402) {
        setError("You do not have enough credits to transcribe this URL. Please upgrade your plan.");
      } else {
        setError(err.response?.data?.detail || "Failed to submit link. Please try again.");
      }
    } finally {
      setIsUploading(false);
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      processFile(e.dataTransfer.files[0]);
    }
  };

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    e.preventDefault();
    if (e.target.files && e.target.files[0]) {
      processFile(e.target.files[0]);
    }
  };

  // Date Formatting
  const formatDate = (val: string | number) => {
    if (!val || val === '--') return '--';
    try {
      let date: Date;
      if (!isNaN(Number(val))) {
        date = new Date(Number(val) * 1000);
      } else {
        date = new Date(String(val).replace(' ', 'T'));
      }
      if (isNaN(date.getTime())) return String(val);
      return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
    } catch {
      return String(val);
    }
  };

  const allTasks = [...activeTasks, ...recentTasks];
  const filteredTasks = allTasks.filter(task => {
    const name = task.source_name || task.filename || task.id || '';
    return name.toLowerCase().includes(searchQuery.toLowerCase());
  });
  
  const totalCredits = (user?.free_credits ?? 0) + (user?.basic_credits ?? 0) + (user?.pro_credits ?? 0);
  const firstName = user?.full_name?.split(' ')[0] || user?.email?.split('@')[0] || 'User';

  const getCreditSubtitle = () => {
    if (!user) return '';
    const tier = user.subscription_tier;
    if (tier === 'basic' || tier === 'pro') {
      return `You have ${totalCredits} credits — free credits: 1 per 10 min · paid credits: 1 per 30 min`;
    }
    return `You have ${user.free_credits || 0} free credits today — resets at 12:00 PM UTC · 1 credit = 10 min`;
  };

  return (
    <div className="w-full max-w-[1000px] mx-auto px-6 py-8 flex flex-col gap-6">

      {/* Header */}
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-2xl font-bold text-transparent bg-clip-text bg-gradient-to-r from-[#5a55d1] to-[#9333ea] mb-1">
            Good morning, {firstName}
          </h1>
          <p className="text-sm font-medium text-on-surface-variant">{getCreditSubtitle()}</p>
        </div>
      </div>

      {error && (
        <div className="bg-red-500/10 text-red-500 border border-red-500/20 px-4 py-3 rounded-lg text-sm font-semibold">
          {error}
        </div>
      )}

      {/* Upload Box */}
      <div className="bg-gradient-to-br from-white to-[#f8f9fc] border border-outline/30 rounded-2xl p-8 flex flex-col md:flex-row items-center gap-8 justify-center shadow-[0_2px_10px_rgba(0,0,0,0.02)]">
        
        {/* Drag & Drop Area */}
        <div 
          className={`group flex-1 w-full max-w-sm rounded-2xl border-2 border-dashed flex items-center gap-4 p-5 cursor-pointer transition-all duration-300 hover:-translate-y-0.5 hover:shadow-md ${isDragging ? 'border-[#5a55d1] bg-[#5a55d1]/5 scale-[1.02]' : 'border-outline/50 hover:border-[#5a55d1]/50 hover:bg-white'}`}
          onDragEnter={handleDrag}
          onDragLeave={handleDrag}
          onDragOver={handleDrag}
          onDrop={handleDrop}
          onClick={() => fileInputRef.current?.click()}
        >
          <input 
            type="file" 
            ref={fileInputRef} 
            onChange={handleChange} 
            className="hidden" 
            accept="audio/*,video/*" 
          />
          <div className="w-12 h-12 rounded-xl bg-gradient-to-br from-[#5a55d1] to-[#9333ea] flex flex-col items-center justify-center shrink-0 shadow-md shadow-indigo-500/20 text-white transition-transform duration-300 group-hover:scale-110">
            <UploadCloud size={20} />
          </div>
          <div className="flex flex-col">
            <span className="text-[14px] font-bold text-on-surface leading-snug">Drop audio or video here</span>
            <span className="text-[11px] font-medium text-on-surface-variant mt-0.5 leading-snug">MP3, WAV, MP4, MOV<br/>&mdash; up to 500 MB</span>
          </div>
        </div>

        <div className="text-[12px] font-semibold text-on-surface-variant uppercase tracking-wider">or</div>

        {/* URL Input */}
        <div className="flex-1 w-full max-w-sm">
          <form onSubmit={processUrl} className="flex flex-col sm:flex-row items-center gap-3 w-full">
            <div className="relative w-full group">
              <LinkIcon size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant group-focus-within:text-[#5a55d1] transition-colors" />
              <input 
                type="url"
                placeholder="Paste YouTube or drive link..."
                value={youtubeUrl}
                onChange={(e) => setYoutubeUrl(e.target.value)}
                className="w-full bg-white border border-outline/50 text-on-surface text-[13px] rounded-xl pl-9 pr-4 py-2.5 focus:outline-none focus:ring-2 focus:ring-[#5a55d1]/20 focus:border-[#5a55d1] transition-all shadow-sm"
                required
                disabled={isUploading}
              />
            </div>
            <button
              type="submit"
              disabled={isUploading || !youtubeUrl}
              className="px-6 py-2.5 bg-gradient-to-r from-[#5a55d1] to-[#6366f1] hover:from-[#4f46e5] hover:to-[#4f46e5] text-white text-[13px] font-bold rounded-xl disabled:opacity-50 disabled:cursor-not-allowed transition-all duration-300 shrink-0 shadow-md hover:shadow-lg hover:shadow-indigo-500/25 hover:-translate-y-0.5"
            >
              Transcribe
            </button>
          </form>
        </div>

      </div>

      {/* Stats Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-5">
        <div className="relative bg-white border border-[#e5e7eb] rounded-2xl p-6 overflow-hidden flex flex-col shadow-[0_2px_10px_rgba(0,0,0,0.02)] hover:-translate-y-1 hover:shadow-md transition-all duration-300 cursor-default">
          <div className="absolute -top-8 -right-8 w-32 h-32 rounded-full bg-purple-100/50"></div>
          <div className="w-12 h-12 rounded-xl bg-purple-100 flex items-center justify-center text-purple-600 mb-6 relative z-10 transition-transform hover:scale-105 duration-300">
            <FileText size={20} />
          </div>
          <div className="text-4xl font-bold text-on-surface mb-1 relative z-10">{totalTranscripts}</div>
          <div className="text-[13px] font-medium text-on-surface-variant mb-4 relative z-10">Transcripts made</div>
          <div className="inline-flex items-center justify-center px-3 py-1 rounded-full text-xs font-bold bg-purple-100 text-purple-700 w-fit relative z-10">
            all time
          </div>
        </div>

        <div className="relative bg-white border border-[#e5e7eb] rounded-2xl p-6 overflow-hidden flex flex-col shadow-[0_2px_10px_rgba(0,0,0,0.02)] hover:-translate-y-1 hover:shadow-md transition-all duration-300 cursor-default">
          <div className="absolute -top-8 -right-8 w-32 h-32 rounded-full bg-emerald-100/50"></div>
          <div className="w-12 h-12 rounded-xl bg-emerald-100 flex items-center justify-center text-emerald-600 mb-6 relative z-10 transition-transform hover:scale-105 duration-300">
            <Clock size={20} />
          </div>
          <div className="text-4xl font-bold text-on-surface mb-1 relative z-10">{totalMinutes}</div>
          <div className="text-[13px] font-medium text-on-surface-variant mb-4 relative z-10">Minutes transcribed</div>
          <div className="inline-flex items-center justify-center px-3 py-1 rounded-full text-xs font-bold bg-emerald-100 text-emerald-700 w-fit relative z-10">
            all time
          </div>
        </div>

        <div className="relative bg-white border border-[#e5e7eb] rounded-2xl p-6 overflow-hidden flex flex-col shadow-[0_2px_10px_rgba(0,0,0,0.02)] hover:-translate-y-1 hover:shadow-md transition-all duration-300 cursor-default">
          <div className="absolute -top-8 -right-8 w-32 h-32 rounded-full bg-orange-100/50"></div>
          <div className="w-12 h-12 rounded-xl bg-orange-100 flex items-center justify-center text-orange-600 mb-6 relative z-10 transition-transform hover:scale-105 duration-300">
            <Activity size={20} />
          </div>
          <div className="text-4xl font-bold text-on-surface mb-1 relative z-10">{totalCredits}</div>
          <div className="text-[13px] font-medium text-on-surface-variant mb-4 relative z-10">Credits remaining today</div>
          <div className="inline-flex items-center justify-center px-3 py-1 rounded-full text-xs font-bold bg-orange-100 text-orange-700 w-fit relative z-10">
            resets at noon UTC
          </div>
        </div>
      </div>

      {/* Recent Transcripts Table */}
      <div className="w-full bg-white border border-outline/30 rounded-2xl flex flex-col shadow-[0_2px_10px_rgba(0,0,0,0.02)] overflow-hidden">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between p-5 border-b border-outline/30 gap-4 bg-gradient-to-r from-[#f8f9fc] to-white">
          <h3 className="text-[16px] font-bold text-on-surface">Recent transcripts</h3>
          <div className="relative w-full sm:w-64 group">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant group-focus-within:text-[#5a55d1] transition-colors" />
            <input 
              type="text" 
              placeholder="Search..." 
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-9 pr-4 py-2 bg-white border border-outline/50 text-[13px] rounded-xl focus:outline-none focus:ring-2 focus:ring-[#5a55d1]/20 focus:border-[#5a55d1] transition-all text-on-surface shadow-sm"
            />
          </div>
        </div>

        {/* Column Headers */}
        <div className="grid grid-cols-12 px-6 py-3 border-b border-outline/30 bg-[#f8f9fc] text-[10px] font-bold text-on-surface-variant uppercase tracking-widest">
          <div className="col-span-5 sm:col-span-5">FILE</div>
          <div className="col-span-3 sm:col-span-3 text-left">DATE</div>
          <div className="col-span-2 sm:col-span-2 text-left">CREDITS</div>
          <div className="col-span-2 sm:col-span-2 text-right">STATUS</div>
        </div>

        {/* Rows */}
        <div className="flex flex-col max-h-[500px] overflow-y-auto">
          {filteredTasks.length === 0 ? (
            <div className="py-12 text-center text-[13px] text-on-surface-variant font-medium">
              {searchQuery ? 'No transcripts match your search.' : 'No recent transcriptions found.'}
            </div>
          ) : (
            filteredTasks.map((task) => {
              const taskId = task.task_id || task.id;
              const isProcessing = task.status !== 'completed' && task.status !== 'failed';
              const isDone = task.status === 'completed';
              
              return (
                <Link 
                  key={taskId} 
                  to={isDone ? `/transcript/${taskId}` : `/processing/${taskId}`}
                  className="grid grid-cols-12 items-center px-6 py-4 border-b border-outline/10 hover:bg-[#f8f9fc] transition-colors duration-200 group cursor-pointer"
                >
                  <div className="col-span-5 sm:col-span-5 pr-4 flex items-center gap-2">
                    <span className="text-[13px] font-semibold text-on-surface truncate block group-hover:text-primary transition-colors">
                      {task.source_name || task.filename || 'Unknown File'}
                    </span>
                    {task.created_via && (
                      <span className="shrink-0 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider rounded bg-surface-variant text-on-surface-variant">
                        {task.created_via === 'api' ? 'API' : 'Web'}
                      </span>
                    )}
                  </div>
                  
                  <div className="col-span-3 sm:col-span-3">
                    <span className="text-[12px] font-semibold text-on-surface-variant">{formatDate(task.time || '--')}</span>
                  </div>

                  <div className="col-span-2 sm:col-span-2 flex items-center">
                    <div className="flex items-center gap-1.5 text-primary">
                      <div className="w-3 h-3 rounded-full border border-primary flex items-center justify-center shrink-0">
                        <span className="text-[8px] font-bold">i</span>
                      </div>
                      <span className="text-[12px] font-bold">{task.credits_cost ?? 1}</span>
                    </div>
                  </div>

                  <div className="col-span-2 sm:col-span-2 flex items-center justify-end">
                    {isDone && (
                      <div className="flex items-center gap-1.5 px-3 py-1 bg-emerald-100/80 border border-emerald-200/50 text-emerald-700 rounded-full shadow-sm">
                        <Check size={12} strokeWidth={3} className="text-emerald-600" />
                        <span className="text-[11px] font-bold tracking-wide">Done</span>
                      </div>
                    )}
                    {isProcessing && (
                      <div className="flex items-center gap-1.5 px-3 py-1 bg-orange-500/10 border border-orange-500/20 text-orange-600 dark:text-orange-400 rounded-full">
                        <span className="w-1.5 h-1.5 rounded-full bg-orange-500 animate-pulse"></span>
                        <span className="text-[11px] font-bold tracking-wide">Processing</span>
                      </div>
                    )}
                    {task.status === 'failed' && (
                      <div className="flex items-center gap-1.5 px-3 py-1 bg-error/10 border border-error/20 text-error rounded-full">
                        <span className="w-1.5 h-1.5 rounded-full bg-error"></span>
                        <span className="text-[11px] font-bold tracking-wide">Failed</span>
                      </div>
                    )}
                  </div>
                </Link>
              );
            })
          )}

          {hasMore && !searchQuery && (
            <div className="p-4 flex justify-center">
              <button 
                onClick={loadMore}
                disabled={loadingMore}
                className="px-6 py-2 border border-outline rounded-lg text-[13px] font-bold text-on-surface-variant hover:text-primary hover:border-primary/50 transition-colors flex items-center gap-2"
              >
                {loadingMore ? <><Loader2 size={14} className="animate-spin" /> Loading...</> : 'Load More'}
              </button>
            </div>
          )}
        </div>
      </div>

      {/* SoundInked AI Promo Banner */}
      <div className="w-full bg-gradient-to-r from-[#f5f3ff] to-[#fff1f2] border border-[#e5e7eb] rounded-2xl p-6 flex flex-col sm:flex-row sm:items-center gap-5 shadow-sm hover:shadow-md transition-shadow">
        <div className="w-12 h-12 rounded-xl bg-gradient-to-br from-[#5a55d1] to-[#e11d48] flex items-center justify-center text-white shrink-0 shadow-md">
          <Sparkles size={20} className="fill-white" />
        </div>
        <div>
          <h3 className="text-[14px] font-bold text-gray-900 mb-1">SoundInked AI &mdash; open any transcript to unlock</h3>
          <p className="text-[12px] text-gray-600 font-medium mb-3">Generate speaker breakdowns, summaries, and action items on demand</p>
          <div className="flex items-center flex-wrap gap-2">
            <span className="px-3 py-1 text-[11px] font-bold tracking-wide text-[#5a55d1] bg-white border border-[#5a55d1]/20 rounded-full shadow-sm">Speakers</span>
            <span className="px-3 py-1 text-[11px] font-bold tracking-wide text-[#5a55d1] bg-white border border-[#5a55d1]/20 rounded-full shadow-sm">Summaries</span>
            <span className="px-3 py-1 text-[11px] font-bold tracking-wide text-[#5a55d1] bg-white border border-[#5a55d1]/20 rounded-full shadow-sm">Action items</span>
          </div>
        </div>
      </div>

    </div>
  );
}
