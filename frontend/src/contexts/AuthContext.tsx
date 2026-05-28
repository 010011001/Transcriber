import { createContext, useContext, useState, useEffect, useRef, ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../lib/api';
import { User, AuthContextType } from '../types';

const AuthContext = createContext<AuthContextType | null>(null);

export const AuthProvider = ({ children }: { children: ReactNode }) => {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();
  const hashHandled = useRef(false);

  const checkAuth = async () => {
    const token = localStorage.getItem('soundink_token');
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
      });
    } catch {
      localStorage.removeItem('soundink_token');
      setUser(null);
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
      localStorage.setItem('soundink_token', accessToken);
      navigate('/reset-password', { replace: true });
    } else if (type === 'signup') {
      localStorage.setItem('soundink_token', accessToken);
      checkAuth().then(() => navigate('/transcripts', { replace: true }));
    }
  }, [navigate]);

  useEffect(() => {
    checkAuth();
  }, []);

  const login = async (email: string, password: string) => {
    const response = await api.post('/auth/login', { email, password });
    if (response.data.access_token) {
      localStorage.setItem('soundink_token', response.data.access_token);
      await checkAuth();
    }
    return response.data;
  };

  const register = async (payload: any) => {
    const response = await api.post('/auth/register', payload);
    // If confirmation required, do NOT store token or call checkAuth
    if (response.data.access_token && !response.data.email_confirmation_required) {
      localStorage.setItem('soundink_token', response.data.access_token);
      await checkAuth();
    }
    return response.data;
  };

  const logout = async () => {
    try {
      if (localStorage.getItem('soundink_token')) {
        await api.post('/auth/logout');
      }
    } catch (error) {
      console.error(error);
    } finally {
      localStorage.removeItem('soundink_token');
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
    localStorage.removeItem('soundink_token');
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
