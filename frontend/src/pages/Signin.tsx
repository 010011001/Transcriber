import { signinDestination } from '../lib/signinDestination';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ChevronLeft, Eye, EyeOff } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { apiErrorMessage } from '../lib/api';
import { SaaSCard, LogoIcon } from '../components';
import OrDivider from '../components/auth/OrDivider';
import GoogleSignInButton from '../components/auth/GoogleSignInButton';

type Step = 'email' | 'password';

const inputClass =
  'w-full px-4 py-3 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all';

export default function Signin() {
  const [step, setStep] = useState<Step>('email');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState<'needs_signup' | 'use_google' | 'needs_verification' | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const { signinStart, login, resendVerification } = useAuth();
  const navigate = useNavigate();

  const handleEmailSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email) return;
    setIsLoading(true);
    setError('');
    setNotice(null);
    try {
      const result = await signinStart(email);
      switch (result?.status) {
        case 'ok':
          setStep('password');
          break;
        case 'needs_signup':
        case 'use_google':
        case 'needs_verification':
          setNotice(result.status);
          break;
        default:
          setError('Something went wrong. Please try again.');
      }
    } catch (err: any) {
      setError(apiErrorMessage(err, 'Could not check your email. Please try again.'));
    } finally {
      setIsLoading(false);
    }
  };

  const handlePasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!password) return;
    setIsLoading(true);
    setError('');
    try {
      const result = await login(email, password);
      // Incomplete signups resume at onboarding; everyone else lands in the app.
      const completed = result?.user?.profile_completed;
      navigate(completed === false ? '/signup/onboarding' : signinDestination(), { replace: true });
    } catch (err: any) {
      setError(apiErrorMessage(err, 'Invalid email or password.'));
    } finally {
      setIsLoading(false);
    }
  };

  // Step 2: password screen (email pre-filled + disabled, per the reference)
  if (step === 'password') {
    return (
      <div className="flex-1 flex flex-col items-center justify-center p-6">
        <div className="w-full max-w-[420px]">
          <SaaSCard className="w-full p-8" data-testid="signin-password-box">
            <form onSubmit={handlePasswordSubmit} className="flex flex-col gap-4">
              <div>
                <label className="block text-sm font-semibold text-on-surface mb-2">Email</label>
                <input
                  type="email"
                  data-testid="signin-email-disabled"
                  value={email}
                  disabled
                  className={`${inputClass} opacity-60 bg-surface-container cursor-not-allowed`}
                />
              </div>
              <div>
                <div className="flex items-center justify-between mb-2">
                  <label className="text-sm font-semibold text-on-surface">Password</label>
                  <Link to="/forgot-password" className="text-primary text-[13px] font-semibold hover:underline">
                    Forgot your password?
                  </Link>
                </div>
                <div className="relative">
                  <input
                    type={showPassword ? 'text' : 'password'}
                    data-testid="signin-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    autoComplete="current-password"
                    autoFocus
                    className={`${inputClass} pr-12`}
                    placeholder="Your password"
                    required
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 p-1 text-on-surface-variant hover:text-on-surface transition-colors"
                    tabIndex={-1}
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                  >
                    {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                  </button>
                </div>
              </div>

              {error && <div className="text-sm text-error">{error}</div>}

              <button
                type="submit"
                data-testid="signin-submit"
                disabled={isLoading}
                className="w-full px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 disabled:opacity-70 transition-all"
              >
                {isLoading ? 'Signing in...' : 'Sign in'}
              </button>
            </form>
          </SaaSCard>

          <div className="text-center mt-5">
            <button
              type="button"
              data-testid="go-back-link"
              onClick={() => {
                setStep('email');
                setPassword('');
                setError('');
              }}
              className="inline-flex items-center gap-1 text-sm font-semibold text-on-surface-variant hover:text-on-surface transition-colors"
            >
              <ChevronLeft size={16} /> Go back
            </button>
          </div>
        </div>
      </div>
    );
  }

  // Step 1: email only — no terms checkbox (existing users already agreed)
  return (
    <div className="flex-1 flex flex-col items-center justify-center p-6">
      <div className="w-full max-w-[420px]">
        <div className="text-center mb-6">
          <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-surface-container border border-outline flex items-center justify-center text-primary shadow-sm">
            <LogoIcon className="w-8 h-8" />
          </div>
          <h1 className="text-2xl font-bold text-on-surface font-display">Sign in</h1>
        </div>

        <SaaSCard className="w-full p-8" data-testid="signin-action-box">
          <form onSubmit={handleEmailSubmit} className="flex flex-col gap-4">
            <div>
              <label className="block text-sm font-semibold text-on-surface mb-2">Email</label>
              <input
                type="email"
                data-testid="signin-email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="email"
                className={inputClass}
                placeholder="Your email address"
                required
              />
            </div>

            {notice === 'needs_signup' && (
              <div data-testid="needs-signup-notice" className="text-sm text-on-surface-variant">
                We couldn't find an account with that email.{' '}
                <Link to="/signup" className="text-primary font-semibold hover:underline">
                  Sign up instead
                </Link>
                ?
              </div>
            )}
            {notice === 'use_google' && (
              <div data-testid="use-google-notice" className="text-sm text-on-surface-variant">
                This account signs in with Google — use the button below.
              </div>
            )}
            {notice === 'needs_verification' && (
              <div data-testid="needs-verification-notice" className="text-sm text-on-surface-variant">
                Your email isn't verified yet. Check your inbox, or{' '}
                <button
                  type="button"
                  onClick={() => resendVerification(email).catch(() => {})}
                  className="text-primary font-semibold hover:underline"
                >
                  resend the verification email
                </button>
                .
              </div>
            )}
            {error && <div className="text-sm text-error">{error}</div>}

            <button
              type="submit"
              data-testid="signin-continue"
              disabled={isLoading}
              className="w-full px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 disabled:opacity-70 transition-all"
            >
              {isLoading ? 'Checking...' : 'Continue'}
            </button>
          </form>

          <OrDivider />

          <GoogleSignInButton flow="signin" />
        </SaaSCard>

        <div className="text-center mt-5 text-sm text-on-surface-variant">
          Don't have an account?{' '}
          <Link to="/signup" data-testid="signup-link" className="text-primary font-semibold hover:underline">
            Sign up
          </Link>
        </div>
      </div>
    </div>
  );
}
