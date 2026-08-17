import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { LogOut, FileText, User, Zap, MessageSquare } from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import { Logo } from './Logo';
import ReportProblemModal from '../ReportProblemModal';
import { useHasTranscripts } from '../../lib/firstRun';

export default function Navbar() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [showReport, setShowReport] = useState(false);
  const hasTranscripts = useHasTranscripts();

  const handleLogout = async () => {
    await logout();
    navigate('/');
  };

  return (
    <nav className="fixed top-0 left-0 right-0 h-16 bg-surface/80 backdrop-blur-md border-b border-outline/50 z-50 flex items-center justify-center px-6">
      <div className="w-full max-w-[1200px] flex items-center justify-between">
        
        <Logo hideTextOnMobile={true} className="shrink-0" />

        {/* User / Auth Controls */}
        <div className="flex items-center gap-4">
          {user ? (
            <>
              <div className="flex items-center gap-2 sm:gap-4">
                <Link to="/transcripts" title="Transcripts" className="text-on-surface-variant hover:text-primary transition-colors flex items-center justify-center p-1.5 sm:p-0 rounded-full hover:bg-surface-container sm:hover:bg-transparent group">
                  <span className="hidden sm:inline text-sm font-semibold text-on-surface group-hover:text-primary transition-colors">Transcripts</span>
                  <FileText className="sm:hidden w-5 h-5" />
                </Link>
                <Link to="/profile" title="Profile" className="text-on-surface-variant hover:text-primary transition-colors flex items-center justify-center p-1.5 sm:p-0 rounded-full hover:bg-surface-container sm:hover:bg-transparent group">
                  <span className="hidden sm:inline text-sm font-semibold text-on-surface group-hover:text-primary transition-colors">Profile</span>
                  <User className="sm:hidden w-5 h-5" />
                </Link>
                <button type="button" onClick={() => setShowReport(true)} title="Feedback & support" className="text-on-surface-variant hover:text-primary transition-colors flex items-center justify-center gap-1.5 p-1.5 sm:p-0 rounded-full hover:bg-surface-container sm:hover:bg-transparent group">
                  <span className="hidden sm:inline text-sm font-semibold text-on-surface group-hover:text-primary transition-colors">Feedback</span>
                  <MessageSquare className="sm:hidden w-5 h-5" />
                </button>
                <div className="h-4 w-px bg-outline mx-1 hidden sm:block"></div>
              </div>
              
              <Link to="/pricing" title="Credits Balance" className="relative group flex items-center gap-1.5 px-3 py-1.5 bg-primary/10 text-primary hover:bg-primary/20 hover:shadow-glow transition-all rounded-full font-bold text-sm shrink-0">
                <Zap size={14} className="fill-current" />
                <span>{((user.free_credits ?? 0) + (user.sub_credits ?? 0) + (user.addon_credits ?? 0) + (user.trial_credits ?? 0))} credits</span>
                {/* Hover breakdown tooltip */}
                <div className="pointer-events-none absolute top-full mt-2 right-0 w-48 bg-surface border border-outline rounded-xl shadow-ambient p-3 opacity-0 group-hover:opacity-100 transition-opacity z-50 text-xs font-medium text-on-surface-variant">
                  <div className="flex justify-between mb-1"><span>🟢 Daily free</span><span className="text-on-surface">{user.free_credits ?? 0}</span></div>
                  {(user.trial_credits ?? 0) > 0 && (
                    <div className="flex justify-between mb-1"><span>✨ Trial</span><span className="text-on-surface">{user.trial_credits ?? 0}</span></div>
                  )}
                  <div className="flex justify-between mb-1"><span>🔵 Plan (monthly)</span><span className="text-on-surface">{user.sub_credits ?? 0}</span></div>
                  <div className="flex justify-between"><span>⭐ Add-on (never expire)</span><span className="text-on-surface">{user.addon_credits ?? 0}</span></div>
                </div>
              </Link>
              
              <div className="flex items-center gap-2 sm:gap-3 ml-2">
                <div className="hidden md:block">
                  <div data-testid="header-greeting" className="text-sm font-semibold text-on-surface leading-tight">{hasTranscripts ? 'Welcome back' : 'Welcome'}</div>
                  <div className="text-xs text-on-surface-variant max-w-[150px] truncate">{user.full_name || user.email}</div>
                </div>
                <button 
                  onClick={handleLogout}
                  className="p-1.5 sm:p-2 rounded-full border border-outline text-on-surface-variant hover:text-error hover:border-error hover:bg-red-bg transition-colors"
                  title="Sign out"
                >
                  <LogOut size={16} />
                </button>
              </div>
            </>
          ) : (
            <>
              {/* Until 2026-08-18 a signed-out visitor saw exactly one control
                  here — "Login" — and no way to reach any page explaining the
                  product. /how-it-works, /pricing and /help existed but were
                  reachable only from the footer, which is the last thing a
                  first-time visitor reads and the weakest signal to a crawler.
                  Hidden below sm: the bar is tight on phones and the footer
                  still carries all three. */}
              <div className="hidden sm:flex items-center gap-5 mr-1">
                <Link to="/how-it-works" className="text-sm font-semibold text-on-surface hover:text-primary transition-colors">
                  How it works
                </Link>
                <Link to="/pricing" className="text-sm font-semibold text-on-surface hover:text-primary transition-colors">
                  Pricing
                </Link>
                <Link to="/help" className="text-sm font-semibold text-on-surface hover:text-primary transition-colors">
                  Help
                </Link>
              </div>
              <Link
                to="/signin"
                className="flex items-center justify-center shrink-0 px-4 sm:px-5 py-2 text-sm font-semibold text-on-primary bg-primary border-none rounded-full shadow-ambient hover:brightness-105 transition-all"
              >
                Login
              </Link>
            </>
          )}
        </div>
      </div>
      {showReport && <ReportProblemModal onClose={() => setShowReport(false)} />}
    </nav>
  );
}
