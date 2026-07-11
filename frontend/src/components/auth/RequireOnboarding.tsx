import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';

const ONBOARDING_PATH = '/signup/onboarding';

/** Auth-redesign route guard: a signed-in user who abandoned onboarding
 * (profile_completed=false) can otherwise bypass it by typing a URL directly —
 * the AuthContext redirect only catches normal navigation. Wraps every
 * authenticated route (via ProtectedRoute in App.tsx).
 *
 * Deliberately never redirects FROM /signup/onboarding — without that path
 * check it would redirect the user to the page they're already on, looping. */
export default function RequireOnboarding({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const location = useLocation();

  if (!user) return <Navigate to="/signin" replace />;
  if (user.profile_completed === false && location.pathname !== ONBOARDING_PATH) {
    return <Navigate to={ONBOARDING_PATH} replace />;
  }
  return <>{children}</>;
}
