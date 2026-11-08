import axios from 'axios';
import {
  OverviewStats,
  UsersResponse,
  TranscriptionsResponse,
  GroqPoolResponse,
  OllamaPoolResponse,
  HealthCheckResponse,
  CacheStats,
  SystemStats,
  PnL,
  TrendPoint,
  LedgerEntry,
  UserPayment,
  CostConfig,
  AuditEntry,
  Dispute,
  DisputeDetail,
  DisputesSummary,
  Refund,
} from '../types';

/**
 * Admin API client — separate from the user api instance in lib/api.ts.
 *
 * F-1: the admin JWT rides in the httpOnly `si_admin_session` cookie, which the
 * browser attaches automatically thanks to withCredentials. There is no token
 * in localStorage and no Authorization header to build — nothing for XSS to read.
 * No 401 redirect interceptor; admin auth errors are handled by AdminContext.
 */
const adminAxios = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '',
  withCredentials: true,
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
  credits: { free_credits: number; sub_credits: number; addon_credits: number; trial_credits?: number }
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

// ─── Finance (P&L) ───────────────────────────────────────

export async function getPnL(window: string = 'month'): Promise<PnL> {
  const response = await adminAxios.get<PnL>(`/admin/finance/pnl?window=${window}`);
  return response.data;
}

export async function getTrends(days: number = 30): Promise<TrendPoint[]> {
  const response = await adminAxios.get<{ trends: TrendPoint[] }>(`/admin/finance/trends?days=${days}`);
  return response.data.trends;
}

// ─── Account management ──────────────────────────────────

export async function updateUserAccount(
  userId: string,
  // sub_renews_at is nullable: clearing the date is how you remove a renewal.
  fields: Partial<{ subscription_tier: string; free_credits: number; sub_credits: number; addon_credits: number; trial_credits: number; sub_status: string; sub_renews_at: string | null }>
): Promise<void> {
  await adminAxios.put(`/admin/users/${userId}/account`, fields);
}

export async function grantTrial(userId: string, days: number): Promise<void> {
  await adminAxios.post(`/admin/users/${userId}/trial`, { days });
}

export async function resetUserPassword(userId: string, password: string): Promise<void> {
  await adminAxios.post(`/admin/users/${userId}/password`, { password });
}

export async function deleteUser(userId: string): Promise<void> {
  await adminAxios.delete(`/admin/users/${userId}`);
}

export async function getUserPayments(userId: string): Promise<UserPayment[]> {
  const response = await adminAxios.get<{ payments: UserPayment[] }>(`/admin/users/${userId}/payments`);
  return response.data.payments;
}

export async function getUserLedger(userId: string, days: number = 30): Promise<LedgerEntry[]> {
  const response = await adminAxios.get<{ ledger: LedgerEntry[] }>(`/admin/users/${userId}/ledger?days=${days}`);
  return response.data.ledger;
}

// ─── Disputes & refunds ──────────────────────────────────

export async function getDisputes(status?: string): Promise<Dispute[]> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : '';
  const response = await adminAxios.get<{ disputes: Dispute[] }>(`/admin/disputes${qs}`);
  return response.data.disputes;
}

export async function getDisputesSummary(): Promise<DisputesSummary> {
  const response = await adminAxios.get<DisputesSummary>('/admin/disputes/summary');
  return response.data;
}

export async function getDispute(disputeId: string): Promise<DisputeDetail> {
  const response = await adminAxios.get<DisputeDetail>(`/admin/disputes/${disputeId}`);
  return response.data;
}

export async function getUserDisputes(
  userId: string
): Promise<{ disputes: Dispute[]; refunds: Refund[] }> {
  const response = await adminAxios.get<{ disputes: Dispute[]; refunds: Refund[] }>(
    `/admin/users/${userId}/disputes`
  );
  return response.data;
}

// ─── Settings / audit / presence ─────────────────────────

export async function getCosts(): Promise<CostConfig> {
  const response = await adminAxios.get<CostConfig>('/admin/settings/costs');
  return response.data;
}

export async function updateCosts(values: Partial<CostConfig>): Promise<CostConfig> {
  const response = await adminAxios.put<CostConfig>('/admin/settings/costs', values);
  return response.data;
}

export async function getAudit(limit: number = 100): Promise<AuditEntry[]> {
  const response = await adminAxios.get<{ audit: AuditEntry[] }>(`/admin/audit?limit=${limit}`);
  return response.data.audit;
}

export async function getOnline(): Promise<{ count: number; user_ids: string[] }> {
  const response = await adminAxios.get<{ count: number; user_ids: string[] }>('/admin/online');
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
  allowed: boolean;
}

export async function getAdminEligibility(): Promise<{ allowed: boolean }> {
  const response = await adminAxios.get<{ allowed: boolean }>('/admin/auth/eligibility');
  return response.data;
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
  getSystemHealth,
  verifyAdminToken,
  getAdminEligibility,
  // finance
  getPnL,
  getTrends,
  // account management
  updateUserAccount,
  grantTrial,
  resetUserPassword,
  deleteUser,
  getUserPayments,
  getUserLedger,
  // disputes & refunds
  getDisputes,
  getDisputesSummary,
  getDispute,
  getUserDisputes,
  // settings / audit / presence
  getCosts,
  updateCosts,
  getAudit,
  getOnline,
};
