/**
 * Single source of truth for plan/add-on facts shown in the UI.
 *
 * Mirrors the backend's app/services/tiers.py + payments.py PLANS/ADDONS.
 * If a price or credit amount changes, change it HERE (and in the backend
 * config + Dodo dashboard) — Pricing, Home, PaymentSuccess, Profile and
 * AppLayout all render from this file, so they can no longer drift apart.
 *
 * Rates (2026-07-31 rev 6 — the CENT CREDIT): 1 credit = $0.01 exactly on
 * every tier. 1 credit = 3 min of file/URL, 2 min of live; private chat costs 1 credit
 * per successful new conversation. Tiers are priced at round dollars so the
 * equivalence holds.
 */

export type PaidTier = 'starter' | 'creator' | 'pro';
export type Tier = 'free' | PaidTier;

export interface PlanInfo {
  id: PaidTier;
  name: string;
  price: string;        // "$30"
  priceMonthly: number; // 30
  // Annual = 2 months free. Same MONTHLY credit pool — paying yearly buys 12
  // monthly pools, not one 12x pool (see db/migrations/27).
  priceAnnual: number;      // 300
  priceAnnualMonthly: number; // 8.33 — what the annual plan works out to per month
  monthlyCredits: number;
  cardsPerDay: number;
  concurrent: number;
  fileHours: number;    // monthlyCredits × 3 min
  liveHours: number;    // monthlyCredits × 2 min
  privateChatsPerMonth: number | null; // UTC calendar-month allowance; each uses one shared credit
}

export const PLANS: Record<PaidTier, PlanInfo> = {
  starter: {
    id: 'starter', name: 'Starter', price: '$10', priceMonthly: 10,
    priceAnnual: 100, priceAnnualMonthly: 8.33,
    monthlyCredits: 1000, cardsPerDay: 20, concurrent: 2,
    fileHours: 50, liveHours: 33,
    privateChatsPerMonth: 50,
  },
  creator: {
    id: 'creator', name: 'Creator', price: '$20', priceMonthly: 20,
    priceAnnual: 200, priceAnnualMonthly: 16.66,
    monthlyCredits: 2000, cardsPerDay: 50, concurrent: 3,
    fileHours: 100, liveHours: 66,
    privateChatsPerMonth: 200,
  },
  pro: {
    id: 'pro', name: 'Pro', price: '$30', priceMonthly: 30,
    priceAnnual: 300, priceAnnualMonthly: 25,
    monthlyCredits: 3000, cardsPerDay: 100, concurrent: 7,
    fileHours: 150, liveHours: 100,
    privateChatsPerMonth: null,
  },
};

// Keep the landing-page summary and full pricing page on the same package copy.
export const PLAN_POSITIONING: Record<PaidTier, string> = {
  starter: 'Personal · recordings, CVs and project questions',
  creator: 'Professional · coaching, translation and automation',
  pro: 'Business · website chat and connected actions',
};

export function sharedCreditsDescription(tier: PaidTier): string {
  const plan = PLANS[tier];
  return `${plan.monthlyCredits.toLocaleString()} shared credits/month: up to ${plan.fileHours} file hours OR ${plan.liveHours} live hours, or a mix of features. Daily file credits are extra.`;
}

export function privateChatDescription(tier: PaidTier): string {
  const limit = PLANS[tier].privateChatsPerMonth;
  return limit === null
    ? 'Private chat has no extra monthly conversation cap; conversations still use your shared credits'
    : `${limit} private chat conversations/month using your CV and project knowledge; 1 credit each`;
}

/**
 * Maximum upload size.
 *
 * MUST match R2_MAX_UPLOAD_MB in the backend environment — the backend is the
 * real enforcement (the byte count is signed into the presigned R2 URL, so R2
 * itself refuses anything larger). This constant exists so the browser's
 * courtesy check and every sentence quoting a limit come from one place.
 *
 * Before 2026-08-20 there were four disagreeing numbers: 1500 in the
 * environment, 700 in the code default, 1500 hardcoded in r2Upload.ts, and
 * "500 MB" printed across the marketing pages, the API docs and an error
 * message that said 1.5 GB. tests/unit/test_upload_limit_consistency.py fails
 * if this drifts from the backend again.
 */
const MAX_UPLOAD_MB = 1024;

export const UPLOAD = {
  maxMb: MAX_UPLOAD_MB,
  maxBytes: MAX_UPLOAD_MB * 1024 * 1024,
  /** "1 GB" / "700 MB" — whatever reads naturally for the current value. */
  label: MAX_UPLOAD_MB >= 1024 && MAX_UPLOAD_MB % 1024 === 0
    ? `${MAX_UPLOAD_MB / 1024} GB`
    : `${MAX_UPLOAD_MB} MB`,
} as const;

export const FREE_TIER = {
  dailyCredits: 20,      // file/URL only, resets daily at noon UTC
  dailyFileMinutes: 60,  // 20 credits × 3 min — still one hour a day
  cardsPerDay: 0,        // 2026-07-20: free gets NO complimentary Studio AI cards
  concurrent: 1,
};

export const TRIAL = {
  days: 7,
  credits: 50,           // welcome pass, all services
  cardsPerDay: 3,        // an ACTIVE trial keeps a daily Studio AI allowance
};

/**
 * What each action costs, in credits. Mirrors the backend config — change BOTH
 * (app/config/__init__.py) or the Help page starts lying to users, which is the
 * exact drift that produced the "2 credits per card" and "PDF/SRT export" bugs.
 *   fileMinutesPerCredit  -> FILE_CREDIT_UNIT_MINUTES
 *   liveMinutesPerCredit  -> CREDIT_UNIT_MINUTES
 *   voice*                -> VOICE_AGENT_CREDITS_PER_BLOCK / _BLOCK_MINUTES
 *   ttsCapture            -> TTS_CAPTURE_CREDIT_COST
 *   cardOverflow          -> AI_CARD_OVERFLOW_COST
 *   translate*            -> tiered price in routes/generate.py
 */
export const RATES = {
  fileMinutesPerCredit: 3,
  liveMinutesPerCredit: 2,
  voiceCreditsPerBlock: 12,
  voiceBlockMinutes: 3,
  ttsCapture: 1,
  cardOverflow: 1,
  translateShort: 3,
  translateLong: 6,
  translateThresholdMinutes: 30,
};

/** Hard limits users actually run into. Mirrors backend config + UI guards. */
export const LIMITS = {
  // Two DIFFERENT ceilings — don't conflate them:
  webUploadGB: 20,           // in-app upload; large files chunk automatically (Transcripts.tsx)
  apiUploadMB: 500,          // direct POST /api/v1/transcribe/file (MAX_FILE_SIZE_MB)
  liveMaxHours: 2,           // LIVE_MAX_DURATION_SEC (7200)
  knowledgeChars: 8000,      // SECTION_CONTENT_MAX (Assistant.tsx)
  cvMaxMB: 5,                // CV upload guard
  knowledgeLibrary: { fileMB: 5, batchFiles: 100, batchMB: 20, documents: 1000, accountMB: 50 }, // knowledge_library service/routes + migration 38
  starterCoachPreviews: 5,   // STARTER_COACH_PREVIEWS_PER_WEEK (per ISO week)
  dailyResetUtcHour: 12,     // free credits + Studio AI cards reset at noon UTC
  apiPerMinute: { creator: 10, pro: 20 },   // tiers.TIER_MATRIX api_rpm
  apiPerDay: { creator: 100, pro: 200 },    // tiers.TIER_MATRIX api_rpd
};

export interface AddonInfo {
  id: string;
  name: string;
  credits: number;
  price: string;
  fileHours: number;  // credits × 3 min
  liveHours: number;  // credits × 2 min
}

/** One-time add-on packs — subscriber-only, credits never expire.
 * Copy mirrors the Dodo checkout descriptions. */
export const ADDONS: AddonInfo[] = [
  { id: 'boost',    name: 'Boost',    credits: 400,  price: '$5',  fileHours: 20,  liveHours: 13 },
  { id: 'standard', name: 'Standard', credits: 900,  price: '$10', fileHours: 45,  liveHours: 30 },
  { id: 'plus',     name: 'Plus',     credits: 2400, price: '$25', fileHours: 120, liveHours: 80 },
  { id: 'mega',     name: 'Mega',     credits: 5000, price: '$50', fileHours: 250, liveHours: 166 },
];


/** Lowest paid tier that grants each gated service. Mirrors
 *  access_control.SERVICE_POLICY on the backend — change BOTH. */
export const SERVICE_MIN_TIER: Record<string, PaidTier> = {
  live_transcription: 'starter',
  live_coach: 'starter',
  credit_bundles: 'starter',
  tts_translator: 'creator',
  api_access: 'creator',
  voice_agent: 'pro',
  chat_assistant: 'starter',
  website_assistant: 'pro',
  business_actions: 'pro',
  messenger: 'pro',
};

const SERVICE_NAME: Record<string, string> = {
  live_transcription: 'Live Transcription',
  live_coach: 'The AI Assistant',
  credit_bundles: 'Add-on credit packs',
  tts_translator: 'TTS Translator',
  api_access: 'API access',
  voice_agent: 'Chat Assistant',
  chat_assistant: 'Chat Assistant',
  website_assistant: 'Website Chat Assistant',
  business_actions: 'Business actions and bookings',
  messenger: 'Messenger',
};

/**
 * What a locked user needs, phrased against the plan they ALREADY hold.
 *
 * A Starter subscriber told "paid plan required" has every right to be
 * confused — they are paying. So the badge names the specific tier that
 * unlocks it, and only a free user (for a service any paid plan grants)
 * sees the generic "Paid plan".
 */
export function planGate(service: string, currentTier?: string) {
  const need = SERVICE_MIN_TIER[service] ?? 'starter';
  const onPaid = currentTier === 'starter' || currentTier === 'creator' || currentTier === 'pro';
  const generic = need === 'starter' && !onPaid;
  const planName = PLANS[need].name;
  return {
    need,
    /** Compact label for a chip or inline row: "Pro plan required". */
    badge: generic ? 'Paid plan required' : `${planName} plan required`,
    /** Full sentence for a lock panel. */
    sentence: generic
      ? `${SERVICE_NAME[service] ?? 'This feature'} is available on any paid plan.`
      : `${SERVICE_NAME[service] ?? 'This feature'} is available on the ${planName} plan${need === 'creator' ? ' and Pro' : ''}.`,
    /** Button text. */
    cta: generic ? 'Upgrade' : `Upgrade to ${planName}`,
  };
}

/** Daily Studio AI card allowance for any tier value.
 *  Free is 0 — pass `hasActiveTrial` so a trial account still shows its
 *  allowance (mirrors user_service.card_daily_allowance on the backend). */
export function cardsPerDay(tier: string | undefined, hasActiveTrial = false): number {
  if (tier === 'starter' || tier === 'creator' || tier === 'pro') {
    return PLANS[tier].cardsPerDay;
  }
  return hasActiveTrial ? TRIAL.cardsPerDay : FREE_TIER.cardsPerDay;
}

/** True while a free account's 7-day welcome trial is still running. */
export function isTrialActive(user: { subscription_tier?: string; trial_ends_at?: string | null } | null | undefined): boolean {
  if (!user || user.subscription_tier !== 'free') return false;
  if (!user.trial_ends_at) return false;
  return new Date(user.trial_ends_at) > new Date();
}

/** Monthly plan credits for any tier value (0 for free/unknown). */
export function monthlyCredits(tier: string | undefined): number {
  if (tier === 'starter' || tier === 'creator' || tier === 'pro') {
    return PLANS[tier].monthlyCredits;
  }
  return 0;
}
