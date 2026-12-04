import { signinDestination } from '../lib/signinDestination';
import { createContext, useContext, useState, useEffect, useRef, useCallback, ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { api, RefreshResult } from '../lib/api';
import { User, AuthContextType } from '../types';

// F-001: the session lives in httpOnly cookies (si_access / si_refresh) set by
// the backend. JavaScript can neither read nor write them — that is the point:
// an XSS payload can no longer exfiltrate the token. These legacy localStorage
// keys are only ever REMOVED here (migration hygiene for returning users).
const LEGACY_TOKEN_KEY = 'soundink_token';
const LEGACY_REFRESH_TOKEN_KEY = 'soundink_refresh_token';

const COOKIES_REQUIRED_MSG =
  'SoundInked requires cookies to keep you signed in — please enable cookies for this site.';

const AuthContext = createContext<AuthContextType | null>(null);

export const AuthProvider = ({ children }: { children: ReactNode }) => {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();
  const hashHandled = useRef(false);
  const refreshPromise = useRef<Promise<boolean> | null>(null);
  // Timestamp of the last SUCCESSFUL refresh. Used as a short cooldown so
  // bursty callers (heartbeat + 401 interceptor + reconnect attempts) don't
  // each POST /auth/refresh with a token that a prior call just rotated — that
  // race is what produced spurious 401 logouts after a WiFi outage.
  const lastRefreshTs = useRef<number>(0);
  const REFRESH_COOLDOWN_MS = 5000;

  // One-time migration hygiene: purge any JWT a previous version of the app
  // left in localStorage. Never write tokens back — cookies carry them now.
  const clearLegacyTokens = () => {
    try {
      localStorage.removeItem(LEGACY_TOKEN_KEY);
      localStorage.removeItem(LEGACY_REFRESH_TOKEN_KEY);
    } catch {}
  };

  const checkAuth = async () => {
    try {
      const response = await api.get('/auth/me');
      const userData = response.data;
      setUser({
        id: userData.id,
        email: userData.email,
        full_name: userData.full_name,
        initials: userData.full_name
          ? userData.full_name.charAt(0).toUpperCase()
          : userData.email.charAt(0).toUpperCase(),
        avatar_url: userData.avatar_url,
        birthdate: userData.birthdate,
        subscription_tier: userData.subscription_tier || 'free',
        free_credits: userData.free_credits ?? 0,
        sub_credits: userData.sub_credits ?? 0,
        addon_credits: userData.addon_credits ?? 0,
        trial_credits: userData.trial_credits ?? 0,
        sub_status: userData.sub_status || 'none',
        sub_renews_at: userData.sub_renews_at || null,
        coach_previews_used: userData.coach_previews_used ?? 0,
        trial_ends_at: userData.trial_ends_at || null,
        ai_cards_used_today: userData.ai_cards_used_today ?? 0,
        ai_cards_reset_date: userData.ai_cards_reset_date || null,
        // Per-service access flags from /auth/me. Empty when missing so callers
        // can use `user.access_summary?.live_coach ?? false` safely.
        access_summary: userData.access_summary || {},
        // Auth redesign: drives the RequireOnboarding route guard and the
        // Linked-accounts section. `?? true` so older cached responses never
        // trap an existing user in onboarding.
        // The business timezone and its provenance. Mapped explicitly like
        // everything else here — this object is built field by field, so a
        // response field with no line of its own never reaches the UI.
        timezone: userData.timezone || undefined,
        timezone_source: userData.timezone_source || 'default',
        profile_completed: userData.profile_completed ?? true,
        terms_accepted: userData.terms_accepted ?? true,
        provider: userData.provider || 'email',
        providers: userData.providers || (userData.provider ? [userData.provider] : []),
        created_at: userData.created_at || undefined,
      });
    } catch (error: any) {
      const status = error?.response?.status;
      // A NETWORK error (no response — WiFi down, server unreachable) is NOT an
      // auth failure. Logging the user out here is what caused the "logged out
      // after a long WiFi outage" bug. Only clear the user on a genuine 401 —
      // by the time we see one here, the interceptor has already attempted a
      // cookie refresh and retried once, so it is a real end-of-session.
      const isNetworkError = !error?.response;
      if (isNetworkError) {
        console.warn('[auth] checkAuth network error — keeping session (transient).');
        // leave `user` as-is; do NOT log out
      } else if (status === 401) {
        setUser(null);  // no live session (signed out, expired, or cookies blocked)
      } else {
        console.error('checkAuth failed:', error);
        // non-auth server error — don't force logout either
      }
    } finally {
      setLoading(false);
    }
  };

  // Handle Supabase email confirmation and password reset redirects.
  // /auth/callback is excluded: AuthCallback.tsx is the single owner of hash
  // redirects on that route — running both consumers races on who scrubs the
  // hash first, and the loser flashes a bogus "Sign-in didn't complete".
  useEffect(() => {
    if (hashHandled.current) return;
    if (window.location.pathname === '/auth/callback') return;
    const hash = window.location.hash;
    if (!hash) return;

    const params = new URLSearchParams(hash.replace('#', ''));
    const accessToken = params.get('access_token');
    const refreshToken = params.get('refresh_token');
    const type = params.get('type');

    if (!accessToken || !type) return;

    hashHandled.current = true;

    // Clear hash from URL (the tokens must not linger in the address bar)
    window.history.replaceState(null, '', window.location.pathname + window.location.search);

    // F-001: exchange the Supabase hash token for httpOnly cookies server-side
    // (POST /auth/refresh sets si_access/si_refresh). NEVER write it to
    // localStorage — that is the exact hole this migration closes.
    (async () => {
      try {
        await axios.post(
          `${api.defaults.baseURL || ''}/auth/refresh`,
          { refresh_token: refreshToken },
          { withCredentials: true }
        );
      } catch (e) {
        console.error('[auth] hash-token cookie exchange failed:', e);
      }
      if (type === 'recovery') {
        navigate('/reset-password', { replace: true });
      } else if (type === 'signup') {
        // Auth redesign: fresh email signups land on onboarding (name +
        // password + birthdate); completed profiles go straight in.
        let completed = true;
        try {
          const me = await api.get('/auth/me');
          completed = me.data?.profile_completed !== false;
        } catch {}
        await checkAuth();
        navigate(completed ? signinDestination() : '/signup/onboarding', { replace: true });
      }
    })();
  }, [navigate]);

  useEffect(() => {
    clearLegacyTokens();
    checkAuth();
  }, []);

  const silentRefresh = useCallback(async (): Promise<RefreshResult> => {
    if (refreshPromise.current) {
      return refreshPromise.current;
    }

    // Rotation cooldown: if we just refreshed successfully, the cookie is
    // already fresh — skip a redundant POST (which would reuse a rotated
    // refresh token and 401). Covers all callers.
    if (Date.now() - lastRefreshTs.current < REFRESH_COOLDOWN_MS) {
      return 'ok';
    }

    const promise = (async (): Promise<RefreshResult> => {
      try {
        // Bare POST — the si_refresh cookie rides automatically (Path=/auth).
        const response = await axios.post(
          `${api.defaults.baseURL || ''}/auth/refresh`,
          undefined,
          { withCredentials: true }
        );
        if (response.data.authenticated) {
          lastRefreshTs.current = Date.now();   // start cooldown
          return 'ok';
        }
        return 'transient';
      } catch (error: any) {
        const status = error?.response?.status;
        if (status === 401) {
          // Refresh cookie is dead/absent — session truly expired
          setUser(null);
          return 'dead';
        }
        // 5xx, network error, timeout — DON'T log out, the heartbeat will retry
        console.warn('[auth] Transient refresh error, will retry on next heartbeat:', error?.message);
        return 'transient';
      } finally {
        refreshPromise.current = null;
      }
    })();

    refreshPromise.current = promise;
    return promise;
  }, []);

  useEffect(() => {
    (api as any).__silentRefresh = silentRefresh;
    (api as any).__forceLogout = () => { setUser(null); };
  }, [silentRefresh]);

  useEffect(() => {
    if (!user) return;
    const heartbeat = setInterval(() => {
      silentRefresh();
    }, 20 * 60 * 1000);
    return () => clearInterval(heartbeat);
  }, [user, silentRefresh]);

  // F-001: prove the cookie actually round-trips. A user with cookies disabled
  // gets a 200 login (the Set-Cookie is silently dropped) and then 401s on
  // everything — surface that as an explicit, actionable error instead. There
  // is deliberately NO localStorage fallback: falling back would re-open the
  // exact XSS-token-theft hole this migration closes.
  const verifySessionCookie = async () => {
    try {
      await api.get('/auth/me');
    } catch (error: any) {
      if (error?.response?.status === 401) {
        throw new Error(COOKIES_REQUIRED_MSG);
      }
      throw error;
    }
  };

  // Auth redesign 2-step signin: `signinStart` checks the email and returns
  // {status: ok|needs_signup|use_google|needs_verification}; `login` is the
  // password step and mints the httpOnly cookies.
  const signinStart = async (email: string) => {
    const response = await api.post('/auth/signin/email/start', { email });
    return response.data;
  };

  const login = async (email: string, password: string) => {
    const response = await api.post('/auth/signin/email/complete', { email, password });

    if (response.data.authenticated) {
      await verifySessionCookie();
      await checkAuth();
    }
    return response.data;
  };

  // Auth redesign 2-step signup: email + terms only; the verification email
  // link brings the user back for onboarding (no session is set here).
  const register = async (payload: { email: string; terms_accepted: boolean }) => {
    const response = await api.post('/auth/signup/email/start', payload);
    return response.data;
  };

  const resendVerification = async (email: string) => {
    await api.post('/auth/resend-verification', { email });
  };

  const completeOnboarding = async (data: {
    birthdate: string;
    full_name?: string;
    password?: string;
  }) => {
    // Send the browser's timezone with signup. Everyone used to land on UTC,
    // which is right for almost nobody and quietly resolved "tomorrow at 2pm"
    // in the wrong zone. The server validates it and ignores anything it does
    // not recognise, so a stale browser costs a default rather than a signup.
    let timezone: string | undefined;
    try {
      timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || undefined;
    } catch {
      timezone = undefined;
    }
    const response = await api.post('/auth/signup/onboarding', { ...data, timezone });
    await checkAuth();
    return response.data;
  };

  const logout = async () => {
    try {
      if (user) {
        await api.post('/auth/logout');  // server expires both cookies
      }
    } catch (error) {
      console.error(error);
    } finally {
      clearLegacyTokens();
      setUser(null);
    }
  };

  const updateProfile = async (data: any) => {
    const response = await api.put('/auth/me', data);
    if (response.data) {
      await checkAuth();
    }
    return response.data;
  };

  const forgotPassword = async (email: string) => {
    await api.post('/auth/forgot-password', { email });
  };

  const changePassword = async (password: string) => {
    await api.post('/auth/change-password', { password });
  };

  const deleteAccount = async () => {
    await api.delete('/auth/me');  // server also expires the auth cookies
    clearLegacyTokens();
    setUser(null);
  };

  const updateCredits = (credits: { free_credits: number; sub_credits: number; addon_credits: number; trial_credits?: number }) => {
    setUser(prev =>
      prev ? { ...prev, ...credits } : null
    );
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        login,
        signinStart,
        register,
        resendVerification,
        completeOnboarding,
        logout,
        checkAuth,
        refreshUser: checkAuth,
        updateProfile,
        updateCredits,
        forgotPassword,
        changePassword,
        deleteAccount,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within an AuthProvider');
  return context;
};
