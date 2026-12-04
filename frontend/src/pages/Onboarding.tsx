import { signinDestination } from '../lib/signinDestination';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { SaaSCard, LogoIcon } from '../components';
import OnboardingForm from '../components/auth/OnboardingForm';

/** /signup/onboarding — post-signup collection. Protected (App.tsx redirects
 * anonymous visitors to /signin); RequireOnboarding funnels incomplete
 * profiles here and deliberately never redirects away from this path. */
export default function Onboarding() {
  const { user } = useAuth();
  const navigate = useNavigate();

  const provider = user?.provider || 'email';

  return (
    <div className="flex-1 flex flex-col items-center justify-center p-6">
      <SaaSCard className="w-full max-w-[420px] p-10">
        <div className="text-center mb-8">
          <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-surface-container border border-outline flex items-center justify-center text-primary shadow-sm">
            <LogoIcon className="w-8 h-8" />
          </div>
          <h1 className="text-2xl font-bold text-on-surface mb-1 font-display">Complete your profile</h1>
          <p className="text-sm text-on-surface-variant">
            {provider === 'google'
              ? 'One last thing before you start.'
              : 'Choose a password and tell us a bit about you.'}
          </p>
        </div>

        <OnboardingForm
          provider={provider}
          onComplete={() => navigate(signinDestination(), { replace: true })}
        />
      </SaaSCard>
    </div>
  );
}
