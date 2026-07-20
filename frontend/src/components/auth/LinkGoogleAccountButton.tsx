import { useState } from 'react';
import { api, apiErrorMessage } from '../../lib/api';
import { useAuth } from '../../contexts/AuthContext';
import { GOOGLE_AUTH_READY } from './GoogleSignInButton';

/** Profile → "Linked accounts": shows whether a Google identity is attached
 * and starts the link flow (POST /auth/link/google → consent URL). Unlinking
 * is deliberately absent — the backend contract has no unlink endpoint. */
export default function LinkGoogleAccountButton() {
  const { user } = useAuth();
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');

  // "Linked" means a Google identity is attached — read the providers list, not
  // the singular PRIMARY provider (an email-signup user can link Google and keep
  // provider==="email"). Fall back to the primary for older cached responses.
  const isGoogleLinked = user?.providers?.includes('google') ?? (user?.provider === 'google');

  const handleLink = async () => {
    setIsLoading(true);
    setError('');
    try {
      const response = await api.post('/auth/link/google', {});
      const url = response.data?.url;
      if (!url) throw new Error('No link URL returned');
      window.location.href = url;
    } catch (err: any) {
      setError(apiErrorMessage(err, 'Account linking is temporarily unavailable.'));
      setIsLoading(false);
    }
  };

  return (
    <div data-testid="linked-accounts" className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-4">
        <div className="text-sm">
          <div className="font-semibold text-on-surface">Google</div>
          <div className="text-on-surface-variant text-[13px]">
            {isGoogleLinked ? 'Connected — you can sign in with Google' : 'Not connected'}
          </div>
        </div>
        {!isGoogleLinked && (
          <button
            type="button"
            data-testid="link-google-btn"
            onClick={handleLink}
            disabled={isLoading || !GOOGLE_AUTH_READY}
            className="px-4 py-2 text-[13px] font-semibold bg-surface-container-low border border-surface-container-high rounded-lg text-on-surface hover:bg-surface-container disabled:opacity-50 disabled:cursor-not-allowed transition-all"
          >
            {isLoading ? 'Opening…' : 'Link Google account'}
          </button>
        )}
      </div>
      {!GOOGLE_AUTH_READY && !isGoogleLinked && (
        <p className="text-xs text-on-surface-variant">Google linking is temporarily unavailable.</p>
      )}
      {error && <p className="text-xs text-error">{error}</p>}
    </div>
  );
}
