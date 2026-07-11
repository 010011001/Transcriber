import { useMemo, useState } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import { apiErrorMessage } from '../../lib/api';

/** Post-signup collection (auth redesign): birthdate for everyone; full name +
 * real password for email users (their account holds a placeholder until now).
 * Google users already gave Google their name — only birthdate is needed. */

interface OnboardingFormProps {
  provider: string; // "email" | "google"
  onComplete: () => void;
}

function passwordStrength(pw: string): { label: string; score: 0 | 1 | 2 | 3 } {
  if (!pw) return { label: '', score: 0 };
  let score = 0;
  if (pw.length >= 8) score++;
  if (/[A-Z]/.test(pw) && /[a-z]/.test(pw)) score++;
  if (/\d/.test(pw) || /[^A-Za-z0-9]/.test(pw)) score++;
  const labels = ['Too short', 'Weak', 'Good', 'Strong'] as const;
  return { label: labels[score], score: score as 0 | 1 | 2 | 3 };
}

function isAtLeast13(birthdate: string): boolean {
  const bd = new Date(birthdate);
  if (isNaN(bd.getTime())) return false;
  const today = new Date();
  let age = today.getFullYear() - bd.getFullYear();
  const beforeBirthday =
    today.getMonth() < bd.getMonth() ||
    (today.getMonth() === bd.getMonth() && today.getDate() < bd.getDate());
  if (beforeBirthday) age--;
  return age >= 13;
}

const inputClass =
  'w-full px-4 py-3 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all';

export default function OnboardingForm({ provider, onComplete }: OnboardingFormProps) {
  const isEmailUser = provider === 'email';
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [birthdate, setBirthdate] = useState('');
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const { completeOnboarding } = useAuth();

  const strength = useMemo(() => passwordStrength(password), [password]);
  const strengthColors = ['bg-surface-container-high', 'bg-error', 'bg-yellow-500', 'bg-green-600'];

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (!isAtLeast13(birthdate)) {
      setError('You must be at least 13 years old to use SoundInked.');
      return;
    }
    if (isEmailUser && password.length < 8) {
      setError('Password must be at least 8 characters.');
      return;
    }
    setIsLoading(true);
    try {
      await completeOnboarding(
        isEmailUser
          ? { full_name: fullName.trim(), password, birthdate }
          : { birthdate }
      );
      onComplete();
    } catch (err: any) {
      setError(apiErrorMessage(err, 'Could not complete your profile. Please try again.'));
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} data-testid="onboarding-form" className="flex flex-col gap-5">
      {isEmailUser && (
        <>
          <div>
            <label className="block text-sm font-semibold text-on-surface mb-2">Full name</label>
            <input
              type="text"
              data-testid="onboarding-fullname"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              autoComplete="name"
              className={inputClass}
              placeholder="Your name"
              required
            />
          </div>
          <div>
            <label className="block text-sm font-semibold text-on-surface mb-2">Password</label>
            <div className="relative">
              <input
                type={showPassword ? 'text' : 'password'}
                data-testid="onboarding-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="new-password"
                className={`${inputClass} pr-12`}
                placeholder="At least 8 characters"
                minLength={8}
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
            {password && (
              <div className="mt-2 flex items-center gap-2">
                <div className="flex-1 flex gap-1">
                  {[1, 2, 3].map((i) => (
                    <div
                      key={i}
                      className={`h-1 flex-1 rounded-full ${i <= strength.score ? strengthColors[strength.score] : 'bg-surface-container-high'}`}
                    />
                  ))}
                </div>
                <span className="text-xs text-on-surface-variant">{strength.label}</span>
              </div>
            )}
          </div>
        </>
      )}
      <div>
        <label className="block text-sm font-semibold text-on-surface mb-2">Date of birth</label>
        <input
          type="date"
          data-testid="onboarding-birthdate"
          value={birthdate}
          onChange={(e) => setBirthdate(e.target.value)}
          autoComplete="bday"
          className={inputClass}
          required
        />
        <p className="mt-1.5 text-xs text-on-surface-variant">
          You must be at least 13 years old. We use this for age compliance only.
        </p>
      </div>

      {error && <div className="text-sm text-error">{error}</div>}

      <button
        type="submit"
        data-testid="onboarding-submit"
        disabled={isLoading}
        className="w-full px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 disabled:opacity-70 transition-all"
      >
        {isLoading ? 'Saving...' : 'Continue'}
      </button>
    </form>
  );
}
