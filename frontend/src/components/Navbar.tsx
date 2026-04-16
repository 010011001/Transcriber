import { Link, useNavigate } from 'react-router-dom';
import { History, LogOut } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';

export default function Navbar() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate('/');
  };

  return (
    <nav className="fixed top-0 left-0 right-0 h-16 bg-surface/80 backdrop-blur-md border-b border-outline/50 z-50 flex items-center justify-center px-6">
      <div className="w-full max-w-[1200px] flex items-center justify-between">
        
        {/* Brand */}
        <Link to="/" className="flex items-center gap-3 no-underline">
          <div className="w-10 h-10 rounded-xl bg-surface-container-low border border-outline flex items-center justify-center text-primary shadow-sm hover:-translate-y-0.5 transition-transform">
            <History size={24} className="stroke-2" />
          </div>
          <span className="text-xl font-bold font-display text-on-surface tracking-tight">SoundInk</span>
        </Link>

        {/* User / Auth Controls */}
        <div className="flex items-center gap-4">
          {user ? (
            <>
              <Link to="/transcripts" className="text-sm font-semibold text-on-surface hover:text-primary transition-colors">
                Transcripts
              </Link>
              <Link to="/profile" className="text-sm font-semibold text-on-surface hover:text-primary transition-colors">
                Profile
              </Link>
              <div className="h-4 w-px bg-outline mx-1"></div>
              <div className="flex items-center gap-3">
                <div className="hidden md:block">
                  <div className="text-sm font-semibold text-on-surface leading-tight">Welcome back</div>
                  <div className="text-xs text-on-surface-variant max-w-[150px] truncate">{user.full_name || user.email}</div>
                </div>
                <button 
                  onClick={handleLogout}
                  className="p-2 rounded-full border border-outline text-on-surface-variant hover:text-error hover:border-error hover:bg-red-bg transition-colors"
                  title="Sign out"
                >
                  <LogOut size={16} />
                </button>
              </div>
            </>
          ) : (
            <>
              <Link 
                to="/login" 
                className="px-5 py-2 text-sm font-semibold text-on-primary bg-primary border-none rounded-full shadow-ambient hover:brightness-105 transition-all"
              >
                Login
              </Link>
            </>
          )}
        </div>
      </div>
    </nav>
  );
}
