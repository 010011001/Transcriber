/** User, auth, and profile-related types. */

export interface User {
  id: string;
  email: string;
  full_name?: string;
  initials?: string;
  avatar_url?: string;
  birthdate?: string;
  phone?: string;
  /** The business's timezone, and where it came from. Decides what "tomorrow
   *  at 2pm" resolves to when the assistant books an appointment. */
  timezone?: string;
  timezone_source?: 'user' | 'calcom' | 'browser' | 'default';
  /** Auth redesign: drives the RequireOnboarding guard + Linked accounts. */
  profile_completed?: boolean;
  terms_accepted?: boolean;
  provider?: string; // PRIMARY provider: "email" | "google"
  providers?: string[]; // ALL linked providers, e.g. ["email","google"] — use this for "is Google linked"
  created_at?: string;  // account creation timestamp — drives "Member since"
  subscription_tier?: string;
  free_credits?: number;
  /** 2026-07-16 pool model: monthly subscription / never-expiring add-on /
   * 7-day trial welcome pass. (basic/pro pools retired.) */
  sub_credits?: number;
  addon_credits?: number;
  trial_credits?: number;
  sub_status?: string;      // none|active|cancelled|past_due|grandfathered|expired
  sub_renews_at?: string;   // subscription credits reset in full at this date
  coach_previews_used?: number; // Starter: AI-assistant previews used this week
  trial_ends_at?: string;
  ai_cards_used_today?: number;
  ai_cards_reset_date?: string | null;
  /**
   * Per-service access booleans, populated by /auth/me and /profile/me from
   * `app/services/access_control.py` (user_access_summary — one key per Service).
   * Drives frontend upgrade prompts and hidden/disabled buttons for gated
   * features. Note the tiers differ per key — gate each feature on ITS OWN key:
   *   studio_ai_cards   — every tier (daily allowance)
   *   live_transcription — starter/creator/pro + trial
   *   live_coach        — starter/creator/pro + trial (AI assistant CRUD)
   *   credit_bundles    — starter/creator/pro (no trial)
   *   api_access        — creator/pro + trial
   *   tts_translator    — creator/pro + trial
   *   voice_agent       — pro + trial
   */
  access_summary?: Record<string, boolean>;
}

export interface AuthContextType {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<any>;
  signinStart: (email: string) => Promise<any>;
  register: (payload: { email: string; terms_accepted: boolean }) => Promise<any>;
  resendVerification: (email: string) => Promise<void>;
  completeOnboarding: (data: { birthdate: string; full_name?: string; password?: string }) => Promise<any>;
  logout: () => Promise<void>;
  checkAuth: () => Promise<void>;
  refreshUser: () => Promise<void>;
  updateProfile: (data: any) => Promise<any>;
  updateCredits: (credits: { free_credits: number, sub_credits: number, addon_credits: number, trial_credits?: number }) => void;
  forgotPassword: (email: string) => Promise<void>;
  changePassword: (password: string) => Promise<void>;
  deleteAccount: () => Promise<void>;
}

export interface AdminUser {
  email: string;
}

export interface AdminContextType {
  adminUser: AdminUser | null;
  adminLoading: boolean;
  adminLogin: (username: string, password: string) => Promise<any>;
  adminLogout: () => void;
  isAdminAuthenticated: boolean;
  isAdminEligible: boolean;
}
