import { useState, useEffect } from 'react';
import { Activity, UploadCloud, Server, Cpu, Check, Lock, Sparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { FREE_TIER } from '../../lib/plans';

const processingStates = [
  { text: 'Uploading your file...', step: 'UPLOADING', progress: '15%' },
  { text: 'Downloading audio...', step: 'DOWNLOADING', progress: '30%' },
  { text: 'Analyzing your audio...', step: 'ANALYZING', progress: '55%' },
  { text: 'Finalizing transcript...', step: 'FINALIZING', progress: '75%' },
  { text: 'Saving your transcript...', step: 'SAVING', progress: '90%' },
  { text: 'Transcript ready!', step: 'DONE', progress: '100%' },
];

const steps = ['UPLOADED', 'ANALYZING', 'FINALIZING', 'SAVING', 'DONE'];

export default function ProcessingFeature() {
  const [currentIndex, setCurrentIndex] = useState(0);
  const navigate = useNavigate();
  const { user } = useAuth();

  useEffect(() => {
    const interval = setInterval(() => {
      setCurrentIndex((prev) => (prev + 1) % processingStates.length);
    }, 2500);
    return () => clearInterval(interval);
  }, []);

  const currentState = processingStates[currentIndex];

  return (
    <section className="relative w-full max-w-5xl pt-6 pb-12 lg:py-20 flex flex-col lg:flex-row gap-16 items-start text-left mx-auto">
      {/* Background Glow */}
      <div className="absolute top-0 left-1/4 w-[500px] h-[500px] bg-primary/10 rounded-full blur-[100px] pointer-events-none -z-10"></div>

      {/* Left Column */}
      <div className="flex-1 flex flex-col items-start z-10">
        <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-primary/10 text-primary text-sm font-semibold mb-6">
          <div className="w-2 h-2 rounded-full bg-primary animate-pulse"></div>
          SoundInked AI
        </div>
        
        {/* h1, not h2: this renders only on Home (checked 2026-08-18), and the
            homepage had NO h1 at all — the hero headline was marked up as a
            subheading, leaving the site's most important page with no top-level
            heading for search engines or screen readers to anchor on. */}
        <h1 className="text-4xl sm:text-5xl font-extrabold text-on-surface tracking-tight mb-6 leading-tight font-display">
          Turn audio into <span className="text-primary">decisions.</span><br />Instantly.
        </h1>
        
        {/* Named the second half on 2026-08-18. The old copy sold transcription
            only, so the assistant — the widget, the Facebook Page replies, the
            booking — was invisible to anyone who never scrolled, which is most
            people. Half the product was a secret. */}
        <p className="text-lg text-on-surface-variant leading-relaxed mb-6 max-w-lg">
          Turn any recording into summaries and action items in seconds — then put an AI assistant
          on your website and Facebook Page that answers customers for you.
        </p>

        <div className="flex flex-wrap gap-4 items-center mb-4">
          <button
            onClick={() => navigate(user ? '/' : '/signup')}
            className="px-6 py-3 bg-primary text-on-primary rounded-xl font-bold shadow-glow hover:brightness-105 transition-all"
          >
            Start for free
          </button>
          {/* Pointed nowhere until 2026-08-18 — a styled <button> with no handler. */}
          <button
            onClick={() => navigate('/how-it-works')}
            className="px-6 py-3 border-2 border-outline text-on-surface hover:border-primary hover:text-primary rounded-xl font-bold transition-colors"
          >
            See how it works
          </button>
        </div>
        
        {/* This said "5 free credits daily" — hardcoded, and wrong since the free
            tier moved to 20. The homepage was understating
            its own best offer by four times. Rendered from lib/plans.ts now, and
            in minutes as well as credits: "20 credits" means nothing to someone
            who has never used the product, "an hour of audio" does. */}
        <p className="text-sm text-on-surface-variant mb-12">
          No credit card required. {FREE_TIER.dailyCredits} free credits every day —
          about {FREE_TIER.dailyFileMinutes} minutes of audio, renewed daily.
        </p>

        {/* Powered-by strip — infrastructure/vendors, not customer endorsements */}
        <div className="w-full border-t border-outline/30 pt-8">
          <p className="text-[11px] font-bold text-on-surface-variant uppercase tracking-widest mb-5">
            Powered by
          </p>
          <div className="flex flex-wrap items-center gap-8 opacity-60 grayscale hover:grayscale-0 transition-all duration-500">
            {/* AWS — EC2 hosts the API and workers */}
            <div className="flex items-center gap-2 font-bold text-lg font-display">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" xmlns="http://www.w3.org/2000/svg"><path d="M3 15c4 2.5 14 2.5 18 0"/><path d="M5 18.5c3.5 1.8 10.5 1.8 14 0"/></svg>
              <span>AWS</span>
            </div>
            {/* Dodo Payments — billing */}
            <div className="flex items-center gap-1.5 font-bold text-lg font-display tracking-tighter">
              <span className="text-xl">Dodo</span> Payments
            </div>
            {/* Supabase — Postgres + auth */}
            <div className="flex items-center gap-2 font-bold text-lg font-display">
              <div className="w-5 h-5 rounded-full bg-current"></div>
              <span>Supabase</span>
            </div>
          </div>
        </div>
      </div>

      {/* Right Column: Interactive UI */}
      <div className="flex-1 w-full max-w-md lg:max-w-none flex flex-col gap-4">
        {/* Main Processing Card */}
        <div className="hidden md:block bg-surface-container-low border border-outline/40 rounded-2xl p-6 shadow-ambient transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30">
          <div className="flex flex-col items-center mb-6">
            <div className="w-12 h-12 bg-primary/10 rounded-full flex items-center justify-center text-primary mb-3">
              <Activity size={24} />
            </div>
            <div className="text-xs text-on-surface-variant font-medium tracking-wide">podcast-ep12.mp3</div>
            <div className="text-lg font-bold text-on-surface mt-1 transition-all">{currentState.text}</div>
          </div>

          <div className="w-full mb-6">
            <div className="flex justify-between items-end mb-2">
              <div className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest">
                STEP: {currentState.step}
              </div>
              <div className="text-xs font-bold text-primary">{currentState.progress}</div>
            </div>
            <div className="w-full h-1.5 bg-surface-container-high rounded-full overflow-hidden">
              <div 
                className="h-full bg-primary rounded-full transition-all duration-500 ease-in-out" 
                style={{ width: currentState.progress }}
              ></div>
            </div>
          </div>

          {/* Progress Steps Row */}
          <div className="flex justify-between items-center px-2 mb-6 relative">
            <div className="absolute left-6 right-6 top-1/2 -translate-y-1/2 h-px bg-outline/50 z-0"></div>
            {steps.map((step, idx) => {
              const isActive = idx <= currentIndex;
              return (
                <div key={step} className="flex flex-col items-center gap-2 relative z-10">
                  <div className={`w-10 h-10 rounded-xl flex items-center justify-center transition-colors duration-300 ${
                    isActive ? 'bg-primary text-on-primary shadow-glow' : 'bg-surface border border-outline text-on-surface-variant'
                  }`}>
                    {idx === 0 ? <UploadCloud size={18} /> : 
                     idx === 1 ? <Cpu size={18} /> : 
                     idx === 2 ? <Server size={18} /> : 
                     idx === 3 ? <Check size={18} /> : 
                     <Activity size={18} />}
                  </div>
                  <div className={`text-[9px] font-bold tracking-widest uppercase ${isActive ? 'text-primary' : 'text-on-surface-variant/60'}`}>
                    {step}
                  </div>
                </div>
              );
            })}
          </div>

          <div className="flex items-center justify-center gap-3 text-xs font-semibold text-on-surface-variant border-t border-outline/30 pt-4">
            <span className="flex items-center gap-1 text-primary"><UploadCloud size={14}/> Upload</span>
            <span>•</span>
            <span className="flex items-center gap-1">SoundInked Transcript</span>
            <span>•</span>
            <span className="flex items-center gap-1">AI</span>
            <span>•</span>
            <span className="flex items-center gap-1">Save</span>
          </div>
        </div>

        {/* Info Cards Row */}
        <div className="flex flex-col sm:flex-row gap-4">
          <div className="flex-1 bg-surface border border-outline/30 rounded-2xl p-5 flex flex-col items-start shadow-sm transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30">
            <div className="w-8 h-8 rounded-lg bg-surface-container flex items-center justify-center text-primary mb-3">
              <Lock size={16} />
            </div>
            <h4 className="text-sm font-bold text-on-surface mb-1">Secure isolation</h4>
            <p className="text-xs text-on-surface-variant leading-relaxed">Processed in an encrypted environment and purged after export</p>
          </div>
          <div className="flex-1 bg-surface border border-outline/30 rounded-2xl p-5 flex flex-col items-start shadow-sm transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30">
            <div className="w-8 h-8 rounded-lg bg-surface-container flex items-center justify-center text-primary mb-3">
              <Sparkles size={16} />
            </div>
            <h4 className="text-sm font-bold text-on-surface mb-1">Neural engine</h4>
            <p className="text-xs text-on-surface-variant leading-relaxed">High-fidelity models trained for clarity and accuracy</p>
          </div>
        </div>

        {/* AI Results Card */}
        <div className="bg-surface-container-low border border-outline/40 rounded-2xl p-6 shadow-ambient transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30">
          <div className="flex justify-between items-center mb-4">
            <div className="flex items-center gap-2">
              <div className="w-6 h-6 rounded bg-surface border border-outline flex items-center justify-center text-primary">
                <Sparkles size={12} />
              </div>
              <span className="text-sm font-bold text-on-surface">SoundInked AI</span>
            </div>
            <span className="px-2 py-0.5 rounded-full bg-primary-fixed text-primary text-[10px] font-bold tracking-wider uppercase">
              on demand
            </span>
          </div>
          <div className="space-y-3">
            <div className="flex gap-2">
              <Check size={16} className="text-primary shrink-0 mt-0.5" />
              <p className="text-sm text-on-surface-variant leading-relaxed">SaaS businesses generate recurring, scalable revenue</p>
            </div>
            <div className="flex gap-2">
              <Check size={16} className="text-primary shrink-0 mt-0.5" />
              <p className="text-sm text-on-surface-variant leading-relaxed">Companies sell for 10-50x annual revenue</p>
            </div>
            <div className="flex gap-2">
              <Check size={16} className="text-primary shrink-0 mt-0.5" />
              <p className="text-sm text-on-surface-variant leading-relaxed">Vibe coding has lowered the barrier to entry</p>
            </div>
          </div>
        </div>

      </div>
    </section>
  );
}
