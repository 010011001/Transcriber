import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { apiErrorMessage } from '../lib/api';
import { SaaSCard, LogoIcon } from '../components';
import TermsCheckbox from '../components/auth/TermsCheckbox';
import OrDivider from '../components/auth/OrDivider';
import GoogleSignInButton from '../components/auth/GoogleSignInButton';

const RESEND_COOLDOWN_SECONDS = 30;

const inputClass =
  'w-full px-4 py-3 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all';

export default function Signup() {
  const [email, setEmail] = useState('');
  const [termsChecked, setTermsChecked] = useState(false);
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [emailSent, setEmailSent] = useState(false);
  const [cooldownSeconds, setCooldownSeconds] = useState(0);
  const cooldownTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const { register, resendVerification } = useAuth();

  useEffect(() => {
    return () => {
      if (cooldownTimer.current) clearInterval(cooldownTimer.current);
    };
  }, []);

  const startCooldown = () => {
    setCooldownSeconds(RESEND_COOLDOWN_SECONDS);
    if (cooldownTimer.current) clearInterval(cooldownTimer.current);
    cooldownTimer.current = setInterval(() => {
      setCooldownSeconds((s) => {
        if (s <= 1 && cooldownTimer.current) {
          clearInterval(cooldownTimer.current);
          cooldownTimer.current = null;
        }
        return Math.max(0, s - 1);
      });
    }, 1000);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email || !termsChecked) return;
    setIsLoading(true);
    setError('');
    try {
      await register({ email, terms_accepted: true });
      setEmailSent(true);
      startCooldown();
    } catch (err: any) {
      if (err?.response?.status === 409) {
        setError('An account with this email already exists. Try signing in instead.');
      } else {
        setError(apiErrorMessage(err, 'Could not start sign-up. Please try again.'));
      }
    } finally {
      setIsLoading(false);
    }
  };

  const handleResend = async () => {
    if (cooldownSeconds > 0) return;
    setError('');
    try {
      await resendVerification(email);
    } catch {
      // uniform UX: the backend answers 200 either way; a network blip
      // shouldn't break the screen
    }
    startCooldown();
  };

  // Step 2: check-email screen
  if (emailSent) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center p-6">
        <SaaSCard className="w-full max-w-[420px] p-10" data-testid="check-email-screen">
          <div className="text-center mb-6">
            <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-surface-container border border-outline flex items-center justify-center text-primary shadow-sm">
              <LogoIcon className="w-8 h-8" />
            </div>
            <h1 className="text-2xl font-bold text-on-surface mb-2 font-display">Check your email</h1>
            <p className="text-sm text-on-surface-variant">
              We sent a verification link to <span className="font-semibold text-on-surface">{email}</span>.
              Click it to continue setting up your account.
            </p>
          </div>

          <button
            type="button"
            data-testid="resend-btn"
            onClick={handleResend}
            disabled={cooldownSeconds > 0}
            className="w-full px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 disabled:opacity-60 transition-all"
          >
            {cooldownSeconds > 0 ? `Resend in ${cooldownSeconds}s` : 'Resend verification email'}
          </button>

          <p data-testid="resend-help-text" className="mt-4 text-center text-[13px] text-on-surface-variant">
            Didn't get the email? Check your spam folder, or{' '}
            <a
              data-testid="contact-support-link"
              href="mailto:support@soundinked.com?subject=Verification%20email%20not%20received"
              className="text-primary font-semibold hover:underline"
            >
              contact support
            </a>
            .
          </p>

          <div className="text-center mt-6 text-sm text-on-surface-variant">
            Wrong address?{' '}
            <button
              type="button"
              data-testid="change-email-link"
              onClick={() => setEmailSent(false)}
              className="text-primary font-semibold hover:underline"
            >
              Change email
            </button>
          </div>
        </SaaSCard>
      </div>
    );
  }

  // Step 1: email + terms
  return (
    <div className="flex-1 flex flex-col items-center justify-center p-6">
      <div className="w-full max-w-[420px]">
        <div className="text-center mb-6">
          <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-surface-container border border-outline flex items-center justify-center text-primary shadow-sm">
            <LogoIcon className="w-8 h-8" />
          </div>
          <h1 className="text-2xl font-bold text-on-surface font-display">Sign up</h1>
        </div>

        {/* Action box: visible boundary; terms checkbox intentionally OUTSIDE */}
        <SaaSCard className="w-full p-8" data-testid="signup-action-box">
          <form onSubmit={handleSubmit} className="flex flex-col gap-4">
            <div>
              <label className="block text-sm font-semibold text-on-surface mb-2">Email</label>
              <input
                type="email"
                data-testid="signup-email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="email"
                className={inputClass}
                placeholder="Your email address"
                required
              />
            </div>

            {error && <div className="text-sm text-error">{error}</div>}

            <button
              type="submit"
              data-testid="signup-continue"
              disabled={!termsChecked || isLoading}
              className="w-full px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 disabled:opacity-50 disabled:cursor-not-allowed transition-all"
            >
              {isLoading ? 'Sending...' : 'Continue'}
            </button>
          </form>

          <OrDivider />

          <GoogleSignInButton flow="signup" disabled={!termsChecked} />
        </SaaSCard>

        <div className="mt-4 px-1">
          <TermsCheckbox checked={termsChecked} onChange={setTermsChecked} />
        </div>

        <div className="text-center mt-5 text-sm text-on-surface-variant">
          Already have an account?{' '}
          <Link to="/signin" data-testid="signin-link" className="text-primary font-semibold hover:underline">
            Sign in
          </Link>
        </div>
      </div>
    </div>
  );
}
