import React, { createContext, useContext, useState, useEffect, ReactNode } from 'react';
import { api } from '../lib/api';

interface User {
  id: string;
  email: string;
  full_name?: string;
  initials?: string;
  avatar_url?: string;
  birthdate?: string;
  gender?: string;
  phone?: string;
  subscription_tier?: string;
  free_credits?: number;
  basic_credits?: number;
  pro_credits?: number;
}

interface AuthContextType {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<any>;
  register: (payload: any) => Promise<any>;
  logout: () => Promise<void>;
  checkAuth: () => Promise<void>;
  refreshUser: () => Promise<void>;
  updateProfile: (data: any) => Promise<any>;
}

const AuthContext = createContext<AuthContextType | null>(null);

export const AuthProvider = ({ children }: { children: ReactNode }) => {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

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
        initials: userData.full_name ? userData.full_name.charAt(0).toUpperCase() : userData.email.charAt(0).toUpperCase(),
        avatar_url: userData.avatar_url,
        birthdate: userData.birthdate,
        gender: userData.gender,
        subscription_tier: userData.subscription_tier || 'free',
        free_credits: userData.free_credits ?? 5,
        basic_credits: userData.basic_credits ?? 0,
        pro_credits: userData.pro_credits ?? 0,
      });
    } catch (error) {
      localStorage.removeItem('soundink_token');
      setUser(null);
    } finally {
      setLoading(false);
    }
  };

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
    if (response.data.access_token) {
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
      // Re-fetch user to reflect changes nicely, or just update the user object locally
      await checkAuth();
    }
    return response.data;
  };

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout, checkAuth, refreshUser: checkAuth, updateProfile }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within an AuthProvider');
  return context;
};
