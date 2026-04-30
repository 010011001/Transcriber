import React from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { FileText, User, Zap, LogOut } from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import { Logo } from './Logo';

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate('/');
  };

  const navItems = [
    { name: 'Transcripts', path: '/transcripts', icon: <FileText size={18} /> },
    { name: 'Profile', path: '/profile', icon: <User size={18} /> },
  ];

  const getPlanBadge = () => {
    if (user?.subscription_tier === 'pro') return '★ PRO';
    if (user?.subscription_tier === 'basic') return '✦ BASIC';
    if (user?.subscription_tier === 'free' && user?.trial_ends_at) {
      const trialEnd = new Date(user.trial_ends_at);
      if (trialEnd > new Date()) return '✦ TRIAL';
    }
    return 'FREE';
  };

  const totalCredits = (user?.free_credits ?? 0) + (user?.basic_credits ?? 0) + (user?.pro_credits ?? 0);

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
        </nav>

        {/* Credits Widget */}
        <div className="p-4 mx-4 mb-4 bg-white rounded-xl flex flex-col gap-3 shadow-md">
          <div className="flex justify-between items-center">
            <span className="text-[11px] font-bold text-primary uppercase tracking-widest">Credits</span>
            <span className="text-[10px] font-bold bg-primary/15 text-primary px-2 py-0.5 rounded-full flex items-center gap-1">{getPlanBadge()}</span>
          </div>
          
          <div className="mt-1">
            <div className="text-3xl font-bold text-primary leading-none">{totalCredits}</div>
            <div className="text-[12px] text-primary/70 font-medium mt-1">remaining</div>
          </div>

          <button 
            onClick={() => navigate('/pricing')}
            className="w-full mt-2 py-2.5 bg-primary text-white text-sm font-bold rounded-lg hover:brightness-105 transition-all shadow-sm"
          >
            {user?.subscription_tier === 'free' ? 'Upgrade plan' : 'Buy credits'}
          </button>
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
            <Link to="/pricing" className="flex items-center gap-1.5 px-3 py-1.5 bg-surface-container-low border border-outline/50 text-on-surface hover:border-primary/50 transition-all rounded-full text-xs font-bold shadow-sm whitespace-nowrap">
              <Zap size={12} className="text-primary fill-primary shrink-0" />
              <span>{totalCredits} credits</span>
            </Link>
            
            <div className="flex items-center gap-2 md:gap-3 ml-1 md:ml-2 border-l border-outline/30 pl-3 md:pl-4">
              <div className="hidden md:flex flex-col">
                <span className="text-[13px] font-bold text-on-surface leading-tight">Welcome back</span>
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

      {/* Mobile Bottom Tab Bar */}
      <div className="md:hidden fixed bottom-0 left-0 right-0 h-16 bg-surface border-t border-outline/30 flex items-center justify-around px-2 z-50">
        <Link to="/transcripts" className={`flex flex-col items-center gap-1 p-2 ${location.pathname === '/transcripts' ? 'text-primary' : 'text-on-surface-variant'}`}>
          <FileText size={20} />
          <span className="text-[10px] font-semibold">Files</span>
        </Link>
        <Link to="/profile" className={`flex flex-col items-center gap-1 p-2 ${location.pathname === '/profile' ? 'text-primary' : 'text-on-surface-variant'}`}>
          <User size={20} />
          <span className="text-[10px] font-semibold">Profile</span>
        </Link>
      </div>
    </div>
  );
}
