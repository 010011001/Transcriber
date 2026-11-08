import { createContext, useContext, useState, useEffect, useRef, ReactNode } from 'react';
import axios from 'axios';
import { AdminUser, AdminContextType } from '../types';
import { adminApi } from '../lib/adminApi';
import { useAuth } from './AuthContext';

const AdminContext = createContext<AdminContextType | null>(null);

export const AdminProvider = ({ children }: { children: ReactNode }) => {
  const { user, loading: userLoading } = useAuth();
  const [adminUser, setAdminUser] = useState<AdminUser | null>(null);
  const [adminLoading, setAdminLoading] = useState(true);
  const [isAdminEligible, setAdminEligible] = useState(false);
  const authCheckRef = useRef(0);
  const lastActivityRef = useRef<number>(Date.now());
  const lastActivityUpdateRef = useRef<number>(Date.now());

  // Check admin authentication status.
  // F-1: the admin session lives in the httpOnly si_admin_session cookie, which
  // JS can't read. So /admin/auth/verify (cookie-authed) is the sole source of
  // truth — exactly how AuthContext uses /auth/me for the user session. A 401
  // (no/expired cookie) or allowed=false means "not an admin here".
  const checkAdminAuth = async () => {
    const check = ++authCheckRef.current;
    try {
      const eligibility = await adminApi.getAdminEligibility();
      const data = eligibility.allowed
        ? await adminApi.verifyAdminToken().catch(() => null)
        : null;
      if (check !== authCheckRef.current) return;
      setAdminEligible(eligibility.allowed);

      if (data?.valid && data.allowed) {
        setAdminUser({ email: data.email });
      } else {
        setAdminUser(null);
      }
    } catch (error) {
      if (check !== authCheckRef.current) return;
      // 401 = no valid admin cookie. Not an error worth surfacing.
      setAdminEligible(false);
      setAdminUser(null);
    } finally {
      if (check === authCheckRef.current) setAdminLoading(false);
    }
  };

  // Initialize admin auth check
  useEffect(() => {
    authCheckRef.current += 1;
    setAdminEligible(false);
    setAdminUser(null);
    if (userLoading) return;
    if (!user) {
      setAdminLoading(false);
      return;
    }
    setAdminLoading(true);
    void checkAdminAuth();
    return () => { authCheckRef.current += 1; };
  }, [user?.id, userLoading]);

  // Activity tracking for client-side idle auto-logout.
  //
  // F-1: the admin JWT is now an httpOnly cookie, so JS can no longer read its
  // `iat` to enforce the 24h max-age client-side. The server owns that: the JWT
  // `exp` is 24h and any admin call past it returns 401, which checkAdminAuth
  // turns into a logout. This effect keeps ONLY the 1h idle timer.
  //
  // It runs solely while an admin is authenticated (keyed on adminUser). That
  // preserves the earlier fix: for non-admin users the interval never starts,
  // so it can't fire adminLogout() → POST /admin/auth/logout → a 401 every
  // minute on long user sessions like /live.
  useEffect(() => {
    if (!adminUser) return;

    const trackActivity = () => {
      const now = Date.now();
      if (now - lastActivityUpdateRef.current > 10000) {
        lastActivityRef.current = now;
        lastActivityUpdateRef.current = now;
      }
    };

    // Reset the idle clock when the session (re)starts.
    lastActivityRef.current = Date.now();
    lastActivityUpdateRef.current = Date.now();

    window.addEventListener('mousemove', trackActivity, { passive: true });
    window.addEventListener('keypress', trackActivity, { passive: true });
    window.addEventListener('click', trackActivity, { passive: true });

    // Auto-logout after 1 hour of inactivity.
    const inactivityInterval = setInterval(() => {
      const inactiveTime = Date.now() - lastActivityRef.current;
      if (inactiveTime > 60 * 60 * 1000) {
        adminLogout();
      }
    }, 60000); // Check every minute

    return () => {
      window.removeEventListener('mousemove', trackActivity);
      window.removeEventListener('keypress', trackActivity);
      window.removeEventListener('click', trackActivity);
      clearInterval(inactivityInterval);
    };
  }, [adminUser]);

  const adminLogin = async (username: string, password: string) => {
    try {
      // Both auth factors ride in httpOnly cookies with withCredentials:
      //  - F-001: the user session in si_access (first factor, verified by
      //    require_auth on the backend).
      //  - F-1: on success the backend sets the admin JWT in si_admin_session
      //    and returns only an `authenticated` flag — no token in the body.
      const response = await axios.post(`${import.meta.env.VITE_API_URL || ''}/admin/auth/login`,
        { username, password },
        { withCredentials: true }
      );

      if (response.data.authenticated) {
        // The admin cookie is set; verify (cookie-authed) to hydrate adminUser.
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
    authCheckRef.current += 1;
    setAdminUser(null);

    // F-1: the session is the httpOnly cookie — only the server can clear it.
    // withCredentials so the admin cookie rides along and require_admin_auth
    // passes; the backend responds with Set-Cookie ...Max-Age=0.
    try {
      axios.post(`${import.meta.env.VITE_API_URL || ''}/admin/auth/logout`, null, {
        withCredentials: true,
      });
    } catch (error) {
      // Ignore logout errors — the local state is already cleared.
    }
  };

  const isAdminAuthenticated = !!adminUser;

  return (
    <AdminContext.Provider value={{
      adminUser,
      adminLoading,
      adminLogin,
      adminLogout,
      isAdminAuthenticated,
      isAdminEligible,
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
