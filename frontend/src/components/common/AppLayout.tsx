import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { FileText, User, Zap, LogOut, Radio, Code2, Brain, Languages, AudioLines, MoreHorizontal, HelpCircle, Lock } from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import { planGate } from '../../lib/plans';
import NotificationBell from '../NotificationBell';
import { Logo } from './Logo';
import PwaInstallBadge from './PwaInstallBadge';
import { useHasTranscripts } from '../../lib/firstRun';
import { monthlyCredits } from '../../lib/plans';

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

  // One shape for both the sidebar and the mobile "More" sheet — they share an
  // array, so helpItem must carry the optional gate or the union drops it.
  type NavItem = { name: string; path: string; icon: React.ReactNode; gate?: string };

  const navItems: NavItem[] = [
    { name: 'Transcripts', path: '/transcripts', icon: <FileText size={18} /> },
    { name: 'Live Transcript', path: '/live', icon: <Radio size={18} />, gate: 'live_transcription' },
    { name: 'AI Assistant', path: '/assistant', icon: <Brain size={18} />, gate: 'live_coach' },
    { name: 'TTS Translator', path: '/tts-translator', icon: <Languages size={18} />, gate: 'tts_translator' },
    { name: 'Voice/Chat AI', path: '/voice-agent', icon: <AudioLines size={18} />, gate: 'voice_agent' },
    { name: 'Integration', path: '/developer', icon: <Code2 size={18} />, gate: 'api_access' },
    { name: 'Profile', path: '/profile', icon: <User size={18} /> },
  ];

  // A padlock in the NAV, not just on the page. Without it a free user clicks
  // into Voice AI expecting to use it and only then meets the upgrade wall —
  // the lock has to set the expectation before the click, not after.
  // Locked items stay CLICKABLE on purpose: the destination page explains what
  // the plan unlocks, which is where someone deciding to upgrade needs to land.
  const isLocked = (gate?: string) =>
    Boolean(gate) && user?.access_summary?.[gate as string] === false;

  // Secondary — not a tool, so it sits below the nav rather than in it. Still
  // surfaced on mobile via the "More" sheet (see moreItems below).
  const helpItem: NavItem = { name: 'Help & guides', path: '/help', icon: <HelpCircle size={18} /> };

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

  const fmt = (n: number) => n.toLocaleString();

  // The plan pool gets a real "X of Y" bar (only subscribers have a monthly
  // cap); the other pools are listed with a one-line note on what each is for —
  // that's what the old ring failed to convey.
  const tier = user?.subscription_tier || 'free';
  const planCap = monthlyCredits(tier);
  const planPct = planCap > 0 ? Math.min(100, (subCredits / planCap) * 100) : 0;
  const otherPools = [
    { key: 'daily', label: 'Daily', amount: freeCredits, note: 'File & URL · resets noon UTC' },
    { key: 'trial', label: 'Trial', amount: trialCredits, note: 'Ends with your free trial' },
    { key: 'addon', label: 'Add-on', amount: addonCredits, note: 'Never expires' },
  ].filter((p) => p.amount > 0);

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
                title={isLocked(item.gate) ? `${item.name} — ${planGate(item.gate as string, user?.subscription_tier).badge}` : undefined}
                aria-label={isLocked(item.gate) ? `${item.name} — ${planGate(item.gate as string, user?.subscription_tier).badge}` : undefined}
                className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-semibold transition-colors ${
                  isActive
                    ? 'bg-primary/10 text-primary'
                    : isLocked(item.gate)
                      ? 'text-on-surface-variant/55 hover:bg-surface hover:text-on-surface-variant'
                      : 'text-on-surface-variant hover:bg-surface hover:text-on-surface'
                }`}
              >
                {item.icon}
                <span className="flex-1">{item.name}</span>
                {isLocked(item.gate) && (
                  <Lock size={13} className="shrink-0 opacity-60" aria-hidden />
                )}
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

        {/* Credits Widget — information-first: a clear total, a real plan bar,
            and each pool labelled with what it's for and when it resets. */}
        <div className="p-4 mx-4 mb-4 bg-surface border border-outline/40 rounded-2xl shadow-ambient">
          <div className="flex items-center justify-between mb-3">
            <span className="text-[11px] font-bold text-on-surface-variant uppercase tracking-widest">Credits</span>
            <span className="text-[10px] font-bold bg-primary/10 text-primary px-2 py-0.5 rounded-full border border-primary/20">
              {getPlanBadge()}
            </span>
          </div>

          <div className="flex items-baseline gap-1.5 mb-4">
            <span className="text-[26px] font-extrabold text-on-surface tabular-nums leading-none">{fmt(totalCredits)}</span>
            <span className="text-[12px] text-on-surface-variant font-medium">available</span>
          </div>

          {/* Plan pool: the one true "X of Y" ratio, with a bar. */}
          {planCap > 0 && (
            <div className="mb-3">
              <div className="flex items-baseline justify-between text-[12px] mb-1">
                <span className="text-on-surface-variant">Plan</span>
                <span className="font-semibold text-on-surface tabular-nums">
                  {fmt(subCredits)}<span className="text-on-surface-variant font-normal"> / {fmt(planCap)}</span>
                </span>
              </div>
              <div className="h-1.5 rounded-full bg-surface-container-high overflow-hidden">
                <div className="h-full bg-primary rounded-full transition-[width] duration-700 ease-out" style={{ width: `${planPct}%` }} />
              </div>
              <p className="text-[10px] text-on-surface-variant/70 mt-1">Resets to full at renewal</p>
            </div>
          )}

          {/* Other pools, only when present. */}
          {otherPools.length > 0 && (
            <div className="flex flex-col gap-2 mb-4">
              {otherPools.map((p) => (
                <div key={p.key} className="flex items-baseline justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-[12px] text-on-surface leading-tight">{p.label}</div>
                    <div className="text-[10px] text-on-surface-variant/70 leading-tight">{p.note}</div>
                  </div>
                  <span className="text-[13px] font-semibold text-on-surface tabular-nums shrink-0">{fmt(p.amount)}</span>
                </div>
              ))}
            </div>
          )}

          {totalCredits === 0 && (
            <p className="text-[12px] text-on-surface-variant mb-4">You're out of credits.</p>
          )}

          <button
            onClick={() => navigate('/pricing')}
            className="w-full py-2.5 bg-primary text-on-primary text-[13px] font-bold rounded-xl hover:bg-primary/90 transition-colors"
          >
            {tier === 'free' ? 'Upgrade plan' : 'Buy credits'}
          </button>
          {/* The credit model is the single biggest source of confusion, so
              link straight to the section that explains it. */}
          <Link
            to="/help#credits"
            className="block text-center mt-2 text-[11px] font-medium text-on-surface-variant hover:text-primary transition-colors"
          >
            How credits work
          </Link>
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
                <span>{fmt(totalCredits)} credits</span>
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
                        aria-label={isLocked(item.gate) ? `${item.name} — ${planGate(item.gate as string, user?.subscription_tier).badge}` : undefined}
                        className={`relative flex flex-col items-center justify-center gap-1.5 rounded-xl py-3 px-1 transition-colors ${
                          isActive
                            ? 'bg-primary/10 text-primary'
                            : isLocked(item.gate)
                              ? 'text-on-surface-variant/55 hover:bg-surface-container-high'
                              : 'text-on-surface-variant hover:bg-surface-container-high'
                        }`}
                      >
                        {isLocked(item.gate) && (
                          <Lock size={11} className="absolute top-1.5 right-1.5 opacity-60" aria-hidden />
                        )}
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
