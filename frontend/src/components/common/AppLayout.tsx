import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { FileText, User, Zap, LogOut, Radio, Code2, Brain, Languages, AudioLines, MoreHorizontal, HelpCircle } from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import NotificationBell from '../NotificationBell';
import { Logo } from './Logo';
import PwaInstallBadge from './PwaInstallBadge';
import { useHasTranscripts } from '../../lib/firstRun';
import { monthlyCredits, FREE_TIER } from '../../lib/plans';

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const hasTranscripts = useHasTranscripts();

  // Mobile "More" overflow popover — surfaces nav destinations that don't fit
  // in the 3-slot bottom bar. Closes automatically on route change.
  const [moreOpen, setMoreOpen] = useState(false);
  useEffect(() => { setMoreOpen(false); }, [location.pathname]);

  const handleLogout = async () => {
    await logout();
    navigate('/');
  };

  const navItems = [
    { name: 'Transcripts', path: '/transcripts', icon: <FileText size={18} /> },
    { name: 'Live Transcript', path: '/live', icon: <Radio size={18} /> },
    { name: 'AI Assistant', path: '/assistant', icon: <Brain size={18} /> },
    { name: 'TTS Translator', path: '/tts-translator', icon: <Languages size={18} /> },
    { name: 'Voice AI', path: '/voice-agent', icon: <AudioLines size={18} /> },
    { name: 'Integration', path: '/developer', icon: <Code2 size={18} /> },
    { name: 'Profile', path: '/profile', icon: <User size={18} /> },
  ];

  // Secondary — not a tool, so it sits below the nav rather than in it. Still
  // surfaced on mobile via the "More" sheet (see moreItems below).
  const helpItem = { name: 'Help & guides', path: '/help', icon: <HelpCircle size={18} /> };

  const getPlanBadge = () => {
    if (user?.subscription_tier === 'pro') return '★ PRO';
    if (user?.subscription_tier === 'creator') return '✦ CREATOR';
    if (user?.subscription_tier === 'starter') return '✦ STARTER';
    if (user?.subscription_tier === 'free' && user?.trial_ends_at) {
      const trialEnd = new Date(user.trial_ends_at);
      if (trialEnd > new Date()) return '✦ TRIAL';
    }
    return 'FREE';
  };

  const freeCredits = user?.free_credits ?? 0;
  const subCredits = user?.sub_credits ?? 0;
  const addonCredits = user?.addon_credits ?? 0;
  const trialCredits = user?.trial_credits ?? 0;
  const totalCredits = freeCredits + subCredits + addonCredits + trialCredits;

  const activeCreditsBreakdown = totalCredits > 0 ? (
    <>
      {freeCredits > 0 && <div>{freeCredits} Daily credit{freeCredits !== 1 ? 's' : ''}</div>}
      {trialCredits > 0 && <div>{trialCredits} Trial credit{trialCredits !== 1 ? 's' : ''}</div>}
      {subCredits > 0 && <div>{subCredits} Plan credit{subCredits !== 1 ? 's' : ''}</div>}
      {addonCredits > 0 && <div>{addonCredits} Add-on credit{addonCredits !== 1 ? 's' : ''}</div>}
    </>
  ) : (
    <div>0 credits</div>
  );

  /** Nominal plan caps for "X of Y" copy — only when balance is within the daily/plan allowance. */
  const capacity = (() => {
    const tier = user?.subscription_tier || 'free';
    const cap = monthlyCredits(tier) || FREE_TIER.dailyCredits;
    return Math.max(totalCredits, cap);
  })();

  const progressPct = Math.min(
    100,
    capacity > 0
      ? (totalCredits / capacity) * 100
      : 0
  );

  return (
    <div className="flex h-screen bg-background text-on-surface overflow-hidden">
      {/* Sidebar - Desktop Only */}
      <aside className="hidden md:flex w-64 bg-surface-container-low border-r border-outline/30 flex-col shrink-0">
        <div className="p-6">
          <Logo linkTo="/transcripts" />
        </div>

        <nav className="flex-1 px-4 py-4 flex flex-col gap-1">
          {navItems.map((item) => {
            const isActive = location.pathname === item.path;
            return (
              <Link
                key={item.path}
                to={item.path}
                className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-semibold transition-colors ${
                  isActive 
                    ? 'bg-primary/10 text-primary' 
                    : 'text-on-surface-variant hover:bg-surface hover:text-on-surface'
                }`}
              >
                {item.icon}
                {item.name}
              </Link>
            );
          })}

          {/* Help sits under a divider — it's support, not one of the tools. */}
          <div className="mt-2 pt-2 border-t border-outline/30">
            <Link
              to={helpItem.path}
              className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-semibold transition-colors ${
                location.pathname === helpItem.path
                  ? 'bg-primary/10 text-primary'
                  : 'text-on-surface-variant hover:bg-surface hover:text-on-surface'
              }`}
            >
              {helpItem.icon}
              {helpItem.name}
            </Link>
          </div>
        </nav>

        {/* Credits Widget */}
        <div className="p-5 mx-4 mb-4 bg-white border border-outline/30 rounded-2xl flex flex-col items-center gap-4 shadow-[0_4px_20px_rgba(0,0,0,0.04)] relative overflow-hidden group">
          {/* Subtle background glow */}
          <div className="absolute -top-10 -right-10 w-32 h-32 bg-primary/5 rounded-full blur-2xl group-hover:bg-primary/10 transition-colors duration-500"></div>
          
          <div className="w-full flex justify-between items-center relative z-10">
            <span className="text-[11px] font-bold text-on-surface-variant uppercase tracking-widest">Credits</span>
            <span className="text-[10px] font-bold bg-primary/10 text-primary px-2.5 py-0.5 rounded-full flex items-center gap-1 shadow-sm border border-primary/20">
              {getPlanBadge()}
            </span>
          </div>
          
          {/* Techy Circular Progress */}
          <div className="relative w-24 h-24 my-1 flex items-center justify-center z-10 group-hover:scale-105 transition-transform duration-500">
            {/* Background ring */}
            <svg className="absolute inset-0 w-full h-full transform -rotate-90" viewBox="0 0 100 100">
              <circle className="text-outline/30 stroke-current" strokeWidth="8" cx="50" cy="50" r="40" fill="transparent"></circle>
              {/* Foreground progress ring */}
              <circle 
                className="text-primary stroke-current transition-all duration-1000 ease-out" 
                strokeWidth="8" 
                strokeLinecap="round" 
                cx="50" 
                cy="50" 
                r="40" 
                fill="transparent" 
                strokeDasharray="251.2" 
                strokeDashoffset={251.2 - (251.2 * progressPct) / 100}
                style={{ filter: 'drop-shadow(0px 2px 4px rgba(90, 85, 209, 0.3))' }}
              ></circle>
            </svg>
            <div className="absolute inset-2 rounded-full shadow-[inset_0_0_15px_rgba(90,85,209,0.05)] bg-gradient-to-br from-white to-primary/5"></div>
            <span className="text-3xl font-extrabold text-primary relative z-10 drop-shadow-sm">
              {totalCredits}
            </span>
          </div>

          <div className="text-center relative z-10 w-full">
            <div className="text-[12px] text-on-surface-variant font-medium flex flex-col gap-0.5">
              {activeCreditsBreakdown}
            </div>
            
            <button 
              onClick={() => navigate('/pricing')}
              className="w-full mt-4 py-2.5 bg-gradient-to-r from-primary to-[#6366f1] hover:from-[#4f46e5] hover:to-[#4f46e5] text-white text-[13px] font-bold rounded-xl shadow-md hover:shadow-lg hover:shadow-primary/25 hover:-translate-y-0.5 transition-all duration-300"
            >
              {user?.subscription_tier === 'free' ? 'Upgrade plan' : 'Buy credits'}
            </button>
            {/* The credit model is the single biggest source of confusion, so
                link straight to the section that explains it. */}
            <Link
              to="/help#credits"
              className="block mt-2 text-[11px] font-medium text-on-surface-variant hover:text-primary transition-colors"
            >
              How credits work
            </Link>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0 pb-16 md:pb-0">
        {/* Top Header */}
        <header className="h-16 border-b border-outline/30 bg-background flex items-center justify-between md:justify-end px-4 md:px-8 shrink-0">
          
          {/* Mobile Logo */}
          <div className="flex md:hidden items-center gap-2">
            <Logo linkTo="/transcripts" />
          </div>

          <div className="flex items-center gap-2 md:gap-4 shrink-0">
            {/* PWA install / installed badge. Sits to the LEFT of the
                credits pill. Uses PwaContext (beforeinstallprompt) for
                detection — hidden on browsers that don't support install. */}
            <PwaInstallBadge />

            <div className="relative group/credits">
              <Link to="/pricing" className="flex items-center gap-1.5 px-3 py-1.5 bg-surface-container-low border border-outline/50 text-on-surface hover:border-primary/50 transition-all rounded-full text-xs font-bold shadow-sm whitespace-nowrap">
                <Zap size={12} className="text-primary fill-primary shrink-0" />
                <span>{totalCredits} credits</span>
              </Link>
              <div className="absolute top-full right-0 mt-2 w-max p-3 bg-white border border-outline/30 rounded-xl shadow-[0_4px_20px_rgba(0,0,0,0.08)] opacity-0 invisible group-hover/credits:opacity-100 group-hover/credits:visible transition-all z-50 flex flex-col gap-1 text-[13px] font-medium text-on-surface-variant pointer-events-none">
                {activeCreditsBreakdown}
              </div>
            </div>

            <NotificationBell />
            
            <div className="flex items-center gap-2 md:gap-3 ml-1 md:ml-2 border-l border-outline/30 pl-3 md:pl-4">
              <div className="hidden md:flex flex-col">
                <span data-testid="header-greeting" className="text-[13px] font-bold text-on-surface leading-tight">{hasTranscripts ? 'Welcome back' : 'Welcome'}</span>
                <span className="text-[13px] text-on-surface-variant leading-tight truncate max-w-[150px]">
                  {user?.full_name || user?.email?.split('@')[0] || 'User'}
                </span>
              </div>
              <button 
                onClick={handleLogout}
                className="w-9 h-9 md:w-10 md:h-10 shrink-0 rounded-full border border-outline/60 flex items-center justify-center text-on-surface-variant hover:text-error hover:border-error/50 hover:bg-error/10 transition-colors"
                title="Sign out"
              >
                <LogOut size={16} className="ml-0.5" />
              </button>
            </div>
          </div>
        </header>

        {/* Page Content */}
        <main className="flex-1 overflow-y-auto">
          {children}
        </main>
      </div>

      {/* Mobile "More" popover — grid of the destinations that don't fit in the
          bottom bar. Rendered above the bar; backdrop dismisses on outside tap. */}
      {moreOpen && (() => {
        // Everything except the two always-visible bottom-bar tabs (Files, Live).
        const moreItems = [
          ...navItems.filter((i) => i.path !== '/transcripts' && i.path !== '/live'),
          helpItem,
        ];
        return (
          <div className="md:hidden">
            {/* Backdrop (idiom mirrors ReportProblemModal) */}
            <div
              className="fixed inset-0 z-[55] bg-black/40"
              onClick={() => setMoreOpen(false)}
            />
            <div className="fixed bottom-16 left-0 right-0 z-[60] p-3">
              <div className="mx-auto max-w-sm rounded-2xl bg-surface-container border border-outline/20 shadow-xl p-3">
                <div className="grid grid-cols-3 gap-2">
                  {moreItems.map((item) => {
                    const isActive = location.pathname === item.path;
                    return (
                      <Link
                        key={item.path}
                        to={item.path}
                        onClick={() => setMoreOpen(false)}
                        className={`flex flex-col items-center justify-center gap-1.5 rounded-xl py-3 px-1 transition-colors ${
                          isActive
                            ? 'bg-primary/10 text-primary'
                            : 'text-on-surface-variant hover:bg-surface-container-high'
                        }`}
                      >
                        {item.icon}
                        <span className="text-[11px] font-semibold text-center leading-tight">{item.name}</span>
                      </Link>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>
        );
      })()}

      {/* Mobile Bottom Tab Bar */}
      <div className="md:hidden fixed bottom-0 left-0 right-0 h-16 bg-surface border-t border-outline/30 flex items-center justify-around px-2 z-50">
        <Link to="/transcripts" className={`flex flex-col items-center gap-1 p-2 ${location.pathname === '/transcripts' ? 'text-primary' : 'text-on-surface-variant'}`}>
          <FileText size={20} />
          <span className="text-[10px] font-semibold">Files</span>
        </Link>
        <Link to="/live" className={`flex flex-col items-center gap-1 p-2 ${location.pathname === '/live' ? 'text-primary' : 'text-on-surface-variant'}`}>
          <Radio size={20} />
          <span className="text-[10px] font-semibold">Live</span>
        </Link>
        <button
          type="button"
          onClick={() => setMoreOpen((v) => !v)}
          aria-label="More services"
          className={`flex flex-col items-center gap-1 p-2 ${
            moreOpen || ['/assistant', '/tts-translator', '/voice-agent', '/developer', '/profile', '/help'].includes(location.pathname)
              ? 'text-primary'
              : 'text-on-surface-variant'
          }`}
        >
          <MoreHorizontal size={20} />
          <span className="text-[10px] font-semibold">More</span>
        </button>
      </div>
    </div>
  );
}
