/** Admin dashboard types. */

export interface OverviewStats {
  total_users: number;
  total_transcriptions_all_time: number;
  revenue_today: number;
  jobs_today_payments: number;
  net_profit_today: number;
  margin_pct: number;
  online_now: number;
  signups_today: number;
  active_users_24h: number;
  failed_jobs_today: number;
  banned_keys: number;
}

export interface AdminUserRecord {
  id: string;
  email: string;
  full_name: string;
  subscription_tier: string;
  sub_status?: string;
  sub_renews_at?: string | null;
  free_credits: number;
  sub_credits: number;
  addon_credits: number;
  trial_credits: number;
  total_credits: number;
  suspended?: boolean;
  online?: boolean;
  last_login_at: string;
  created_at: string;
  total_transcriptions: number;
  total_credits_consumed: number;
}

// ─── Finance (P&L) ───────────────────────────────────

export interface PnL {
  window: string;
  revenue: number;
  revenue_breakdown: { plans: number; bundles: number };
  expenses: number;
  expense_breakdown: { stripe_fees: number; groq: number; ollama: number; infra: number };
  net_profit: number;
  margin_pct: number;
  payment_count: number;
  refunds_warning: { count: number; amount: number };
  rates_set: boolean;
}

export interface TrendPoint {
  date: string;
  revenue: number;
  expenses: number;
  profit: number;
}

// ─── Dispute view ────────────────────────────────────

export interface LedgerEntry {
  delta: number;
  reason: string;
  balance_after: number | null;
  metadata: Record<string, unknown> | null;
  created_at: string;
}

export interface UserPayment {
  created_at: string;
  label: string;
  amount_usd: number;
  status: string;
  provider_event_id: string | null;
  provider_session_id?: string | null;   // Dodo payment id — used to highlight a disputed charge
  payment_provider: string | null;
  type: string;
}

// ─── Disputes & refunds ──────────────────────────────

export interface Dispute {
  id?: string;
  dispute_id: string;
  payment_id: string | null;
  user_id: string | null;
  user_email: string | null;
  amount: number | null;
  currency: string | null;
  reason: string | null;
  stage: string | null;
  status: string;   // opened|challenged|won|lost|accepted|cancelled|expired
  opened_at: string | null;
  resolved_at: string | null;
  created_at: string;
  raw?: Record<string, unknown> | null;
}

export interface Refund {
  refund_id: string;
  payment_id: string | null;
  amount: number | null;
  currency: string | null;
  reason: string | null;
  status: string;
  created_at: string;
}

export interface DisputeUser {
  id: string;
  email: string;
  full_name: string | null;
  subscription_tier: string;
  sub_status: string | null;
  suspended: boolean | null;
  free_credits: number;
  sub_credits: number;
  addon_credits: number;
  trial_credits: number;
  created_at: string;
  last_login_at: string | null;
}

export interface DisputeDetail {
  dispute: Dispute;
  user: DisputeUser | null;
  payments: UserPayment[];
  ledger: LedgerEntry[];
  refunds: Refund[];
  other_disputes: Dispute[];
}

export interface DisputesSummary {
  disputes: { total: number; open: number; won: number; lost: number; amount_at_risk: number };
  refunds: { count: number; amount: number };
}

// ─── Settings ────────────────────────────────────────

export interface CostConfig {
  stripe_pct: number;
  stripe_flat: number;
  groq_usd_per_1k_tokens: number;
  ollama_usd_per_1k_tokens: number;
  monthly_infra_usd: number;
}

export interface AuditEntry {
  id: number;
  admin_email: string;
  action: string;
  target_user_id: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  created_at: string;
}

export interface UsersResponse {
  users: AdminUserRecord[];
  total: number;
  page: number;
  pages: number;
}

export interface Transcription {
  id: string;
  user_email: string;
  source_type: string;
  source_name: string;
  status: string;
  from_cache: boolean;
  groq_tokens: number;
  duration_seconds: number;
  created_at: number;
  completed_at: number;
}

export interface TranscriptionsResponse {
  transcriptions: Transcription[];
  total: number;
  page: number;
  pages: number;
}

// ─── Shared Pool Key Detail ──────────────────────────

export interface PoolKeyDetail {
  label: string;
  requests_this_minute: number;
  requests_today: number;
  requests_this_week: number;
  requests_this_month: number;
  requests_last_month: number;
  weekly_usage_pct: number;
  total_lifetime_requests: number;
  is_cooling: boolean;
  cooldown_until: number;
  banned: boolean;
  ban_reason: string;
  last_health_check: number;
}

export interface PoolStatus {
  total_keys: number;
  available_keys: number;
  cooling_keys: number;
  banned_keys: number;
  total_weekly_requests: number;
  max_weekly_capacity: number;
  overall_weekly_pct: number;
  total_monthly_requests: number;
  total_last_month_requests: number;
  keys: PoolKeyDetail[];
}

// ─── Groq Pool ───────────────────────────────────────

export interface GroqKeyStatus {
  label: string;
  requests_this_minute: number;
  requests_today: number;
  is_cooling: boolean;
  cooldown_until: number;
}

export interface GroqPoolResponse {
  groq_pool: PoolStatus;
}

// ─── Ollama Pool ─────────────────────────────────────

export interface OllamaPoolResponse {
  ollama_pool: PoolStatus;
}

// ─── Health Check ────────────────────────────────────

export interface HealthCheckResult {
  label: string;
  status: string;
  banned: boolean;
  ban_reason: string;
}

export interface HealthCheckResponse {
  results: HealthCheckResult[];
}

// ─── Other Stats ─────────────────────────────────────

export interface CacheStats {
  total_cached_videos: number;
  cache_hits_today: number;
  cache_hits_all_time: number;
  top_10_videos: Array<{
    source_url: string;
    source_name: string;
    hit_count: number;
    created_at: string;
  }>;
  estimated_tokens_saved: number;
  estimated_cost_saved_usd: number;
}

export interface RevenueStats {
  basic_pack_sales_today: number;
  pro_pack_sales_today: number;
  revenue_today: number;
  revenue_this_month: number;
  credits_issued_free_today: number;
  credits_purchased_today: number;
  credits_consumed_today: number;
}

export interface SystemStats {
  api_status: string;
  redis_queue_size: number;
  active_tasks: number;
  worker_count: number;
  disk_usage_gb: number;
  disk_total_gb: number;
  disk_percent_used: number;
  supabase_status: string;
}
