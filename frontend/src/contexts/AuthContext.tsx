import { createContext, useContext, useState, useEffect, useRef, useCallback, ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { api } from '../lib/api';
import { User, AuthContextType } from '../types';

const TOKEN_KEY = 'soundink_token';
const REFRESH_TOKEN_KEY = 'soundink_refresh_token';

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

  const saveTokens = (accessToken: string, refreshToken?: string) => {
    localStorage.setItem(TOKEN_KEY, accessToken);
    if (refreshToken) {
      localStorage.setItem(REFRESH_TOKEN_KEY, refreshToken);
    }
  };

  const clearTokens = () => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(REFRESH_TOKEN_KEY);
  };

  const checkAuth = async () => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) {
      setUser(null);
      setLoading(false);
      return;
    }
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
        gender: userData.gender,
        subscription_tier: userData.subscription_tier || 'free',
        free_credits: userData.free_credits ?? 5,
        basic_credits: userData.basic_credits ?? 0,
        pro_credits: userData.pro_credits ?? 0,
        trial_ends_at: userData.trial_ends_at || null,
        ai_cards_used_today: userData.ai_cards_used_today ?? 0,
        ai_cards_reset_date: userData.ai_cards_reset_date || null,
        // Per-service access flags from /auth/me. Empty when missing so callers
        // can use `user.access_summary?.live_coach ?? false` safely.
        access_summary: userData.access_summary || {},
      });
    } catch (error: any) {
      const status = error?.response?.status;
      // A NETWORK error (no response — WiFi down, server unreachable) is NOT an
      // auth failure. Logging the user out here is what caused the "logged out
      // after a long WiFi outage" bug. Only clear the user on a genuine auth
      // failure (real 401, and only if the refresh token is truly gone — the
      // 401 interceptor already tried to refresh). Otherwise keep them logged in
      // and let them retry when the network returns.
      const isNetworkError = !error?.response;
      const refreshTokenGone = !localStorage.getItem(REFRESH_TOKEN_KEY);
      if (isNetworkError) {
        console.warn('[auth] checkAuth network error — keeping session (transient).');
        // leave `user` as-is; do NOT log out
      } else if (status === 401 && refreshTokenGone) {
        setUser(null);  // session genuinely dead
      } else if (status !== 401) {
        console.error('checkAuth failed:', error);
        // non-auth server error — don't force logout either
      }
    } finally {
      setLoading(false);
    }
  };

  // Handle Supabase email confirmation and password reset redirects
  useEffect(() => {
    if (hashHandled.current) return;
    const hash = window.location.hash;
    if (!hash) return;

    const params = new URLSearchParams(hash.replace('#', ''));
    const accessToken = params.get('access_token');
    // const refreshToken = params.get('refresh_token');
    const type = params.get('type');

    if (!accessToken || !type) return;

    hashHandled.current = true;

    // Clear hash from URL
    window.history.replaceState(null, '', window.location.pathname + window.location.search);

    if (type === 'recovery') {
      // Store token so reset-password page can use it
      saveTokens(accessToken);
      navigate('/reset-password', { replace: true });
    } else if (type === 'signup') {
      saveTokens(accessToken);
      checkAuth().then(() => navigate('/transcripts', { replace: true }));
    }
  }, [navigate]);

  useEffect(() => {
    checkAuth();
  }, []);

  const silentRefresh = useCallback(async (): Promise<boolean> => {
    if (refreshPromise.current) {
      return refreshPromise.current;
    }

    // Rotation cooldown: if we just refreshed successfully, the token in
    // localStorage is already fresh — skip a redundant POST (which would reuse
    // a possibly-rotated token and 401). Covers all callers.
    if (Date.now() - lastRefreshTs.current < REFRESH_COOLDOWN_MS) {
      return true;
    }

    const refreshToken = localStorage.getItem(REFRESH_TOKEN_KEY);
    if (!refreshToken) return false;

    const promise = (async () => {
      try {
        const response = await axios.post(
          `${api.defaults.baseURL || ''}/auth/refresh`,
          { refresh_token: refreshToken },
          { withCredentials: true }
        );
        if (response.data.access_token && response.data.refresh_token) {
          saveTokens(response.data.access_token, response.data.refresh_token);
          lastRefreshTs.current = Date.now();   // start cooldown
          return true;
        }
        return false;
      } catch (error: any) {
        const status = error?.response?.status;
        if (status === 401) {
          // Refresh token is dead — session truly expired
          clearTokens();
          setUser(null);
          return false;
        }
        // 5xx, network error, timeout — DON'T log out, the heartbeat will retry
        console.warn('[auth] Transient refresh error, will retry on next heartbeat:', error?.message);
        return false;
      } finally {
        refreshPromise.current = null;
      }
    })();

    refreshPromise.current = promise;
    return promise;
  }, []);

  useEffect(() => {
    (api as any).__silentRefresh = silentRefresh;
    (api as any).__forceLogout = () => { clearTokens(); setUser(null); };
  }, [silentRefresh]);

  useEffect(() => {
    if (!user) return;
    const heartbeat = setInterval(() => {
      if (localStorage.getItem(REFRESH_TOKEN_KEY)) {
        silentRefresh();
      }
    }, 20 * 60 * 1000);
    return () => clearInterval(heartbeat);
  }, [user, silentRefresh]);

  const login = async (email: string, password: string) => {
    const response = await api.post('/auth/login', { email, password });
    
    if (response.data.access_token) {
      saveTokens(response.data.access_token, response.data.refresh_token);
      await checkAuth();
    }
    return response.data;
  };

  const register = async (payload: any) => {
    const response = await api.post('/auth/register', payload);
    // If confirmation required, do NOT store token or call checkAuth
    if (response.data.access_token && !response.data.email_confirmation_required) {
      saveTokens(response.data.access_token, response.data.refresh_token);
      await checkAuth();
    }
    return response.data;
  };

  const logout = async () => {
    try {
      if (localStorage.getItem(TOKEN_KEY)) {
        await api.post('/auth/logout');
      }
    } catch (error) {
      console.error(error);
    } finally {
      clearTokens();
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
    await api.delete('/auth/me');
    clearTokens();
    setUser(null);
  };

  const updateCredits = (credits: { free_credits: number; basic_credits: number; pro_credits: number }) => {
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
        register,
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
