import { signinDestination } from '../lib/signinDestination';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { api } from '../lib/api';
import { useAuth } from '../contexts/AuthContext';
import { SaaSCard, LogoIcon } from '../components';
import { OAUTH_STATE_KEY } from '../components/auth/GoogleSignInButton';

/** /auth/callback — lands here after the Supabase OAuth redirect.
 *
 * Supabase (implicit flow) returns tokens in the URL hash
 * (#access_token=…&refresh_token=…); a PKCE setup would return ?code=…. Both
 * are handed to POST /auth/callback, which enforces the terms state for new
 * Google users, patches the profile, and mints the httpOnly cookies. Tokens
 * are scrubbed from the address bar immediately and never persisted. */
export default function AuthCallback() {
  const [status, setStatus] = useState<'working' | 'link_required' | 'error'>('working');
  const [errorMsg, setErrorMsg] = useState('');
  const [linkEmail, setLinkEmail] = useState('');
  const started = useRef(false);
  const navigate = useNavigate();
  const { checkAuth } = useAuth();

  useEffect(() => {
    if (started.current) return;
    started.current = true;

    const hashParams = new URLSearchParams(window.location.hash.replace('#', ''));
    const searchParams = new URLSearchParams(window.location.search);
    const refreshToken = hashParams.get('refresh_token');
    const hashType = hashParams.get('type');
    const code = searchParams.get('code');
    const oauthError = hashParams.get('error_description') || searchParams.get('error_description');

    // This page owns EVERY hash redirect on /auth/callback (AuthContext's
    // hash consumer skips this route). Password-recovery links belong to
    // /reset-password — forward them with the hash intact (full reload so
    // the AuthContext consumer picks them up there).
    if (hashType === 'recovery') {
      window.location.replace('/reset-password' + window.location.hash);
      return;
    }

    // Scrub tokens/codes from the address bar before anything else.
    // (type=signup email confirmations carry a refresh_token in the hash and
    // flow through POST /auth/callback exactly like the OAuth path: cookies
    // minted server-side, then routed by profile_completed.)
    window.history.replaceState(null, '', '/auth/callback');

    let stateToken: string | null = null;
    try {
      stateToken = sessionStorage.getItem(OAUTH_STATE_KEY);
      sessionStorage.removeItem(OAUTH_STATE_KEY);
    } catch {}

    (async () => {
      if (oauthError || (!refreshToken && !code)) {
        setErrorMsg(oauthError || 'Sign-in was cancelled or the link expired.');
        setStatus('error');
        return;
      }
      try {
        const response = await axios.post(
          `${api.defaults.baseURL || ''}/auth/callback`,
          {
            ...(code ? { code } : { refresh_token: refreshToken }),
            ...(stateToken ? { state_token: stateToken } : {}),
          },
          { withCredentials: true }
        );
        if (response.data?.action === 'link_required') {
          setLinkEmail(response.data.email || '');
          setStatus('link_required');
          return;
        }
        await checkAuth();
        const completed = response.data?.user?.profile_completed;
        navigate(completed === false ? '/signup/onboarding' : signinDestination(), { replace: true });
      } catch (e: any) {
        setErrorMsg(
          e?.response?.data?.detail ||
            'Could not complete sign-in. Please try again from the sign-in page.'
        );
        setStatus('error');
      }
    })();
  }, [navigate, checkAuth]);

  return (
    <div className="min-h-screen flex flex-col items-center justify-center p-6 bg-background text-on-surface">
      <SaaSCard className="w-full max-w-[420px] p-10 text-center">
        <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-surface-container border border-outline flex items-center justify-center text-primary shadow-sm">
          <LogoIcon className="w-8 h-8" />
        </div>

        {status === 'working' && (
          <>
            <h1 className="text-xl font-bold mb-2 font-display">Signing you in…</h1>
            <p className="text-sm text-on-surface-variant">Completing your secure sign-in.</p>
          </>
        )}

        {status === 'link_required' && (
          <div data-testid="link-required-modal">
            <h1 className="text-xl font-bold mb-2 font-display">Account already exists</h1>
            <p className="text-sm text-on-surface-variant mb-6">
              An account with <span className="font-semibold text-on-surface">{linkEmail}</span> already
              exists. Sign in with your password first, then link Google from your profile's
              Linked accounts section.
            </p>
            <div className="flex flex-col gap-3">
              <button
                type="button"
                data-testid="link-required-signin"
                onClick={() => navigate('/signin', { replace: true })}
                className="w-full px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 transition-all"
              >
                Sign in with password
              </button>
              <button
                type="button"
                data-testid="link-required-cancel"
                onClick={() => navigate('/', { replace: true })}
                className="w-full px-6 py-3 font-semibold text-on-surface bg-surface-container-low border border-surface-container-high rounded-lg hover:bg-surface-container transition-all"
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {status === 'error' && (
          <div data-testid="callback-error">
            <h1 className="text-xl font-bold mb-2 font-display">Sign-in didn't complete</h1>
            <p className="text-sm text-error mb-6">{errorMsg}</p>
            <button
              type="button"
              onClick={() => navigate('/signin', { replace: true })}
              className="w-full px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 transition-all"
            >
              Back to sign in
            </button>
          </div>
        )}
      </SaaSCard>
    </div>
  );
}
