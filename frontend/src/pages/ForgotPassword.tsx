import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { SaaSCard, LogoIcon } from '../components';
import { Mail, ArrowLeft, CheckCircle2 } from 'lucide-react';

export default function ForgotPassword() {
  const [email, setEmail] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState('');
  const { forgotPassword } = useAuth();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email) return;
    setIsLoading(true);
    setError('');
    try {
      await forgotPassword(email);
      setSent(true);
    } catch {
      setError('Something went wrong. Please try again.');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="flex-1 flex flex-col items-center justify-center p-6 my-8">
      <SaaSCard className="w-full max-w-[440px] p-10">
        {sent ? (
          <div className="text-center">
            <div className="w-16 h-16 mx-auto mb-5 rounded-2xl bg-primary/10 border border-primary/20 flex items-center justify-center">
              <CheckCircle2 className="w-8 h-8 text-primary" />
            </div>
            <h1 className="text-2xl font-bold text-on-surface mb-2 font-display">Link sent</h1>
            <p className="text-sm text-on-surface-variant mb-6 leading-relaxed">
              If <span className="font-semibold text-on-surface">{email}</span> is registered,
              you'll receive a reset link shortly. Check your spam folder too.
            </p>
            <Link to="/signin" className="inline-flex items-center gap-2 text-sm text-primary font-semibold hover:underline">
              <ArrowLeft size={16} /> Back to sign in
            </Link>
          </div>
        ) : (
          <>
            <div className="text-center mb-8">
              <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-surface-container border border-outline flex items-center justify-center text-primary shadow-sm">
                <Mail className="w-7 h-7" />
              </div>
              <h1 className="text-2xl font-bold text-on-surface mb-1 font-display">Forgot password?</h1>
              <p className="text-sm text-on-surface-variant">Enter your email and we'll send a reset link</p>
            </div>

            <form onSubmit={handleSubmit} className="flex flex-col gap-4">
              <div>
                <label className="block text-sm font-semibold text-on-surface mb-2">Email address</label>
                <input type="email" value={email} onChange={e => setEmail(e.target.value)} autoComplete="email"
                  className="w-full px-4 py-3 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all"
                  placeholder="you@example.com" required />
              </div>

              {error && <div className="text-sm text-error">{error}</div>}

              <button type="submit" disabled={isLoading}
                className="w-full mt-2 px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 disabled:opacity-70 transition-all">
                {isLoading ? 'Sending...' : 'Send reset link'}
              </button>
            </form>

            <div className="text-center mt-6 text-sm text-on-surface-variant">
              <Link to="/signin" className="inline-flex items-center gap-1.5 text-primary font-semibold hover:underline">
                <ArrowLeft size={14} /> Back to sign in
              </Link>
            </div>
          </>
        )}
      </SaaSCard>
    </div>
  );
}
