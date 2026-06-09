import { createContext, useContext, useState, useEffect, useRef, ReactNode } from 'react';
import axios from 'axios';
import { AdminUser, AdminContextType } from '../types';
import { adminApi } from '../lib/adminApi';

const AdminContext = createContext<AdminContextType | null>(null);

export const AdminProvider = ({ children }: { children: ReactNode }) => {
  const [adminUser, setAdminUser] = useState<AdminUser | null>(null);
  const [adminLoading, setAdminLoading] = useState(true);
  const lastActivityRef = useRef<number>(Date.now());
  const lastActivityUpdateRef = useRef<number>(Date.now());

  // Check admin authentication status
  const checkAdminAuth = async () => {
    const token = localStorage.getItem('soundink_admin_token');
    if (!token) {
      setAdminUser(null);
      setAdminLoading(false);
      return;
    }

    try {
      const data = await adminApi.verifyAdminToken();

      if (data.valid) {
        setAdminUser({ email: data.email });
      } else {
        localStorage.removeItem('soundink_admin_token');
        setAdminUser(null);
      }
    } catch (error) {
      localStorage.removeItem('soundink_admin_token');
      setAdminUser(null);
    } finally {
      setAdminLoading(false);
    }
  };

  // Initialize admin auth check
  useEffect(() => {
    checkAdminAuth();
  }, []);

  // Activity tracking for auto-logout
  useEffect(() => {
    const trackActivity = () => {
      const now = Date.now();
      if (now - lastActivityUpdateRef.current > 10000) {
        lastActivityRef.current = now;
        lastActivityUpdateRef.current = now;
      }
    };

    // Add event listeners for user activity
    window.addEventListener('mousemove', trackActivity, { passive: true });
    window.addEventListener('keypress', trackActivity, { passive: true });
    window.addEventListener('click', trackActivity, { passive: true });

    // Inactivity + token-age checks. Both are admin-only concerns:
    //  - For non-admin users, soundink_admin_token is null and the
    //    24h token-age branch is a no-op, but the 1h-inactivity
    //    branch was still firing adminLogout() (which then POSTed
    //    /admin/auth/logout without an admin token, producing a 401
    //    every minute for users on long sessions like /live).
    //  - Skip the entire interval when no admin token is present.
    const token = localStorage.getItem('soundink_admin_token');
    if (!token) {
      return () => {
        window.removeEventListener('mousemove', trackActivity);
        window.removeEventListener('keypress', trackActivity);
        window.removeEventListener('click', trackActivity);
      };
    }

    // Check for inactivity every minute
    const inactivityInterval = setInterval(() => {
      const now = Date.now();
      const inactiveTime = now - lastActivityRef.current;

      // Auto logout after 1 hour of inactivity
      if (inactiveTime > 60 * 60 * 1000) {
        adminLogout();
        return;
      }

      // Check token age (24 hours max)
      const currentToken = localStorage.getItem('soundink_admin_token');
      if (currentToken) {
        try {
          const payload = JSON.parse(atob(currentToken.split('.')[1]));
          const tokenAge = now - payload.iat * 1000;
          if (tokenAge > 24 * 60 * 60 * 1000) {
            adminLogout();
          }
        } catch (e) {
          // Invalid token, logout
          adminLogout();
        }
      }
    }, 60000); // Check every minute

    return () => {
      window.removeEventListener('mousemove', trackActivity);
      window.removeEventListener('keypress', trackActivity);
      window.removeEventListener('click', trackActivity);
      clearInterval(inactivityInterval);
    };
  }, []);

  const adminLogin = async (username: string, password: string) => {
    try {
      // First, we need to ensure the user is logged in as admin
      // This will be handled by the backend - user JWT + admin credentials
      const userToken = localStorage.getItem('soundink_token');
      const response = await axios.post(`${import.meta.env.VITE_API_URL || ''}/admin/auth/login`,
        { username, password },
        {
          headers: {
            'Authorization': `Bearer ${userToken}`
          }
        }
      );

      if (response.data.access_token) {
        localStorage.setItem('soundink_admin_token', response.data.access_token);
        await checkAdminAuth();
        return { success: true };
      }
    } catch (error: unknown) {
      // Handle specific error responses
      const axiosErr = error as { response?: { status?: number; data?: { detail?: string } } };
      if (axiosErr.response?.status === 429) {
        return {
          success: false,
          error: axiosErr.response.data?.detail || 'Too many failed attempts. Please try again later.'
        };
      } else if (axiosErr.response?.status === 401) {
        return {
          success: false,
          error: axiosErr.response.data?.detail || 'Invalid username or password'
        };
      } else if (axiosErr.response?.status === 403) {
        return {
          success: false,
          error: 'Access denied. You must be logged in as the admin user.'
        };
      } else {
        return {
          success: false,
          error: 'An error occurred. Please try again.'
        };
      }
    }
  };

  const adminLogout = () => {
    localStorage.removeItem('soundink_admin_token');
    setAdminUser(null);

    // Also logout from main auth if needed
    try {
      axios.post(`${import.meta.env.VITE_API_URL || ''}/admin/auth/logout`);
    } catch (error) {
      // Ignore logout errors
    }
  };

  const isAdminAuthenticated = !!adminUser;

  return (
    <AdminContext.Provider value={{
      adminUser,
      adminLoading,
      adminLogin,
      adminLogout,
      isAdminAuthenticated
    }}>
      {children}
    </AdminContext.Provider>
  );
};

export const useAdmin = () => {
  const context = useContext(AdminContext);
  if (!context) throw new Error('useAdmin must be used within an AdminProvider');
  return context;
};