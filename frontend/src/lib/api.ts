import axios, { InternalAxiosRequestConfig } from 'axios';

// Create a configured axios instance
export const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '', // Empty in dev if proxied
  withCredentials: true, // Important for cookies/sessions
});

api.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => {
    const token = localStorage.getItem('soundink_token');
    if (token && config.headers) {
      config.headers['Authorization'] = `Bearer ${token}`;
    }
    return config;
  },
  (error) => {
    return Promise.reject(error);
  }
);

// Interceptor for API errors
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalConfig = error.config as InternalAxiosRequestConfig & { _retried?: boolean };

    if (error.response?.status === 401) {
      const url = originalConfig.url || '';
      const isAuthAction = url.includes('/auth/login') || url.includes('/auth/register') || url.includes('/auth/refresh');
      const isNotificationPoll = url.includes('/api/notifications');

      if (!isAuthAction && !isNotificationPoll) {
        if (!originalConfig._retried) {
          originalConfig._retried = true;
          
          try {
            const silentRefresh = (api as any).__silentRefresh;
            if (silentRefresh) {
              const success = await silentRefresh();
              if (success) {
                const newToken = localStorage.getItem('soundink_token');
                if (newToken && originalConfig.headers) {
                  originalConfig.headers['Authorization'] = `Bearer ${newToken}`;
                  return api(originalConfig);
                }
              }
            }
          } catch (e) {
            // Fall through — but distinguish transient vs real failure below.
          }
        }

        // Only force logout on a GENUINE expired session. silentRefresh clears
        // the refresh token ONLY on a real 401 (session truly dead); a transient
        // network failure (e.g. WiFi dropped mid-session) leaves it in place and
        // returns false. If the refresh token still exists, this was transient —
        // do NOT log the user out; let them retry once the network is back.
        const refreshTokenStillPresent = !!localStorage.getItem('soundink_refresh_token');
        if (refreshTokenStillPresent) {
          return Promise.reject(error);  // transient — keep the user logged in
        }

        // Refresh token is gone → session is genuinely dead → log out.
        const forceLogout = (api as any).__forceLogout;
        if (forceLogout) {
          forceLogout();
        } else {
          localStorage.removeItem('soundink_token');
          localStorage.removeItem('soundink_refresh_token');
        }
        window.location.href = '/login';
      }
    }
    return Promise.reject(error);
  }
);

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
