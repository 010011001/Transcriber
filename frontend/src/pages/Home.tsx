import React, { useState, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { UploadCloud, Sparkles, Mic, FileText, Layers, Link as LinkIcon } from 'lucide-react';
import SaaSCard from '../components/SaaSCard';
import { api } from '../lib/api';

export default function Home() {
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();

  const [youtubeUrl, setYoutubeUrl] = useState('');
  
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
        navigate('/pricing');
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

  return (
    <div className="w-full max-w-[1200px] mx-auto px-6 py-12 flex flex-col items-center">
      
      {/* Hero Header */}
      <header className="text-center mb-12">
        <div className="inline-flex items-center gap-2 px-4 py-1 mb-6 text-sm font-bold text-primary bg-primary-fixed border border-primary-fixed-dim rounded-full">
          <Sparkles size={16} /> SoundInk Intelligence
        </div>
        <h1 className="text-4xl sm:text-5xl md:text-6xl font-extrabold text-on-surface tracking-tight leading-tight mb-4 font-display">
          The Architectural Editor
        </h1>
        <p className="text-base sm:text-lg text-on-surface-variant max-w-2xl mx-auto px-2">
          Transform your audio into authoritative archives. Experience crystal-clear diarization and instantaneous synthesis powered by neural engines.
        </p>
      </header>

      {/* Upload Zone */}
      <div className="w-full max-w-2xl mb-16">
        <form id="file-form" onSubmit={(e) => e.preventDefault()} className="relative">
          <div 
            className={`flex flex-col items-center justify-center p-12 text-center border-2 border-dashed rounded-2xl cursor-pointer transition-all ${isDragging ? 'bg-primary-fixed border-primary' : 'bg-transparent border-outline hover:bg-surface-container'}`}
            onDragEnter={handleDrag}
            onDragLeave={handleDrag}
            onDragOver={handleDrag}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
          >
            <input 
              type="file" 
              ref={fileInputRef} 
              className="hidden" 
              accept="audio/*,video/*" 
              onChange={handleChange}
            />
            <div className="w-16 h-16 mb-6 rounded-xl bg-surface flex items-center justify-center shadow-ambient text-primary">
              {isUploading ? <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full"></div> : <UploadCloud size={32} />}
            </div>
            <h3 className="text-xl font-bold text-on-surface mb-2">
              {isUploading ? "Uploading..." : "Drag and drop audio or video"}
            </h3>
            <p className="text-xs sm:text-sm font-medium text-on-surface-variant uppercase tracking-wider">
              MP3, WAV, MP4, OR MOV UP TO 500MB
            </p>
            {error && <p className="mt-4 text-sm text-error">{error}</p>}
          </div>
        </form>

        <div className="flex items-center gap-4 my-8">
          <div className="h-px bg-outline flex-1"></div>
          <span className="text-sm font-semibold text-on-surface-variant uppercase tracking-wider">or paste link</span>
          <div className="h-px bg-outline flex-1"></div>
        </div>

        <form onSubmit={processUrl} className="relative flex flex-col sm:flex-row items-stretch sm:items-center bg-transparent sm:bg-surface sm:border sm:border-outline rounded-xl sm:p-2 sm:shadow-ambient sm:focus-within:border-primary sm:focus-within:ring-2 sm:focus-within:ring-primary/20 transition-all gap-2 sm:gap-0">
          <div className="relative flex items-center bg-surface border border-outline sm:border-none rounded-xl sm:rounded-none p-2 sm:p-0 flex-1 shadow-ambient sm:shadow-none focus-within:border-primary focus-within:ring-2 focus-within:ring-primary/20 sm:focus-within:ring-0 sm:focus-within:border-transparent transition-all">
            <div className="pl-3 pr-2 text-on-surface-variant flex-shrink-0">
              <LinkIcon size={20} />
            </div>
            <input 
              type="url" 
              placeholder="Paste YouTube or media URL here..." 
              value={youtubeUrl}
              onChange={(e) => setYoutubeUrl(e.target.value)}
              className="flex-1 min-w-0 bg-transparent border-none outline-none text-on-surface placeholder-on-surface-variant px-2 py-2" 
              required
              disabled={isUploading}
            />
          </div>
          <button 
            type="submit" 
            disabled={isUploading || !youtubeUrl}
            className="w-full sm:w-auto sm:ml-2 px-6 py-4 sm:py-2.5 bg-primary text-on-primary rounded-xl sm:rounded-lg font-bold shadow-glow hover:brightness-105 disabled:opacity-50 disabled:cursor-not-allowed transition-all shrink-0"
          >
            {isUploading ? "Processing..." : "Transcribe"}
          </button>
        </form>
      </div>

      {/* Features Grid */}
      <div className="w-full">
        <div className="flex items-center gap-3 mb-8 justify-center">
          <Layers className="text-primary" size={24} />
          <h2 className="text-2xl font-bold text-on-surface font-display">How SoundInk Works</h2>
        </div>
        
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
          <SaaSCard className="flex flex-col items-center text-center">
            <Sparkles className="text-primary mb-4" size={32} />
            <h4 className="text-lg font-bold mb-2">AI Summary</h4>
            <p className="text-sm text-on-surface-variant">Automatic generation of executive summaries and key takeaways.</p>
          </SaaSCard>
          <SaaSCard className="flex flex-col items-center text-center">
            <Mic className="text-primary mb-4" size={32} />
            <h4 className="text-lg font-bold mb-2">Speaker Diarization</h4>
            <p className="text-sm text-on-surface-variant">Intelligent separation of multiple voices with distinct formatting.</p>
          </SaaSCard>
          <SaaSCard className="flex flex-col items-center text-center">
            <FileText className="text-primary mb-4" size={32} />
            <h4 className="text-lg font-bold mb-2">Rich Export</h4>
            <p className="text-sm text-on-surface-variant">Export your transcripts as PDF, SRT, or TXT with professional timestamps.</p>
          </SaaSCard>
        </div>
      </div>
    </div>
  );
}
