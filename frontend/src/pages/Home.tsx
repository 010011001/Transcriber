import React, { useState, useRef, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { UploadCloud, Sparkles, Link as LinkIcon, Check } from 'lucide-react';
import { api } from '../lib/api';
import { useAuth } from '../contexts/AuthContext';

const mockData = {
  'Podcast': {
    filename: 'business-podcast-ep12.mp3',
    transcript: [
      "If you've ever wanted to start a software business and if you thought vibe coding made it easy, it just got a whole lot easier. Because for the last 20 years, if you wanted to build real wealth in tech, there was one thing that everyone chased — SaaS, software as a service.",
      "You build something once and people pay you every single month to use it. It's recurring revenue and it scales infinitely if you do it right."
    ],
    results: [
      {
        title: "Executive summary",
        items: [
          "SaaS generates recurring, scalable revenue",
          "Companies sell for 10-50x annual revenue",
          "Vibe coding has dramatically lowered the barrier"
        ]
      },
      {
        title: "Speaker labels",
        badge: "+ on demand",
        isChecklist: false,
        items: [
          { label: "Host:", text: '"You build something once..."' },
          { label: "Guest:", text: '"That\'s why I switched to SaaS..."' }
        ]
      }
    ]
  },
  'Team meeting': {
    filename: 'team-standup-apr22.mp4',
    transcript: [
      "Alright let's get started. Quick updates from everyone — keep it short. We've got the product demo at two so we need to be out of here by nine thirty.",
      "Engineering, what's the status on the auth fix? We had three support tickets come in overnight and the client is watching closely on this one.",
      "Yeah so we identified the root cause last night. It's a token expiry edge case. Fix is ready, just needs a code review before we push to staging."
    ],
    results: [
      {
        title: "Executive summary",
        items: [
          "Auth fix identified — token expiry edge case",
          "Awaiting code review before staging push",
          "Product demo at 2pm — standup kept short"
        ]
      },
      {
        title: "Action items",
        isChecklist: true,
        items: [
          "Review auth fix PR before noon",
          "Prepare for 2pm product demo",
          "Close 3 overnight support tickets"
        ]
      }
    ]
  },
  'Lecture': {
    filename: 'intro-to-ml-lecture3.mp3',
    transcript: [
      "So last week we covered supervised learning and the basic intuition behind gradient descent. Today we're going to go deeper into how neural networks actually learn — specifically backpropagation.",
      "The key idea is this: we want to know how much each weight in the network contributed to the final error. And we do that by working backwards from the output layer, applying the chain rule at each step."
    ],
    results: [
      {
        title: "Executive summary",
        items: [
          "Lecture covers backpropagation in neural networks",
          "Chain rule used to attribute error to each weight",
          "Builds on supervised learning & gradient descent"
        ]
      },
      {
        title: "Key concepts",
        isChecklist: true,
        items: [
          "Backpropagation",
          "Chain rule",
          "Weight error attribution"
        ]
      }
    ]
  },
  'Voice memo': {
    filename: 'idea-dump-tuesday.m4a',
    transcript: [
      "Okay so I just had a thought — what if we reframe the onboarding flow entirely. Instead of asking users to set up their profile first, we let them experience the core feature immediately. Like, drop them straight into a sample transcript.",
      "The hypothesis is that if they see the value in the first thirty seconds, activation rate goes up. We should probably A/B test this against the current flow."
    ],
    results: [
      {
        title: "Executive summary",
        items: [
          "Idea: skip profile setup, show core value first",
          "Show sample transcript on first load",
          "Hypothesis: faster activation improves retention"
        ]
      },
      {
        title: "Action items",
        isChecklist: true,
        items: [
          "Design new onboarding flow",
          "Set up A/B test vs current flow"
        ]
      }
    ]
  },
  'Interview': {
    filename: 'founder-interview-sara.mp3',
    transcript: [
      "So tell me about the moment you decided to go full-time on the startup. What was the tipping point?",
      "Honestly it was when we hit a thousand users without any marketing. I was still at my day job, responding to support emails at midnight, and I realised — if this is growing on its own, I need to give it my full attention or I'll always wonder what could have been."
    ],
    results: [
      {
        title: "Executive summary",
        items: [
          "Founder went full-time after hitting 1,000 users organically",
          "Was managing support while still employed",
          "Organic growth was the deciding signal"
        ]
      },
      {
        title: "Speaker labels",
        badge: "+ on demand",
        isChecklist: false,
        items: [
          { label: "Interviewer:", text: '"What was the tipping point?"' },
          { label: "Sara:", text: '"When we hit a thousand users..."' }
        ]
      }
    ]
  }
};

type TabType = keyof typeof mockData;
const tabs: TabType[] = ['Podcast', 'Team meeting', 'Lecture', 'Voice memo', 'Interview'];

export default function Home() {
  const { user } = useAuth();
  const [activeTab, setActiveTab] = useState<TabType>('Podcast');
  const [isAutoPlaying, setIsAutoPlaying] = useState(true);
  const [animState, setAnimState] = useState<'entered' | 'exiting' | 'entering'>('entered');
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();

  const currentMockData = mockData[activeTab];

  const changeTab = (tab: TabType) => {
    if (tab === activeTab) return;
    setAnimState('exiting');
    setTimeout(() => {
      setActiveTab(tab);
      setAnimState('entering');
      setTimeout(() => {
        setAnimState('entered');
      }, 50);
    }, 200);
  };

  const getAnimClasses = () => {
    if (animState === 'exiting') return 'opacity-0 -translate-x-4 transition-all duration-200 ease-out';
    if (animState === 'entering') return 'opacity-0 translate-x-4 transition-none';
    return 'opacity-100 translate-x-0 transition-all duration-300 ease-out';
  };

  useEffect(() => {
    if (!isAutoPlaying) return;
    
    const timer = setTimeout(() => {
      const currentIndex = tabs.indexOf(activeTab);
      const nextIndex = (currentIndex + 1) % tabs.length;
      changeTab(tabs[nextIndex]);
    }, 5000); // 5 seconds
    
    return () => clearTimeout(timer);
  }, [activeTab, isAutoPlaying]);

  const handleTabClick = (tab: TabType) => {
    setIsAutoPlaying(false);
    changeTab(tab);
  };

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
          <Sparkles size={16} /> SoundInked Intelligence
        </div>
        <h1 className="text-4xl sm:text-5xl md:text-6xl font-extrabold text-on-surface tracking-tight leading-tight mb-4 font-display">
          Turn speech into structured text
        </h1>
        <p className="text-base sm:text-lg text-on-surface-variant max-w-2xl mx-auto px-2">
          SoundInked converts audio and video into accurate transcripts, summaries, and searchable notes in seconds.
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

      {/* What You Get Section */}
      <section className="w-full max-w-4xl py-10 flex flex-col items-center">
        <div className="w-full text-left mb-4">
          <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest">What you get</p>
        </div>
        
        {/* Tabs */}
        <div className="flex flex-wrap gap-2 w-full mb-6">
          {tabs.map((tab) => (
            <button
              key={tab}
              onClick={() => handleTabClick(tab)}
              className={`px-4 py-1.5 text-sm rounded-full border transition-all ${
                activeTab === tab
                  ? 'bg-primary border-primary text-on-primary shadow-glow font-semibold'
                  : 'bg-transparent border-outline/30 text-on-surface-variant hover:border-outline/60'
              }`}
            >
              {tab}
            </button>
          ))}
        </div>

        {/* Mock UI Box */}
        <div className="w-full bg-surface-container-low border border-outline/30 rounded-2xl overflow-hidden shadow-ambient text-left h-[700px] sm:h-[550px] md:h-[450px] flex flex-col">
          <div className={`flex-1 flex flex-col ${getAnimClasses()}`}>
            {/* Top Bar */}
            <div className="flex items-center px-5 py-3 border-b border-outline/30 bg-surface-container/50">
              <span className="text-sm font-semibold text-on-surface">{currentMockData.filename}</span>
            </div>

            {/* Columns */}
            <div className="flex flex-col md:flex-row flex-1 overflow-y-auto">
              {/* Left Col: Raw Transcript */}
              <div className="flex-1 p-6 border-b md:border-b-0 md:border-r border-outline/30">
                <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest mb-4">Raw Transcript</p>
                <div className="space-y-4">
                  {currentMockData.transcript.map((para, i) => (
                    <p key={i} className="text-sm text-on-surface-variant leading-relaxed">{para}</p>
                  ))}
                </div>
              </div>

              {/* Right Col: AI Results */}
              <div className="flex-1 p-6 bg-surface-container/20">
                <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest mb-4">SoundInked AI Results</p>
                <div className="space-y-4">
                  {currentMockData.results.map((result, i) => (
                    <div key={i} className="bg-surface-container border border-outline/20 rounded-xl p-4">
                      <div className="flex items-center gap-2 mb-3">
                        {result.badge && (
                          <span className="px-2 py-0.5 text-[10px] font-bold text-primary bg-primary-fixed rounded-full uppercase tracking-wider">
                            {result.badge}
                          </span>
                        )}
                        <h4 className="text-sm font-bold text-on-surface">{result.title}</h4>
                      </div>
                      
                      <div className="space-y-2">
                        {result.items.map((item: any, j) => {
                          if (typeof item === 'string') {
                            return (
                              <div key={j} className="flex gap-2 text-sm text-on-surface-variant">
                                <span className={result.isChecklist ? "text-primary" : "text-outline"}>
                                  {result.isChecklist ? <Check size={14} className="mt-0.5" /> : "-"}
                                </span>
                                <span className="leading-relaxed">{item}</span>
                              </div>
                            );
                          } else {
                            return (
                              <div key={j} className="flex gap-2 text-sm text-on-surface-variant">
                                <span className="text-primary"><Check size={14} className="mt-0.5" /></span>
                                <span className="font-semibold text-on-surface min-w-max">{item.label}</span>
                                <span className="leading-relaxed text-on-surface-variant">{item.text}</span>
                              </div>
                            );
                          }
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Why People Use SoundInked Section */}
      <section className="w-full max-w-4xl py-12 text-center">
        <h2 className="text-2xl sm:text-3xl font-extrabold text-on-surface font-display mb-2 tracking-tight">
          Why people use SoundInked
        </h2>
        <p className="text-sm text-on-surface-variant mb-10">
          From a 2-hour podcast to a 30-second voice note — stop re-listening, start working.
        </p>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-left">
          {/* Card 1 */}
          <div className="bg-surface-container-low border border-outline/30 rounded-2xl p-6 flex flex-col gap-2">
            <div className="text-xl mb-1">⏱️</div>
            <h4 className="text-sm font-bold text-on-surface">Save hours every week</h4>
            <p className="text-sm text-on-surface-variant leading-relaxed">
              What takes you 2 hours to re-listen to takes SoundInked seconds. Get the text, move on.
            </p>
          </div>

          {/* Card 2 */}
          <div className="bg-surface-container-low border border-outline/30 rounded-2xl p-6 flex flex-col gap-2">
            <div className="text-xl mb-1">🔍</div>
            <h4 className="text-sm font-bold text-on-surface">Make audio searchable</h4>
            <p className="text-sm text-on-surface-variant leading-relaxed">
              Find any moment in any recording instantly. No more scrubbing through audio to find that one quote.
            </p>
          </div>

          {/* Card 3 */}
          <div className="bg-surface-container-low border border-outline/30 rounded-2xl p-6 flex flex-col gap-2">
            <div className="text-xl mb-1">📋</div>
            <h4 className="text-sm font-bold text-on-surface">Share-ready outputs</h4>
            <p className="text-sm text-on-surface-variant leading-relaxed">
              Get clean summaries and action items you can drop straight into an email, doc, or Slack — no editing.
            </p>
          </div>

          {/* Card 4 */}
          <div className="bg-surface-container-low border border-outline/30 rounded-2xl p-6 flex flex-col gap-2">
            <div className="text-xl mb-1">🌍</div>
            <h4 className="text-sm font-bold text-on-surface">Works in any language</h4>
            <p className="text-sm text-on-surface-variant leading-relaxed">
              Transcribe content in 40+ languages accurately — great for international teams and multilingual content.
            </p>
          </div>
        </div>
      </section>

      {/* Features Section */}
      <section className="w-full max-w-3xl py-10">
        <h2 className="text-2xl sm:text-3xl font-extrabold text-on-surface font-display text-center mb-2 tracking-tight">
          Everything you need from spoken content
        </h2>
        <p className="text-sm text-on-surface-variant text-center mb-10">
          Transcribe anything — then unlock deeper insights with SoundInked AI.
        </p>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {/* Accurate transcription */}
          <div className="bg-surface border border-outline/30 rounded-2xl px-6 py-6 flex flex-col gap-3">
            <div className="w-10 h-10 rounded-xl bg-red-500/10 flex items-center justify-center text-lg">🎙️</div>
            <h4 className="text-sm font-bold text-on-surface">Accurate transcription</h4>
            <p className="text-sm text-on-surface-variant leading-relaxed">
              Clean, readable text with punctuation — works on podcasts, lectures, interviews, voice notes, and more.
            </p>
            <div className="mt-auto pt-2">
              <span className="inline-block text-xs text-on-surface-variant bg-surface-container-high px-3 py-1 rounded-full">
                Avg. 97% accuracy across 40+ languages
              </span>
            </div>
          </div>

          {/* Export anywhere */}
          <div className="bg-surface border border-outline/30 rounded-2xl px-6 py-6 flex flex-col gap-3">
            <div className="w-10 h-10 rounded-xl bg-amber-500/10 flex items-center justify-center text-lg">📤</div>
            <h4 className="text-sm font-bold text-on-surface">Export anywhere</h4>
            <p className="text-sm text-on-surface-variant leading-relaxed">
              Download as PDF, TXT, or SRT — or copy directly into Notion, Docs, or wherever you work.
            </p>
            <div className="mt-auto pt-2">
              <span className="inline-block text-xs text-on-surface-variant bg-surface-container-high px-3 py-1 rounded-full">
                All formats included on paid plans
              </span>
            </div>
          </div>

          {/* AI summaries */}
          <div className="bg-surface border border-outline/30 rounded-2xl px-6 py-6 flex flex-col gap-3">
            <div className="w-10 h-10 rounded-xl bg-blue-500/10 flex items-center justify-center text-lg">✏️</div>
            <h4 className="text-sm font-bold text-on-surface">AI summaries</h4>
            <p className="text-sm text-on-surface-variant leading-relaxed">
              Instant key points, action items, and structured insights — generated on demand from your transcript.
            </p>
            <div className="mt-auto pt-2 flex flex-wrap gap-2">
              <span className="inline-block text-xs text-on-surface-variant bg-surface-container-high px-3 py-1 rounded-full">
                Great for meetings, interviews &amp; podcasts
              </span>
              <span className="inline-block text-xs font-semibold text-primary bg-primary-fixed px-3 py-1 rounded-full">
                ⚡ SoundInked AI
              </span>
            </div>
          </div>

          {/* Speaker detection */}
          <div className="bg-surface border border-outline/30 rounded-2xl px-6 py-6 flex flex-col gap-3">
            <div className="w-10 h-10 rounded-xl bg-green-500/10 flex items-center justify-center text-lg">👥</div>
            <h4 className="text-sm font-bold text-on-surface">Speaker detection</h4>
            <p className="text-sm text-on-surface-variant leading-relaxed">
              Identify and label speakers in your transcript — just tell SoundInked AI who the speakers are.
            </p>
            <div className="mt-auto pt-2 flex flex-wrap gap-2">
              <span className="inline-block text-xs text-on-surface-variant bg-surface-container-high px-3 py-1 rounded-full italic">
                "Label the host and guest in this podcast"
              </span>
              <span className="inline-block text-xs font-semibold text-primary bg-primary-fixed px-3 py-1 rounded-full">
                ⚡ SoundInked AI
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* Works For Section */}
      <section className="w-full max-w-3xl pb-10">
        <p className="text-xs font-semibold text-on-surface-variant uppercase tracking-widest mb-4">Works for</p>
        <div className="flex flex-wrap gap-2">
          {['Podcast episodes', 'Meeting recordings', 'YouTube videos', 'Lectures & courses', 'Voice memos', 'Interviews', 'Webinars'].map((tag) => (
            <span key={tag} className="px-4 py-1.5 text-sm text-on-surface-variant border border-outline/40 rounded-full bg-surface hover:border-primary/30 transition-colors">
              {tag}
            </span>
          ))}
        </div>
      </section>

      {/* Pricing Section — hidden for logged-in users */}
      {!user && <section className="w-full max-w-4xl py-12">
        <h2 className="text-2xl sm:text-3xl font-extrabold text-on-surface font-display text-center mb-2 tracking-tight">
          Simple pricing
        </h2>
        <p className="text-sm text-on-surface-variant text-center mb-10">
          1 credit = 1 hour of audio. No hidden fees.
        </p>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-5">
          {/* Free */}
          <div className="bg-surface border border-outline/30 rounded-2xl px-6 py-6 flex flex-col">
            <h4 className="text-sm font-bold text-on-surface mb-1">Free</h4>
            <div className="text-3xl font-extrabold text-on-surface tracking-tight">$0</div>
            <p className="text-xs text-on-surface-variant mt-0.5 mb-4">forever</p>
            <p className="text-xs text-primary font-semibold mb-5">5 credits / month</p>
            <div className="space-y-2.5 mb-6 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Transcription
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> TXT export
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> SoundInked AI
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Speaker labels
              </div>
            </div>
            <button
              onClick={() => navigate('/register')}
              className="w-full py-2.5 text-sm font-semibold text-on-surface border border-outline rounded-lg hover:bg-surface-container transition-colors"
            >
              Get started
            </button>
          </div>

          {/* Basic */}
          <div className="relative bg-surface border-2 border-primary rounded-2xl px-6 py-6 flex flex-col">
            <div className="absolute -top-3 left-1/2 -translate-x-1/2 bg-primary text-on-primary text-[10px] font-bold uppercase tracking-wider py-1 px-3 rounded-full whitespace-nowrap">
              Most popular
            </div>
            <h4 className="text-sm font-bold text-on-surface mb-1">Basic</h4>
            <div className="text-3xl font-extrabold text-on-surface tracking-tight">$4.99</div>
            <p className="text-xs text-on-surface-variant mt-0.5 mb-4">per month</p>
            <p className="text-xs text-primary font-semibold mb-5">100 credits / month</p>
            <div className="space-y-2.5 mb-6 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Transcription
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> All export formats
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> SoundInked AI
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Speaker labels
              </div>
            </div>
            <button
              onClick={() => navigate('/pricing')}
              className="w-full py-2.5 text-sm font-semibold text-on-primary bg-primary rounded-lg hover:brightness-110 transition-all"
            >
              Upgrade
            </button>
          </div>

          {/* Pro */}
          <div className="bg-surface border border-outline/30 rounded-2xl px-6 py-6 flex flex-col">
            <h4 className="text-sm font-bold text-on-surface mb-1">Pro</h4>
            <div className="text-3xl font-extrabold text-on-surface tracking-tight">$9.99</div>
            <p className="text-xs text-on-surface-variant mt-0.5 mb-4">per month</p>
            <p className="text-xs text-primary font-semibold mb-5">250 credits + priority</p>
            <div className="space-y-2.5 mb-6 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Everything in Basic
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Priority processing
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Studio AI unlock
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> API access
              </div>
            </div>
            <button
              onClick={() => navigate('/pricing')}
              className="w-full py-2.5 text-sm font-semibold text-on-surface border border-outline rounded-lg hover:bg-surface-container transition-colors"
            >
              Upgrade
            </button>
          </div>
        </div>
      </section>}

      {/* CTA Footer */}
      <section className="w-full max-w-4xl rounded-2xl bg-surface-container px-8 py-14 text-center mb-8">
        <h2 className="text-2xl sm:text-3xl font-extrabold text-on-surface font-display tracking-tight mb-3">
          Stop re-listening. Start working.
        </h2>
        <p className="text-sm text-on-surface-variant max-w-lg mx-auto leading-relaxed mb-8">
          Join thousands of researchers, consultants, and creators who've reclaimed hours every week.
        </p>
        <button
          onClick={() => navigate(user ? '/' : '/register')}
          className="px-8 py-3 text-sm font-semibold text-on-primary bg-primary rounded-lg hover:brightness-110 transition-all border border-primary/50"
        >
          Try free — no credit card needed
        </button>
      </section>
    </div>
  );
}
