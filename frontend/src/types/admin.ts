/** Admin dashboard types. */

export interface OverviewStats {
  total_users: number;
  active_users_today: number;
  total_transcriptions_today: number;
  total_transcriptions_all_time: number;
  cache_hit_rate_today: number;
  total_groq_requests_today: number;
  total_credits_consumed_today: number;
  revenue_today: number;
  revenue_this_month: number;
}

export interface AdminUserRecord {
  id: string;
  email: string;
  full_name: string;
  subscription_tier: string;
  free_credits: number;
  basic_credits: number;
  pro_credits: number;
  total_credits: number;
  last_login_at: string;
  created_at: string;
  total_transcriptions: number;
  total_credits_consumed: number;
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
