import React, { useState, useRef, useEffect } from 'react';
import { Search, Loader2, UploadCloud, Link as LinkIcon, Check, FileText, FileAudio, Radio, Clock, Activity, Settings, Pencil, Trash2, X, Bot, Globe } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { api } from '../lib/api';
import { useTranscripts } from '../hooks';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { parseApiError } from '../utils/errorMessages';
import { setPendingUpload } from '../lib/pendingUpload';
import { Hint } from '../components';
import { markHintSeen } from '../lib/hints';
import FirstRunBanner from '../components/common/FirstRunBanner';
import { setHasTranscriptsMarker } from '../lib/firstRun';
import { LIMITS } from '../lib/plans';
import { useNotificationContext } from '../contexts/NotificationContext';

export default function Transcripts() {
  const { activeTasks, recentTasks, loadingMore, hasMore, loadMore, removeTask, renameTask, totalTranscripts, totalMinutes, initialLoaded } = useTranscripts();
  const { user } = useAuth();
  const { showToast } = useToast();
  const { pushLocalNotification } = useNotificationContext();
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'fileurl' | 'live' | 'voice_ai' | 'widget_chat'>('all');
  // Collapsed by default so the feed stays a contained, scrollable panel; "View more" expands it.
  const [feedExpanded, setFeedExpanded] = useState(false);

  // Upload State
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [youtubeUrl, setYoutubeUrl] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();

  // Menu / Rename / Delete state
  const [openMenuId, setOpenMenuId] = useState<string | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null);
  const [actionLoading, setActionLoading] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  // Zero-vs-some transcripts, known only after the first fetch. Drives the
  // first-run banner here and the "Welcome" vs "Welcome back" greeting in
  // the headers (via the device-local marker).
  const hasAnyTranscripts = totalTranscripts > 0 || activeTasks.length > 0 || recentTasks.length > 0;
  useEffect(() => {
    if (initialLoaded && hasAnyTranscripts) setHasTranscriptsMarker();
  }, [initialLoaded, hasAnyTranscripts]);

  // Close menu when clicking outside
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setOpenMenuId(null);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  const handleRenameSubmit = async (taskId: string) => {
    const trimmed = renameValue.trim();
    if (!trimmed) return;
    setActionLoading(true);
    try {
      await api.patch(`/api/transcripts/${taskId}`, { title: trimmed });
      renameTask(taskId, trimmed);
      showToast({ type: 'success', message: 'Transcript renamed.' });
    } catch {
      showToast({ type: 'error', message: 'Failed to rename transcript.' });
    } finally {
      setActionLoading(false);
      setRenamingId(null);
    }
  };

  const handleDelete = async (taskId: string) => {
    setActionLoading(true);
    try {
      await api.delete(`/api/transcripts/${taskId}`);
      removeTask(taskId);
      showToast({ type: 'success', message: 'Transcript deleted.' });
    } catch {
      showToast({ type: 'error', message: 'Failed to delete transcript.' });
    } finally {
      setActionLoading(false);
      setDeleteConfirmId(null);
    }
  };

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

    // Ceiling lives in lib/plans.ts so the guard, the dropzone label and the
    // Help page can't drift apart.
    const maxFileSizeMB = LIMITS.webUploadGB * 1000;
    const fileSizeMB = file.size / (1024 * 1024);

    if (fileSizeMB > maxFileSizeMB) {
      const isVideo = file.type.startsWith('video/') ||
        ['.mp4', '.mov', '.avi', '.mkv', '.webm'].some(ext =>
          file.name.toLowerCase().endsWith(ext)
        );

      showToast({
        type: 'error',
        message: isVideo
          ? `File too large (${Math.round(fileSizeMB)}MB). Maximum file size is ${LIMITS.webUploadGB}GB.`
          : `File too large (${Math.round(fileSizeMB)}MB). Maximum file size is ${LIMITS.webUploadGB}GB. Try compressing your audio file first.`
      });
      return;
    }

    setError(null);
    markHintSeen('url_upload'); // they've made their choice — hint's job is done
    setPendingUpload(file);
    navigate('/processing/uploading');
  };

  const processUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!youtubeUrl) return;
    setIsUploading(true);
    setError(null);
    try {
      const response = await api.post('/transcribe/url', { video_url: youtubeUrl });
      markHintSeen('url_upload'); // they've made their choice — hint's job is done
      navigate(`/processing/${response.data.task_id}`);
    } catch (err: any) {
      console.error("Upload error", err);
      if (err.response?.status === 401) {
        navigate('/signin');
      } else {
        const toastData = parseApiError(err);
        setError(toastData.message);
        showToast(toastData);
        const isCreditError = err.response?.status === 402;
        pushLocalNotification({
          type: 'transcription',
          title: 'Transcription failed',
          message: toastData.message,
          link: isCreditError ? '/pricing' : undefined,
        });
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

  // Parse a task's timestamp into a Date (handles unix seconds or ISO-ish strings).
  const toDate = (val: string | number | undefined): Date | null => {
    if (val === undefined || val === null || val === '--') return null;
    let d: Date;
    if (!isNaN(Number(val))) d = new Date(Number(val) * 1000);
    else d = new Date(String(val).replace(' ', 'T'));
    return isNaN(d.getTime()) ? null : d;
  };

  // Relative "time ago" for recent items; falls back to absolute date for old ones.
  const relativeTime = (val: string | number | undefined) => {
    const d = toDate(val);
    if (!d) return '—';
    const diff = (Date.now() - d.getTime()) / 1000;
    if (diff < 60) return 'just now';
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    if (diff < 172800) return 'yesterday';
    return formatDate(val);
  };

  const allTasks = [...activeTasks, ...recentTasks];
  const filteredTasks = allTasks.filter(task => {
    const name = task.source_name || task.filename || task.id || '';
    if (!name.toLowerCase().includes(searchQuery.toLowerCase())) return false;
    if (statusFilter === 'all') return true;
    const isLive = task.source_type === 'live';
    const isVoiceAi = (['voice_ai', 'assistant_chat'].includes(task.source_type || ''));
    // Website chats come from a STRANGER on the owner's site, not the owner —
    // a separate thing to review, so it gets its own filter rather than being
    // lumped in with their own spoken sessions.
    const isWidgetChat = task.source_type === 'widget_chat';
    if (statusFilter === 'live') return isLive;
    if (statusFilter === 'voice_ai') return isVoiceAi;
    if (statusFilter === 'widget_chat') return isWidgetChat;
    if (statusFilter === 'fileurl') return !isLive && !isVoiceAi && !isWidgetChat; // file or URL uploads
    return true;
  });

  // Group the filtered feed into day buckets for the timeline.
  const groupLabel = (val: string | number | undefined): string => {
    const d = toDate(val);
    if (!d) return 'Earlier';
    const now = new Date();
    const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    const t = d.getTime();
    if (t >= startToday) return 'Today';
    if (t >= startToday - 86400000) return 'Yesterday';
    if (t >= startToday - 7 * 86400000) return 'This week';
    return 'Earlier';
  };
  const GROUP_ORDER = ['Today', 'Yesterday', 'This week', 'Earlier'];
  const groupedTasks = GROUP_ORDER
    .map(label => ({
      label,
      tasks: filteredTasks.filter(t => {
        const isProc = t.status !== 'completed' && t.status !== 'failed';
        // In-flight items always belong to "Today" at the top of the feed.
        return isProc ? label === 'Today' : groupLabel(t.time) === label;
      }),
    }))
    .filter(g => g.tasks.length > 0);

  const totalCredits = (user?.free_credits ?? 0) + (user?.sub_credits ?? 0) + (user?.addon_credits ?? 0) + (user?.trial_credits ?? 0);
  const firstName = user?.full_name?.split(' ')[0] || user?.email?.split('@')[0] || 'User';

  const getCreditSubtitle = () => {
    if (!user) return '';
    const tier = user.subscription_tier;
    if (tier === 'starter' || tier === 'creator' || tier === 'pro') {
      return `You have ${totalCredits} credits — 1 credit = 3 min file · 2 min live · plan credits reset at renewal`;
    }
    return `You have ${totalCredits} credits — daily free credits reset at 12:00 PM UTC · 1 credit = 3 min of file/URL transcription`;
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



      {initialLoaded && !hasAnyTranscripts && <FirstRunBanner />}

      <Hint id="url_upload">
        New here? Paste a YouTube link below — it's the easiest way to start. Or upload an audio or video file if you have one.
      </Hint>

      {/* Upload Box */}
      <div className="bg-gradient-to-br from-white to-[#f8f9fc] border border-outline/30 rounded-2xl p-8 flex flex-col lg:flex-row items-center gap-8 justify-center shadow-[0_2px_10px_rgba(0,0,0,0.02)]">
        
        {/* Drag & Drop Area */}
        <div 
          className={`group flex-1 w-full max-w-sm rounded-2xl border-2 ${isDragging ? 'border-[#5a55d1] bg-[#5a55d1]/5 scale-[1.02]' : 'border-dashed border-outline/50 hover:border-[#5a55d1]/50 hover:bg-white'} flex items-center gap-4 p-5 cursor-pointer transition-all duration-300 hover:-translate-y-0.5 hover:shadow-md`}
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
            accept="audio/*,video/*,.aac,.mp3,.mp4,.wav,.m4a,.webm,.ogg,.flac,.wma,.mkv,.avi,.mov,.opus"
          />
          <div className="w-12 h-12 rounded-xl bg-gradient-to-br from-[#5a55d1] to-[#9333ea] flex flex-col items-center justify-center shrink-0 shadow-md shadow-indigo-500/20 text-white transition-transform duration-300 group-hover:scale-110">
            <UploadCloud size={20} />
          </div>
          <div className="flex flex-col">
            <span className="text-[14px] font-bold text-on-surface leading-snug">Drop audio or video here</span>
            <span className="text-[11px] font-medium text-on-surface-variant mt-0.5 leading-snug">MP3, WAV, MP4, MOV — up to {LIMITS.webUploadGB}GB<br/><span style={{color: 'var(--color-on-surface-variant)', opacity: 0.7}}>Large video? Chunked upload is supported automatically</span></span>
          </div>
        </div>

        <div className="text-[12px] font-semibold text-on-surface-variant uppercase tracking-wider">or</div>

        {/* URL Input */}
        <div className="flex-1 w-full max-w-sm">
          <form onSubmit={processUrl} className="flex flex-col sm:flex-row items-center gap-3 w-full">
            <div className="relative w-full group min-w-0 flex-1">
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

      {/* ── Library: timeline feed ─────────────────────────────────── */}
      <div className="flex flex-col gap-4">
        {/* Toolbar: filter tabs + search */}
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-3">
          <div className="flex items-center gap-1 bg-[#f8f9fc] border border-outline/40 rounded-xl p-1 w-full md:w-auto overflow-x-auto">
            {([
              { k: 'all', label: 'All' },
              { k: 'fileurl', label: 'File / URL' },
              { k: 'live', label: 'Live' },
              { k: 'voice_ai', label: 'Chat Assistant' },
              { k: 'widget_chat', label: 'Website chat' },
            ] as const).map((tab) => (
              <button
                key={tab.k}
                onClick={() => setStatusFilter(tab.k)}
                className={`px-3.5 py-1.5 rounded-lg text-[13px] font-semibold whitespace-nowrap transition-colors ${
                  statusFilter === tab.k
                    ? 'bg-[#5a55d1] text-white shadow-sm'
                    : 'text-on-surface-variant hover:text-on-surface'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <div className="relative w-full md:w-64 group">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant group-focus-within:text-[#5a55d1] transition-colors" />
            <input
              type="text"
              placeholder="Search your transcripts…"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-9 pr-4 py-2 bg-white border border-outline/50 text-[13px] rounded-xl focus:outline-none focus:ring-2 focus:ring-[#5a55d1]/20 focus:border-[#5a55d1] transition-all text-on-surface shadow-sm"
            />
          </div>
        </div>

        {/* Feed */}
        {filteredTasks.length === 0 ? (
          <div className="py-20 flex flex-col items-center text-center gap-3 border border-dashed border-outline/50 rounded-2xl">
            <div className="w-12 h-12 rounded-full bg-[#f8f9fc] flex items-center justify-center text-on-surface-variant">
              <FileText size={20} />
            </div>
            <p className="text-[15px] font-medium text-on-surface">
              {searchQuery || statusFilter !== 'all' ? 'Nothing matches that filter' : 'No transcripts yet'}
            </p>
            <p className="text-[13px] text-on-surface-variant max-w-xs">
              {searchQuery || statusFilter !== 'all'
                ? 'Try a different search or filter.'
                : 'Paste a YouTube link above to get started, or upload an audio file you have on hand. Your finished transcripts will appear here.'}
            </p>
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            {/* Contained, scrollable feed panel — keeps the page from growing huge */}
            <div
              className={`flex flex-col gap-7 overflow-y-auto pr-1 transition-[max-height] duration-300 ${
                feedExpanded ? 'max-h-[80vh]' : 'max-h-[520px]'
              }`}
            >
            {groupedTasks.map((group) => (
              <div key={group.label} className="flex flex-col gap-2">
                {/* Day heading */}
                <div className="flex items-center gap-3 px-1">
                  <span className="text-[11px] font-bold uppercase tracking-[0.18em] text-on-surface-variant shrink-0">
                    {group.label}
                  </span>
                  <span className="flex-1 h-px bg-outline/40" />
                  <span className="text-[11px] font-bold text-on-surface-variant tabular-nums shrink-0">
                    {group.tasks.length}
                  </span>
                </div>

                {/* Entries */}
                <div className="flex flex-col">
                  {group.tasks.map((task) => {
                    const taskId = task.task_id || task.id || '';
                    const isProcessing = task.status !== 'completed' && task.status !== 'failed';
                    const isDone = task.status === 'completed';
                    const isFailed = task.status === 'failed';
                    const isRenaming = renamingId === taskId;

                    return (
                      <div
                        key={taskId}
                        onClick={() => {
                          if (isRenaming || openMenuId === taskId) return;
                          navigate(isDone ? `/transcript/${taskId}` : `/processing/${taskId}`);
                        }}
                        className="group relative flex items-center gap-4 px-3 sm:px-4 py-3.5 rounded-xl border border-transparent hover:border-outline/50 hover:bg-[#f8f9fc] transition-all duration-200 cursor-pointer"
                      >
                        {/* Source-type glyph (with processing / failed states) */}
                        <div className={`shrink-0 w-10 h-10 rounded-lg flex items-center justify-center ${
                          isFailed ? 'bg-error/10 text-error'
                          : isProcessing ? 'bg-orange-500/10 text-orange-600'
                          : task.source_type === 'live' ? 'bg-rose-100 text-rose-600'
                          : (['voice_ai', 'assistant_chat'].includes(task.source_type || '')) ? 'bg-violet-100 text-violet-600'
                          : task.source_type === 'widget_chat' ? 'bg-teal-100 text-teal-600'
                          : task.source_type === 'url' ? 'bg-sky-100 text-sky-600'
                          : 'bg-[#5a55d1]/10 text-[#5a55d1]'
                        }`}>
                          {isProcessing ? <Loader2 size={18} className="animate-spin" />
                            : isFailed ? <X size={18} strokeWidth={2.5} />
                            : task.source_type === 'live' ? <Radio size={18} strokeWidth={2.25} />
                            : (['voice_ai', 'assistant_chat'].includes(task.source_type || '')) ? <Bot size={18} strokeWidth={2.25} />
                            : task.source_type === 'widget_chat' ? <Globe size={18} strokeWidth={2.25} />
                            : task.source_type === 'url' ? <LinkIcon size={18} strokeWidth={2.25} />
                            : <FileAudio size={18} strokeWidth={2.25} />}
                        </div>

                        {/* Title + meta */}
                        <div className="flex-1 min-w-0">
                          {isRenaming ? (
                            <form
                              className="flex items-center gap-1.5"
                              onSubmit={(e) => { e.preventDefault(); handleRenameSubmit(taskId); }}
                              onClick={(e) => e.stopPropagation()}
                            >
                              <input
                                autoFocus
                                value={renameValue}
                                onChange={(e) => setRenameValue(e.target.value)}
                                onKeyDown={(e) => { if (e.key === 'Escape') setRenamingId(null); }}
                                className="flex-1 text-[14px] font-semibold bg-white border border-[#5a55d1] rounded-lg px-2 py-1 focus:outline-none focus:ring-2 focus:ring-[#5a55d1]/30 text-on-surface min-w-0"
                                disabled={actionLoading}
                              />
                              <button type="submit" disabled={actionLoading} className="p-1 text-emerald-600 hover:bg-emerald-50 rounded shrink-0">
                                <Check size={14} strokeWidth={3} />
                              </button>
                              <button type="button" onClick={() => setRenamingId(null)} className="p-1 text-gray-400 hover:bg-gray-100 rounded shrink-0">
                                <X size={14} />
                              </button>
                            </form>
                          ) : (
                            <>
                              <div className="flex items-center gap-2 min-w-0">
                                <span className="text-[14px] font-semibold text-on-surface truncate group-hover:text-[#5a55d1] transition-colors">
                                  {task.source_name || task.filename || 'Untitled recording'}
                                </span>
                                {task.source_type === 'live' && (
                                  <span className="shrink-0 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider rounded bg-rose-100 text-rose-600">Live</span>
                                )}
                                {(['voice_ai', 'assistant_chat'].includes(task.source_type || '')) && (
                                  <span className="shrink-0 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider rounded bg-violet-100 text-violet-600">Chat Assistant</span>
                                )}
                                {task.source_type === 'widget_chat' && (
                                  <span className="shrink-0 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider rounded bg-teal-100 text-teal-600">Website</span>
                                )}
                                {task.created_via && (
                                  <span className="shrink-0 hidden sm:inline px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider rounded bg-surface-variant text-on-surface-variant">
                                    {task.created_via === 'api' ? 'API' : 'Web'}
                                  </span>
                                )}
                              </div>
                              <div className="flex items-center gap-2 mt-0.5 text-[12px] text-on-surface-variant">
                                <span className="tabular-nums">
                                  {isProcessing ? 'just now' : relativeTime(task.time)}
                                </span>
                                <span className="text-outline">·</span>
                                <span className="tabular-nums">{task.credits_cost ?? 1} cr</span>
                                {isFailed && <><span className="text-outline">·</span><span className="text-error font-semibold">Failed</span></>}
                              </div>
                              {/* Inline progress bar while processing */}
                              {isProcessing && (
                                <div className="mt-2 h-1 w-full max-w-xs bg-surface-container rounded-full overflow-hidden">
                                  <div className="h-full w-1/2 bg-orange-500 rounded-full animate-pulse" />
                                </div>
                              )}
                            </>
                          )}
                        </div>

                        {/* Actions */}
                        <div className="shrink-0 flex items-center" onClick={(e) => e.stopPropagation()}>
                          <button
                            onClick={() => setOpenMenuId(openMenuId === taskId ? null : taskId)}
                            className="p-1.5 rounded-lg text-gray-400 hover:text-gray-700 hover:bg-gray-100 transition-all opacity-0 group-hover:opacity-100 focus:opacity-100"
                            title="Options"
                          >
                            <Settings size={16} />
                          </button>
                          {openMenuId === taskId && (
                            <div ref={menuRef} className="absolute right-2 top-12 z-50 bg-white border border-outline/30 rounded-xl shadow-lg py-1 w-40 animate-in fade-in slide-in-from-top-1">
                              <button
                                onClick={() => {
                                  setRenamingId(taskId);
                                  setRenameValue(task.source_name || task.filename || '');
                                  setOpenMenuId(null);
                                }}
                                className="w-full flex items-center gap-2.5 px-3.5 py-2.5 text-[13px] font-medium text-on-surface hover:bg-[#f8f9fc] transition-colors"
                              >
                                <Pencil size={14} className="text-gray-400" />
                                Rename
                              </button>
                              <button
                                onClick={() => { setDeleteConfirmId(taskId); setOpenMenuId(null); }}
                                className="w-full flex items-center gap-2.5 px-3.5 py-2.5 text-[13px] font-medium text-red-600 hover:bg-red-50 transition-colors"
                              >
                                <Trash2 size={14} />
                                Delete
                              </button>
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
            </div>{/* /scroll panel */}

            {/* Footer controls: expand/collapse the panel + load older from server */}
            <div className="flex items-center justify-center gap-3 pt-1">
              <button
                onClick={() => setFeedExpanded(v => !v)}
                className="px-4 py-1.5 text-[13px] font-semibold text-on-surface-variant hover:text-[#5a55d1] transition-colors"
              >
                {feedExpanded ? 'View less' : 'View more'}
              </button>
              {hasMore && !searchQuery && statusFilter === 'all' && (
                <button
                  onClick={loadMore}
                  disabled={loadingMore}
                  className="px-4 py-1.5 border border-outline rounded-lg text-[13px] font-semibold text-on-surface-variant hover:text-[#5a55d1] hover:border-[#5a55d1]/50 transition-colors flex items-center gap-2"
                >
                  {loadingMore ? <><Loader2 size={14} className="animate-spin" /> Loading…</> : 'Load older'}
                </button>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Delete Confirmation Modal */}
      {deleteConfirmId && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/40 backdrop-blur-sm" onClick={() => setDeleteConfirmId(null)}>
          <div className="bg-white rounded-2xl shadow-2xl p-6 w-full max-w-sm mx-4" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-[16px] font-bold text-on-surface mb-2">Delete transcript?</h3>
            <p className="text-[13px] text-on-surface-variant mb-6">This action cannot be undone. The transcript will be permanently removed.</p>
            <div className="flex items-center justify-end gap-3">
              <button
                onClick={() => setDeleteConfirmId(null)}
                disabled={actionLoading}
                className="px-4 py-2 text-[13px] font-semibold text-on-surface-variant hover:bg-gray-100 rounded-lg transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={() => handleDelete(deleteConfirmId)}
                disabled={actionLoading}
                className="px-4 py-2 text-[13px] font-bold text-white bg-red-600 hover:bg-red-700 rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50"
              >
                {actionLoading ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
                Delete
              </button>
            </div>
          </div>
        </div>
      )}

    </div>
  );
}
