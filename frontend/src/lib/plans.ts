/**
 * Single source of truth for plan/add-on facts shown in the UI.
 *
 * Mirrors the backend's app/services/tiers.py + payments.py PLANS/ADDONS.
 * If a price or credit amount changes, change it HERE (and in the backend
 * config + Dodo dashboard) — Pricing, Home, PaymentSuccess, Profile and
 * AppLayout all render from this file, so they can no longer drift apart.
 *
 * Rates (2026-07-30 rev 4): 1 credit = 5 min of file/URL transcription,
 * 3 min of live; Voice AI 2 credits / 3-min block.
 */

export type PaidTier = 'starter' | 'creator' | 'pro';
export type Tier = 'free' | PaidTier;

export interface PlanInfo {
  id: PaidTier;
  name: string;
  price: string;        // "$9.99"
  priceMonthly: number; // 9.99
  // Annual = 2 months free. Same MONTHLY credit pool — paying yearly buys 12
  // monthly pools, not one 12x pool (see db/migrations/27).
  priceAnnual: number;      // 99.90
  priceAnnualMonthly: number; // 8.33 — what the annual plan works out to per month
  monthlyCredits: number;
  cardsPerDay: number;
  concurrent: number;
  fileHours: number;    // monthlyCredits × 5 min
  liveHours: number;    // monthlyCredits × 3 min
}

export const PLANS: Record<PaidTier, PlanInfo> = {
  starter: {
    id: 'starter', name: 'Starter', price: '$9.99', priceMonthly: 9.99,
    priceAnnual: 99.90, priceAnnualMonthly: 8.33,
    monthlyCredits: 600, cardsPerDay: 20, concurrent: 2,
    fileHours: 50, liveHours: 30,
  },
  creator: {
    id: 'creator', name: 'Creator', price: '$19.99', priceMonthly: 19.99,
    priceAnnual: 199.90, priceAnnualMonthly: 16.66,
    monthlyCredits: 1300, cardsPerDay: 50, concurrent: 3,
    fileHours: 108, liveHours: 65,
  },
  pro: {
    id: 'pro', name: 'Pro', price: '$29.99', priceMonthly: 29.99,
    priceAnnual: 299.90, priceAnnualMonthly: 24.99,
    monthlyCredits: 2000, cardsPerDay: 100, concurrent: 7,
    fileHours: 166, liveHours: 100,
  },
};

export const FREE_TIER = {
  dailyCredits: 12,      // file/URL only, resets daily at noon UTC
  dailyFileMinutes: 60,  // 12 credits × 5 min — same hour/day as the old 6 × 10
  cardsPerDay: 0,        // 2026-07-20: free gets NO complimentary Studio AI cards
  concurrent: 1,
};

export const TRIAL = {
  days: 7,
  credits: 30,           // welcome pass, all services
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
  fileMinutesPerCredit: 5,
  liveMinutesPerCredit: 3,
  voiceCreditsPerBlock: 2,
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
  fileHours: number;  // credits × 5 min
  liveHours: number;  // credits × 3 min
}

/** One-time add-on packs — subscriber-only, credits never expire.
 * Copy mirrors the Dodo checkout descriptions. */
export const ADDONS: AddonInfo[] = [
  { id: 'boost',    name: 'Boost',    credits: 150,  price: '$3',  fileHours: 12.5, liveHours: 7.5 },
  { id: 'standard', name: 'Standard', credits: 360,  price: '$6',  fileHours: 30,   liveHours: 18 },
  { id: 'plus',     name: 'Plus',     credits: 600,  price: '$10', fileHours: 50,   liveHours: 30 },
  { id: 'mega',     name: 'Mega',     credits: 2700, price: '$45', fileHours: 225,  liveHours: 135 },
];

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
