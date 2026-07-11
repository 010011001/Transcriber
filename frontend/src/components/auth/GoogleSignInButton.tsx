import { useState } from 'react';
import { api } from '../../lib/api';

/** Launch flag (same pattern as GUIDE_READY in FirstRunBanner.tsx). Flipped
 * true on 2026-07-11 after the operator's Google Cloud + Supabase config was
 * verified live (authorize URL 302s to accounts.google.com). Flip back to
 * false to instantly disable Google sign-in if the provider misbehaves. */
export const GOOGLE_AUTH_READY = true;

/** sessionStorage key carrying the terms state token across the OAuth redirect. */
export const OAUTH_STATE_KEY = 'si_oauth_state_token';

interface GoogleSignInButtonProps {
  flow: 'signin' | 'signup';
  /** signup only: both action buttons stay disabled until terms are checked */
  disabled?: boolean;
}

const GoogleG = () => (
  <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
    <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
    <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
    <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
    <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
  </svg>
);

export default function GoogleSignInButton({ flow, disabled = false }: GoogleSignInButtonProps) {
  const [redirecting, setRedirecting] = useState(false);
  const [error, setError] = useState('');

  const notReady = !GOOGLE_AUTH_READY;
  const isDisabled = disabled || notReady || redirecting;

  const handleClick = async () => {
    if (isDisabled) return;
    setRedirecting(true);
    setError('');
    try {
      const params = flow === 'signup' ? { flow, terms_accepted: true } : { flow };
      const response = await api.get('/auth/google', { params });
      const { url, state_token } = response.data || {};
      if (!url) throw new Error('No OAuth URL returned');
      if (state_token) {
        try {
          sessionStorage.setItem(OAUTH_STATE_KEY, state_token);
        } catch {}
      }
      window.location.href = url;
    } catch (e) {
      console.error('[auth] Google sign-in start failed:', e);
      setError('Google sign-in is temporarily unavailable. Please try again later.');
      setRedirecting(false);
    }
  };

  return (
    <div className="w-full">
      <button
        type="button"
        data-testid="google-signin-btn"
        onClick={handleClick}
        disabled={isDisabled}
        className="w-full flex items-center justify-center gap-3 px-4 py-3 bg-surface-container-low border border-surface-container-high rounded-lg text-sm font-semibold text-on-surface hover:bg-surface-container disabled:opacity-50 disabled:cursor-not-allowed transition-all"
      >
        {redirecting ? (
          <span
            className="w-[18px] h-[18px] border-2 border-on-surface-variant border-t-transparent rounded-full animate-spin"
            aria-label="Redirecting"
          />
        ) : (
          <GoogleG />
        )}
        Continue with Google
      </button>
      {notReady && (
        <p data-testid="google-unavailable-note" className="mt-1.5 text-center text-xs text-on-surface-variant">
          Google sign-in is temporarily unavailable
        </p>
      )}
      {error && <p className="mt-1.5 text-center text-xs text-error">{error}</p>}
    </div>
  );
}
