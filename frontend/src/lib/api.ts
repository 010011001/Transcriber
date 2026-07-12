import axios, { InternalAxiosRequestConfig } from 'axios';

// Create a configured axios instance
export const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '', // Empty in dev if proxied
  withCredentials: true, // Important for cookies/sessions
});

// F-001: auth rides in httpOnly cookies (si_access / si_refresh), which the
// browser attaches automatically thanks to withCredentials above. There is no
// Authorization header to build and no token JavaScript can read.

/** Refresh outcome reported by AuthContext's silentRefresh. */
export type RefreshResult = 'ok' | 'dead' | 'transient';

// Interceptor for API errors
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalConfig = error.config as InternalAxiosRequestConfig & { _retried?: boolean };

    if (error.response?.status === 401) {
      const url = originalConfig.url || '';
      // An auth *action* owns its own 401 (wrong password, taken email, expired
      // reset link, …) and renders it inline — it must NOT trigger the silent
      // refresh + hard redirect that a session-expiry 401 does. Keep this list
      // covering every current auth endpoint so future renames don't regress
      // into a full-page reload that eats the user's form and error message.
      const AUTH_PATHS = [
        '/auth/login', '/auth/register',
        '/auth/signin',  // /auth/signin/email/start, /auth/signin/email/complete
        '/auth/signup',  // /auth/signup/email/start, /auth/signup/onboarding
        '/auth/refresh', '/auth/logout',
        '/auth/google', '/auth/callback',
        '/auth/forgot-password', '/auth/change-password',
        '/auth/resend-verification', '/auth/link/google',
      ];
      const isAuthAction = AUTH_PATHS.some((p) => url.includes(p));
      const isNotificationPoll = url.includes('/api/notifications');
      // /auth/me is the session probe: checkAuth interprets its 401 itself.
      // A signed-out visitor on a public page must NOT be bounced to /login.
      const isSessionProbe = url.includes('/auth/me');

      if (!isAuthAction && !isNotificationPoll && !originalConfig._retried) {
        originalConfig._retried = true;

        // The cookies are httpOnly, so we can't inspect them to distinguish
        // "session expired" from "network blip" — the refresh attempt's own
        // outcome is the signal: 'ok' (cookie rotated — retry the request),
        // 'transient' (5xx/offline — keep the user logged in and let them
        // retry), 'dead' (real 401 — the session is gone).
        try {
          const silentRefresh = (api as any).__silentRefresh as
            | (() => Promise<RefreshResult>)
            | undefined;
          if (!silentRefresh) return Promise.reject(error);
          const result = await silentRefresh();
          if (result === 'ok') {
            return api(originalConfig); // fresh cookie rides automatically
          }
          if (result === 'transient') {
            return Promise.reject(error);
          }
        } catch {
          return Promise.reject(error); // unexpected refresh error → treat as transient
        }

        // 'dead' → session genuinely expired.
        if (!isSessionProbe) {
          const forceLogout = (api as any).__forceLogout;
          if (forceLogout) forceLogout();
          window.location.href = '/signin';
        }
      }
    }
    return Promise.reject(error);
  }
);

/**
 * F-001: mint a single-use, 30s WebSocket auth ticket. httpOnly cookies can't
 * be read by JS and therefore can't ride a WS URL — every WS connect calls
 * this first and passes ?ticket= instead of a JWT.
 */
export async function fetchWsTicket(): Promise<string> {
  const res = await api.post('/auth/ws-ticket');
  return res.data.ticket as string;
}

export interface BugReportPayload {
  category: string;
  what_doing: string;
  what_wrong: string;
  what_expected?: string;
  page_url?: string;
  user_agent?: string;
  client_errors?: string[];
  screenshot?: File | null; // optional image; saved server-side to hermes/screenshots (NOT R2)
}

export async function reportBug(payload: BugReportPayload): Promise<{ report_id: string }> {
  // multipart/form-data so the optional screenshot rides along in one request.
  const form = new FormData();
  form.append('category', payload.category);
  form.append('what_doing', payload.what_doing);
  form.append('what_wrong', payload.what_wrong);
  if (payload.what_expected) form.append('what_expected', payload.what_expected);
  if (payload.page_url) form.append('page_url', payload.page_url);
  if (payload.user_agent) form.append('user_agent', payload.user_agent);
  form.append('client_errors', JSON.stringify(payload.client_errors ?? []));
  if (payload.screenshot) form.append('screenshot', payload.screenshot);
  const res = await api.post('/report/bug', form);
  return res.data;
}

/**
 * Extract a user-friendly error message from an axios error.
 *
 * FastAPI/Pydantic validation errors come back as
 *   { detail: [{type, loc, msg, input, ctx}, ...] }
 * which is an array of objects. React crashes if you render that directly
 * ("Objects are not valid as a React child"). This helper flattens it to a
 * single string suitable for display in an error banner.
 */
export function apiErrorMessage(err: any, fallback = 'Something went wrong. Please try again.'): string {
  const detail = err?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: any) => d?.msg || d?.message || (typeof d === 'string' ? d : JSON.stringify(d)))
      .filter(Boolean)
      .join('; ') || fallback;
  }
  if (detail && typeof detail === 'object') {
    return detail.msg || detail.message || JSON.stringify(detail);
  }
  if (typeof err?.message === 'string') return err.message;
  return fallback;
}
