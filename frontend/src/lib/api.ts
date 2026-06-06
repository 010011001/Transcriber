import axios, { InternalAxiosRequestConfig } from 'axios';

// Create a configured axios instance
export const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '', // Empty in dev if proxied
  headers: {
    'Content-Type': 'application/json',
  },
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
            // Fall through to logout
          }
        }
        
        // If retried or refresh failed, force logout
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
