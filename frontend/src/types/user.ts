/** User, auth, and profile-related types. */

export interface User {
  id: string;
  email: string;
  full_name?: string;
  initials?: string;
  avatar_url?: string;
  birthdate?: string;
  gender?: string;
  phone?: string;
  subscription_tier?: string;
  free_credits?: number;
  basic_credits?: number;
  pro_credits?: number;
  trial_ends_at?: string;
  ai_cards_used_today?: number;
  ai_cards_reset_date?: string | null;
  /**
   * Per-service access booleans, populated by /auth/me and /profile/me from
   * `app/services/access_control.py`. Drives frontend upgrade prompts and
   * hidden/disabled buttons for gated features (e.g. Live Coach for Pro).
   * Keys: studio_ai_cards | live_transcription | api_access | credit_bundles | live_coach.
   */
  access_summary?: Record<string, boolean>;
}

export interface AuthContextType {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<any>;
  register: (payload: any) => Promise<any>;
  logout: () => Promise<void>;
  checkAuth: () => Promise<void>;
  refreshUser: () => Promise<void>;
  updateProfile: (data: any) => Promise<any>;
  updateCredits: (credits: { free_credits: number, basic_credits: number, pro_credits: number }) => void;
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
}
