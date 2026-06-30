import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { apiErrorMessage } from '../lib/api';
import { SaaSCard, LogoIcon } from '../components';
import { Eye, EyeOff, Mail, CheckCircle2 } from 'lucide-react';

export default function Register() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [birthdate, setBirthdate] = useState('');
  const [gender, setGender] = useState('prefer-not-to-say');
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [emailSent, setEmailSent] = useState(false);

  const { register } = useAuth();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email || !password || !confirmPassword || !fullName) return;
    if (password !== confirmPassword) { setError('Passwords do not match.'); return; }
    if (password.length < 8) { setError('Password must be at least 8 characters.'); return; }
    if (!termsAccepted) { setError('You must accept the Terms of Service and Privacy Policy.'); return; }

    setIsLoading(true);
    setError('');
    try {
      const result = await register({ email, password, full_name: fullName, birthdate, gender });
      if (result.email_confirmation_required) {
        setEmailSent(true);
      }
    } catch (err: any) {
      setError(apiErrorMessage(err, 'Registration failed. Please try again.'));
    } finally {
      setIsLoading(false);
    }
  };

  // ── Email sent screen ──────────────────────────────────────────────────────
  if (emailSent) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center p-6 my-8">
        <SaaSCard className="w-full max-w-[480px] p-10 text-center">
          <div className="w-20 h-20 mx-auto mb-6 rounded-3xl bg-primary/10 border border-primary/20 flex items-center justify-center">
            <Mail className="w-10 h-10 text-primary" />
          </div>
          <h1 className="text-2xl font-bold text-on-surface mb-2 font-display">Check your inbox</h1>
          <p className="text-on-surface-variant text-sm mb-6 leading-relaxed">
            We've sent a confirmation link to<br />
            <span className="font-semibold text-on-surface">{email}</span>
          </p>
          <div className="bg-surface-container rounded-xl p-4 mb-6 text-left space-y-3">
            {[
              'Open the email from SoundInked',
              'Click the "Confirm your email" button',
              'You\'ll be redirected to your dashboard',
            ].map((step, i) => (
              <div key={i} className="flex items-start gap-3">
                <CheckCircle2 className="w-4 h-4 text-primary mt-0.5 shrink-0" />
                <span className="text-sm text-on-surface-variant">{step}</span>
              </div>
            ))}
          </div>
          <p className="text-xs text-on-surface-variant">
            Didn't get it? Check your spam folder or{' '}
            <button
              onClick={() => setEmailSent(false)}
              className="text-primary font-semibold hover:underline"
            >
              try a different email
            </button>
          </p>
        </SaaSCard>
      </div>
    );
  }

  // ── Registration form ──────────────────────────────────────────────────────
  return (
    <div className="flex-1 flex flex-col items-center justify-center p-6 my-8">
      <SaaSCard className="w-full max-w-[500px] p-10">
        <div className="text-center mb-8">
          <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-surface-container border border-outline flex items-center justify-center text-primary shadow-sm">
            <LogoIcon className="w-8 h-8" />
          </div>
          <h1 className="text-2xl font-bold text-on-surface mb-1 font-display">Create Account</h1>
          <p className="text-sm text-on-surface-variant">Join SoundInked today</p>
        </div>

        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          <div>
            <label className="block text-sm font-semibold text-on-surface mb-2">Full Name</label>
            <input type="text" value={fullName} onChange={e => setFullName(e.target.value)} autoComplete="name"
              className="w-full px-4 py-3 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all"
              placeholder="John Doe" required />
          </div>
          <div>
            <label className="block text-sm font-semibold text-on-surface mb-2">Email address</label>
            <input type="email" value={email} onChange={e => setEmail(e.target.value)} autoComplete="email"
              className="w-full px-4 py-3 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all"
              placeholder="you@example.com" required />
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {[
              { label: 'Password', val: password, set: setPassword, show: showPassword, toggle: () => setShowPassword(p => !p), ac: 'new-password' },
              { label: 'Confirm Password', val: confirmPassword, set: setConfirmPassword, show: showConfirmPassword, toggle: () => setShowConfirmPassword(p => !p), ac: 'new-password' },
            ].map(({ label, val, set, show, toggle, ac }) => (
              <div key={label}>
                <label className="block text-sm font-semibold text-on-surface mb-2">{label}</label>
                <div className="relative">
                  <input type={show ? 'text' : 'password'} value={val} onChange={e => set(e.target.value)} autoComplete={ac}
                    className="w-full px-4 py-3 pr-12 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all"
                    placeholder="••••••••" required />
                  <button type="button" onClick={toggle} tabIndex={-1}
                    className="absolute right-3 top-1/2 -translate-y-1/2 p-1 text-on-surface-variant hover:text-on-surface transition-colors">
                    {show ? <EyeOff size={18} /> : <Eye size={18} />}
                  </button>
                </div>
              </div>
            ))}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-semibold text-on-surface mb-2">Birthdate</label>
              <input type="date" value={birthdate} onChange={e => setBirthdate(e.target.value)}
                className="w-full px-4 py-3 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all"
                required />
            </div>
            <div>
              <label className="block text-sm font-semibold text-on-surface mb-2">Gender</label>
              <select value={gender} onChange={e => setGender(e.target.value)}
                className="w-full px-4 py-3 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all">
                <option value="male">Male</option>
                <option value="female">Female</option>
                <option value="other">Other</option>
                <option value="prefer-not-to-say">Prefer not to say</option>
              </select>
            </div>
          </div>

          <div className="flex items-start gap-3 mt-2">
            <input type="checkbox" id="terms" checked={termsAccepted} onChange={e => setTermsAccepted(e.target.checked)}
              className="mt-0.5 w-4 h-4 rounded border-surface-container-high text-primary focus:ring-primary focus:ring-2 cursor-pointer accent-primary" />
            <label htmlFor="terms" className="text-sm text-on-surface-variant leading-relaxed cursor-pointer">
              I agree to the{' '}
              <a href="/terms" target="_blank" rel="noopener noreferrer" className="text-primary font-semibold hover:underline">Terms of Service</a>
              {' '}and{' '}
              <a href="/privacy" target="_blank" rel="noopener noreferrer" className="text-primary font-semibold hover:underline">Privacy Policy</a>
            </label>
          </div>

          {error && <div className="text-sm text-error mt-1">{error}</div>}

          <button type="submit" disabled={isLoading || !termsAccepted}
            className="w-full mt-4 px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 disabled:opacity-70 transition-all">
            {isLoading ? 'Creating account...' : 'Sign up'}
          </button>
        </form>

        <div className="text-center mt-6 text-sm text-on-surface-variant">
          Already have an account?{' '}
          <Link to="/login" className="text-primary font-semibold hover:underline">Sign in</Link>
        </div>
      </SaaSCard>
    </div>
  );
}
