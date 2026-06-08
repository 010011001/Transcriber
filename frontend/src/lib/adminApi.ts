import axios from 'axios';
import {
  OverviewStats,
  UsersResponse,
  TranscriptionsResponse,
  GroqPoolResponse,
  OllamaPoolResponse,
  HealthCheckResponse,
  CacheStats,
  RevenueStats,
  SystemStats,
} from '../types';

/**
 * Admin API client — separate from the user api instance in lib/api.ts.
 *
 * Automatically attaches the soundinked_admin_token from localStorage
 * to every request. No 401 redirect interceptor; admin auth errors
 * are handled by AdminContext.
 */
const adminAxios = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '',
});

adminAxios.interceptors.request.use((config) => {
  const token = localStorage.getItem('soundink_admin_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// ─── Overview ────────────────────────────────────────────

export async function getOverviewStats(): Promise<OverviewStats> {
  const response = await adminAxios.get<OverviewStats>('/admin/stats/overview');
  return response.data;
}

// ─── Users ───────────────────────────────────────────────

export async function getUsers(
  page: number = 1,
  limit: number = 10,
  search: string = ''
): Promise<UsersResponse> {
  const response = await adminAxios.get<UsersResponse>(
    `/admin/stats/users?page=${page}&limit=${limit}&search=${search}`
  );
  return response.data;
}

export async function updateUserCredits(
  userId: string,
  credits: { free_credits: number; basic_credits: number; pro_credits: number }
): Promise<void> {
  await adminAxios.post(`/admin/users/${userId}/credits`, credits);
}

export async function suspendUser(
  userId: string,
  suspended: boolean
): Promise<void> {
  await adminAxios.post(`/admin/users/${userId}/suspend`, { suspended });
}

// ─── Transcriptions ──────────────────────────────────────

interface TranscriptionFilters {
  page?: number;
  limit?: number;
  status?: string;
  source_type?: string;
  from_cache?: string;
  date_from?: string;
  date_to?: string;
}

export async function getTranscriptions(
  filters: TranscriptionFilters = {}
): Promise<TranscriptionsResponse> {
  const params = new URLSearchParams();
  params.append('page', String(filters.page ?? 1));
  params.append('limit', String(filters.limit ?? 10));

  if (filters.status) params.append('status', filters.status);
  if (filters.source_type) params.append('source_type', filters.source_type);
  if (filters.from_cache) params.append('from_cache', filters.from_cache);
  if (filters.date_from) params.append('date_from', filters.date_from);
  if (filters.date_to) params.append('date_to', filters.date_to);

  const response = await adminAxios.get<TranscriptionsResponse>(
    `/admin/stats/transcriptions?${params.toString()}`
  );
  return response.data;
}

// ─── Groq Pool ───────────────────────────────────────────

export async function getGroqPoolStatus(): Promise<GroqPoolResponse> {
  const response = await adminAxios.get<GroqPoolResponse>('/admin/groq-pool/status');
  return response.data;
}

export async function runGroqHealthCheck(): Promise<HealthCheckResponse> {
  const response = await adminAxios.post<HealthCheckResponse>('/admin/groq-pool/health-check');
  return response.data;
}

// ─── Ollama Pool ─────────────────────────────────────────

export async function getOllamaPoolStatus(): Promise<OllamaPoolResponse> {
  const response = await adminAxios.get<OllamaPoolResponse>('/admin/ollama-pool/status');
  return response.data;
}

export async function runOllamaHealthCheck(): Promise<HealthCheckResponse> {
  const response = await adminAxios.post<HealthCheckResponse>('/admin/ollama-pool/health-check');
  return response.data;
}

// ─── Cache ───────────────────────────────────────────────

export async function getCacheStats(): Promise<CacheStats> {
  const response = await adminAxios.get<CacheStats>('/admin/stats/cache');
  return response.data;
}

// ─── Revenue ─────────────────────────────────────────────

export async function getRevenueStats(): Promise<RevenueStats> {
  const response = await adminAxios.get<RevenueStats>('/admin/stats/revenue');
  return response.data;
}

// ─── System Health ───────────────────────────────────────

export async function getSystemHealth(): Promise<SystemStats> {
  const response = await adminAxios.get<SystemStats>('/admin/stats/system');
  return response.data;
}

// ─── Auth (used by AdminContext only) ────────────────────

interface AdminVerifyResponse {
  valid: boolean;
  email: string;
  allowed?: boolean;
}

export async function verifyAdminToken(): Promise<AdminVerifyResponse> {
  const response = await adminAxios.get<AdminVerifyResponse>('/admin/auth/verify');
  return response.data;
}

// ─── Namespace export ────────────────────────────────────

export const adminApi = {
  getOverviewStats,
  getUsers,
  updateUserCredits,
  suspendUser,
  getTranscriptions,
  getGroqPoolStatus,
  runGroqHealthCheck,
  getOllamaPoolStatus,
  runOllamaHealthCheck,
  getCacheStats,
  getRevenueStats,
  getSystemHealth,
  verifyAdminToken,
};
