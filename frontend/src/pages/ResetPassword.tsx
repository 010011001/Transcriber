import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { SaaSCard } from '../components';
import { Eye, EyeOff, KeyRound, CheckCircle2 } from 'lucide-react';

export default function ResetPassword() {
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState(false);
  const { changePassword, logout } = useAuth();
  const navigate = useNavigate();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password !== confirmPassword) { setError('Passwords do not match.'); return; }
    if (password.length < 8) { setError('Password must be at least 8 characters.'); return; }
    setIsLoading(true);
    setError('');
    try {
      await changePassword(password);
      setDone(true);
    } catch {
      setError('Failed to reset password. Your link may have expired — request a new one.');
    } finally {
      setIsLoading(false);
    }
  };

  const handleContinue = async () => {
    await logout();
    navigate('/signin', { replace: true });
  };

  return (
    <div className="flex-1 flex flex-col items-center justify-center p-6 my-8">
      <SaaSCard className="w-full max-w-[440px] p-10">
        {done ? (
          <div className="text-center">
            <div className="w-16 h-16 mx-auto mb-5 rounded-2xl bg-primary/10 border border-primary/20 flex items-center justify-center">
              <CheckCircle2 className="w-8 h-8 text-primary" />
            </div>
            <h1 className="text-2xl font-bold text-on-surface mb-2 font-display">Password updated</h1>
            <p className="text-sm text-on-surface-variant mb-8">Your password has been changed. Sign in with your new password.</p>
            <button onClick={handleContinue}
              className="w-full px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 transition-all">
              Sign in
            </button>
          </div>
        ) : (
          <>
            <div className="text-center mb-8">
              <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-surface-container border border-outline flex items-center justify-center text-primary shadow-sm">
                <KeyRound className="w-7 h-7" />
              </div>
              <h1 className="text-2xl font-bold text-on-surface mb-1 font-display">Set new password</h1>
              <p className="text-sm text-on-surface-variant">Must be at least 8 characters</p>
            </div>

            <form onSubmit={handleSubmit} className="flex flex-col gap-4">
              {[
                { id: 'new-password', label: 'New Password', val: password, set: setPassword, show: showPassword, toggle: () => setShowPassword(p => !p) },
                { id: 'confirm-password', label: 'Confirm Password', val: confirmPassword, set: setConfirmPassword, show: showConfirm, toggle: () => setShowConfirm(p => !p) },
              ].map(({ id, label, val, set, show, toggle }) => (
                <div key={label}>
                  <label htmlFor={id} className="block text-sm font-semibold text-on-surface mb-2">{label}</label>
                  <div className="relative">
                    <input id={id} type={show ? 'text' : 'password'} value={val} onChange={e => set(e.target.value)} autoComplete="new-password"
                      className="w-full px-4 py-3 pr-12 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all"
                      placeholder="••••••••" required />
                    <button type="button" onClick={toggle} aria-label={`${show ? 'Hide' : 'Show'} ${label.toLowerCase()}`}
                      className="absolute right-3 top-1/2 -translate-y-1/2 p-1 text-on-surface-variant hover:text-on-surface transition-colors">
                      {show ? <EyeOff size={18} /> : <Eye size={18} />}
                    </button>
                  </div>
                </div>
              ))}

              {error && <div className="text-sm text-error">{error}</div>}

              <button type="submit" disabled={isLoading}
                className="w-full mt-2 px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 disabled:opacity-70 transition-all">
                {isLoading ? 'Updating...' : 'Update password'}
              </button>
            </form>
          </>
        )}
      </SaaSCard>
    </div>
  );
}
