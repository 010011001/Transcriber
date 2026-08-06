/** Embeddable Web Assistant (support widget) types. Mirrors app/routes/widget.py. */

export interface WidgetConfig {
  id: string;
  profile_id: string;
  /** Ships in the customer's page source — an identifier, NOT a secret. */
  public_key: string;
  enabled: boolean;
  /** Empty = the widget works nowhere yet. Deliberately not "allow all". */
  allowed_origins: string[];
  /** How visitors may talk to it. Authoritative; voice_enabled is legacy and
   *  kept in step server-side. */
  mode: WidgetMode;
  voice_enabled: boolean;
  store_conversations: boolean;
  daily_conversation_cap: number;
  /** Voice has its own ceiling: a spoken minute costs several times a typed one. */
  voice_daily_cap: number;
  theme: WidgetTheme;
  created_at?: string;
}

/** chat = typing only · voice = speaking only · both = the visitor picks. */
export type WidgetMode = 'chat' | 'voice' | 'both';

export interface WidgetTheme {
  accent?: string;
  position?: 'left' | 'right';
  title?: string;
}

export interface WidgetDailyStat {
  widget_id: string;
  day: string;
  conversations: number;
  messages: number;
  voice_seconds: number;
  /** Replies that read as "I couldn't help" — the most actionable number an
   *  owner gets from a widget that stores no conversation content. */
  unanswered: number;
  credits_used: number;
}

export type WidgetUpdate = Partial<
  Pick<
    WidgetConfig,
    | 'enabled'
    | 'allowed_origins'
    | 'mode'
    | 'voice_enabled'
    | 'store_conversations'
    | 'daily_conversation_cap'
    | 'voice_daily_cap'
    | 'theme'
  >
>;
