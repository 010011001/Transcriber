import { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Lock } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { useNotificationContext } from '../contexts/NotificationContext';
import { api } from '../lib/api';
import { PLANS, ADDONS, type Tier, type PaidTier } from '../lib/plans';

export default function Pricing() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const { pushLocalNotification } = useNotificationContext();
  const [isProcessing, setIsProcessing] = useState<string | null>(null);
  const cancelledNotified = useRef(false);
  // Cadence is PER CARD, not per page: a buyer comparing monthly Starter
  // against annual Pro should be able to see both at once. Hidden entirely
  // until the annual Dodo products exist, so the toggle can never send
  // someone to a checkout that 400s.
  const [annualBy, setAnnualBy] = useState<Record<PaidTier, boolean>>({
    starter: false, creator: false, pro: false,
  });
  const [annualAvailable, setAnnualAvailable] = useState(false);
  const isAnnual = (t: PaidTier) => annualAvailable && annualBy[t];
  const setCadence = (t: PaidTier, v: boolean) =>
    setAnnualBy((prev) => ({ ...prev, [t]: v }));

  useEffect(() => {
    api.get('/api/payments/config')
      .then((r) => setAnnualAvailable(Boolean(r.data?.annual_available)))
      .catch(() => setAnnualAvailable(false));
  }, []);


  // One place decides what a card shows, so a toggle can't desync the
  // headline price from the plan the button actually buys.
  const priceLabel = (t: PaidTier) =>
    isAnnual(t) ? `$${PLANS[t].priceAnnualMonthly.toFixed(2)}` : PLANS[t].price;
  const periodLabel = (t: PaidTier) => (isAnnual(t) ? '/mo' : '/mo');
  // Savings are derived, never hardcoded: 12 monthly payments vs the annual
  // price. If either price moves, this moves with it.
  const savingPct = (t: PaidTier) =>
    Math.round((1 - PLANS[t].priceAnnual / (PLANS[t].priceMonthly * 12)) * 100);

  const cancelled = new URLSearchParams(window.location.search).get('cancelled');

  // Push notification when payment was cancelled (once only)
  useEffect(() => {
    if (cancelled && user && !cancelledNotified.current) {
      cancelledNotified.current = true;
      pushLocalNotification({
        type: 'credits',
        title: 'Payment cancelled',
        message: 'Your payment was cancelled. No charges were made.',
        link: '/pricing',
      });
    }
  }, [cancelled, user]);

  const handleSubscribe = async (planId: string) => {
    if (!user) {
      navigate('/signin');
      return;
    }

    setIsProcessing(planId);

    try {
      // The backend takes 'pro' or 'pro_annual' — the suffix IS the cadence.
      const wantsAnnual = isAnnual(planId as PaidTier);
      const res = await api.post('/api/payments/checkout/session', {
        pack: wantsAnnual ? `${planId}_annual` : planId
      });

      // Redirect to Dodo checkout page
      window.location.href = res.data.checkout_url;

    } catch (e: any) {
      console.error(e);
      alert('Failed to start checkout. Please try again.');
      setIsProcessing(null);
    }
  };

  const handleAddonPurchase = async (addonId: string) => {
    if (!user) {
      navigate('/signin');
      return;
    }

    // Gate: add-on packs are subscriber-only by product design (backend
    // access_control marks credit_bundles.allow_trial=false). Mirror the
    // policy here so we don't surface a click that would 403.
    const canBuyAddons = user.access_summary?.credit_bundles ?? false;
    if (!canBuyAddons) {
      alert('Add-on credit packs are available for subscribers only. Subscribe to a plan to unlock.');
      return;
    }

    setIsProcessing(addonId);

    try {
      const res = await api.post('/api/payments/checkout/bundle', {
        bundle: addonId
      });
      window.location.href = res.data.checkout_url;
    } catch (e: any) {
      const msg = e.response?.data?.detail?.message || 'Failed to start checkout.';
      alert(msg);
      setIsProcessing(null);
    }
  };


  /** Monthly | Annual pill that lives INSIDE a plan card (Claude-style), so
   *  each plan can be priced independently. Renders nothing until the annual
   *  Dodo products are configured. `dark` styles it for the Creator card. */
  const CadenceToggle = ({ tier, dark = false }: { tier: PaidTier; dark?: boolean }) => {
    if (!annualAvailable) return null;
    const on = isAnnual(tier);
    const base = 'px-2.5 py-1 rounded-full text-[11px] font-bold transition-colors';
    const active = dark ? 'bg-white text-[#5a55d1]' : 'bg-primary text-white';
    const idle = dark ? 'text-white/70 hover:text-white' : 'text-on-surface-variant hover:text-on-surface';
    return (
      <div className="flex items-center gap-1.5 mb-3">
        <div className={`inline-flex items-center gap-0.5 rounded-full p-0.5 ${dark ? 'bg-white/15' : 'bg-surface-container'}`}>
          <button type="button" onClick={() => setCadence(tier, false)} className={`${base} ${!on ? active : idle}`}>Monthly</button>
          <button type="button" onClick={() => setCadence(tier, true)} className={`${base} ${on ? active : idle}`}>Annual</button>
        </div>
        <span className={`text-[11px] font-bold ${dark ? 'text-white/80' : 'text-primary'}`}>
          Save {savingPct(tier)}%
        </span>
      </div>
    );
  };

  // Helper for plan-card CTA. Purely ordinal (free < starter < creator < pro):
  //   - logged out → "Get started free" / "Get started"
  //   - same tier  → "Current plan"
  //   - lower tier than yours → "Included"
  //   - different paid tier → "Switch to X" / "Upgrade to X" (subscription
  //     change is instant: full new pool, new renewal date)
  const ctaFor = (targetTier: Tier) => {
    const order: Record<Tier, number> = { free: 0, starter: 1, creator: 2, pro: 3 };
    const currentTier = (user?.subscription_tier as Tier) || 'free';

    if (!user) {
      return { label: targetTier === 'free' ? 'Get started free' : 'Get started', onClick: () => navigate('/signup') };
    }
    if (currentTier === targetTier) {
      return { label: 'Current plan', onClick: () => navigate('/transcripts') };
    }
    if (targetTier === 'free') {
      return { label: 'Included', onClick: () => {} };
    }
    if (order[targetTier] < order[currentTier]) {
      return { label: 'Included', onClick: () => {} };
    }
    return {
      label: `Upgrade to ${PLANS[targetTier].name} — ${PLANS[targetTier].price}/mo`,
      onClick: () => handleSubscribe(targetTier),
    };
  };

  return (
    <div className="flex-1 flex flex-col bg-background text-on-surface">
      <main className="flex-1 py-12 px-6 flex flex-col items-center">
        <header className="text-center mb-8 mt-8">
          <p className="text-[10px] font-bold text-primary uppercase tracking-widest mb-4">Pricing</p>
          <h1 className="text-4xl md:text-5xl font-extrabold text-on-surface tracking-tight mb-4 font-display">
            Choose the plan for the work you do
          </h1>
          <p className="text-lg text-on-surface-variant max-w-xl mx-auto">
            Personal productivity, professional tools, or business chat. One shared credit balance, with clear access at every level.
          </p>
          {/* Stated up front, not buried in Terms: an EU/UK buyer sees VAT added
              at checkout, and "you advertised $30 and charged me $36" is the
              complaint this one line prevents. */}
          <p className="text-xs text-on-surface-variant/70 mt-3">
            Prices are set in USD and exclude tax. Your local currency, and any VAT,
            GST or sales tax due in your country, are shown at checkout.
          </p>
        </header>

        {cancelled && (
          <div className="bg-yellow-50 border border-yellow-200 rounded-xl p-3 text-center mb-6 max-w-2xl mx-auto w-full">
            <p className="text-sm text-yellow-800">
              Payment cancelled — no charges were made.
            </p>
          </div>
        )}

        <nav aria-label="Paid plan quick comparison" className="grid grid-cols-3 gap-2 w-full max-w-2xl mb-6">
          {(['starter','creator','pro'] as PaidTier[]).map((tier,i)=><a key={tier} href={`#plan-${tier}`} className="rounded-xl border border-outline/30 bg-surface px-3 py-3 text-center hover:border-primary"><span className="block text-xs font-semibold text-on-surface">{['Personal','Professional','Business'][i]}</span><span className="mt-1 block text-lg font-bold text-primary">{priceLabel(tier)}<span className="text-xs font-normal">/mo</span></span><span className="text-[11px] text-on-surface-variant">{PLANS[tier].name}</span></a>)}
        </nav>
        <div className="flex flex-wrap gap-4 justify-center mt-2 mb-6 text-sm text-on-surface-variant">
          <span>⏱ <strong>1 credit = 3 min</strong> of file/URL transcription · <strong>2 min</strong> live</span>
          <span>🆓 <strong>20 free credits/day</strong> (1 hour of file &amp; URL transcription), on every plan</span>
        </div>

        <div className="bg-primary/5 border border-primary/20 rounded-2xl p-4 text-center mb-10 max-w-2xl mx-auto w-full">
          <p className="text-sm font-semibold text-primary">
            ✦ New accounts get a 7-day free trial: 50 credits with every feature unlocked — Studio AI, Live Transcription, translators, Chat Assistant, and API access
          </p>
        </div>

        <div className="w-full max-w-7xl grid md:grid-cols-2 lg:grid-cols-4 gap-6 items-stretch cursor-default">

          {/* Free Plan */}
          <div className="bg-[#fcfcfd] border border-[#e5e7eb] rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 hover:-translate-y-1 hover:shadow-lg">
            <h4 className="text-sm font-bold text-on-surface mb-2">Free</h4>
            <div className="text-4xl font-extrabold text-on-surface tracking-tight mb-2">$0</div>
            <p className="text-xs text-[#9ca3af] font-medium mb-1">20 credits/day (1 hour) — resets daily at noon UTC</p>
            <p className="text-xs text-[#818cf8] font-medium mb-8">Perfect for trying it out</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> File &amp; URL transcription — 1 hour every day
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Studio AI cards during your 7-day trial
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> TXT export
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> 1 concurrent service
              </div>
            </div>
            <button
              onClick={ctaFor('free').onClick}
              className="w-full py-3 text-sm font-semibold text-[#5a55d1] bg-transparent border border-[#c7d2fe] rounded-lg hover:bg-[#e0e7ff] transition-colors"
            >
              {ctaFor('free').label}
            </button>
          </div>

          {/* Starter Plan */}
          <div id="plan-starter" className="scroll-mt-24 bg-[#fcfcfd] border border-[#e5e7eb] rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 hover:-translate-y-1 hover:shadow-lg">
            <h4 className="text-sm font-bold text-on-surface mb-2">{PLANS.starter.name}</h4>
            <CadenceToggle tier="starter" />
            <div className="text-4xl font-extrabold text-on-surface tracking-tight mb-1">{priceLabel('starter')}<span className="text-base font-semibold text-[#9ca3af]">{periodLabel('starter')}</span></div>
            <p className="text-[11px] text-[#9ca3af] mb-2">{isAnnual('starter') ? `billed annually — $${PLANS.starter.priceAnnual}/yr` : 'billed monthly'} · excl. tax</p>
            <p className="text-xs text-on-surface-variant font-medium mb-1">{PLANS.starter.monthlyCredits.toLocaleString()} shared credits/month: up to {PLANS.starter.fileHours} file hours OR {PLANS.starter.liveHours} live hours, or a mix of features. Daily file credits are extra.</p>
            <p className="text-sm text-primary font-semibold mb-6">Personal · recordings, CVs and project questions</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Everything in Free
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant"><span className="text-primary text-xs">✓</span>{PLANS.starter.privateChatsPerMonth} private chat conversations/month using your CV and project knowledge; 1 credit each</div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Live Transcription — real time, 100+ languages
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Live Translator — real-time speech translation
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> 5 AI-assistant preview sessions per week
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> 20 free Studio AI cards per day
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Add-on credit packs (never expire)
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> TXT export · 2 concurrent services
              </div>
            </div>
            <button
              onClick={ctaFor('starter').onClick}
              disabled={isProcessing === 'starter'}
              className="w-full py-3 text-sm font-semibold text-[#5a55d1] bg-transparent border border-[#c7d2fe] rounded-lg hover:bg-[#e0e7ff] transition-colors"
            >
              {ctaFor('starter').label}
            </button>
          </div>

          {/* Creator Plan */}
          <div id="plan-creator" className="scroll-mt-24 relative bg-[#5a55d1] text-white rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 md:-translate-y-2 hover:-translate-y-3 shadow-xl">
            <div className="absolute top-4 left-6 bg-[#ffffff33] text-white text-[10px] font-bold uppercase tracking-widest py-1 px-3 rounded-full backdrop-blur-sm">
              RECOMMENDED
            </div>
            <h4 className="text-sm font-bold text-white mb-2 mt-8">{PLANS.creator.name}</h4>
            <CadenceToggle tier="creator" dark />
            <div className="text-4xl font-extrabold text-white tracking-tight mb-1">{priceLabel('creator')}<span className="text-base font-semibold text-white/60">{periodLabel('creator')}</span></div>
            <p className="text-[11px] text-white/60 mb-2">{isAnnual('creator') ? `billed annually — $${PLANS.creator.priceAnnual}/yr` : 'billed monthly'} · excl. tax</p>
            <p className="text-xs text-white/90 font-medium mb-1">{PLANS.creator.monthlyCredits.toLocaleString()} shared credits/month: up to {PLANS.creator.fileHours} file hours OR {PLANS.creator.liveHours} live hours, or a mix of features. Daily file credits are extra.</p>
            <p className="text-sm text-white font-semibold mb-6">Professional · coaching, translation and automation</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Everything in Starter
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90"><span className="text-white text-xs">✓</span>{PLANS.creator.privateChatsPerMonth} private chat conversations/month; 1 shared credit each</div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Live coaching — Interview, Sales &amp; Discovery included with your paid live minutes
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> TTS Translator — record, translate &amp; speak (1 credit per capture, playback included)
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Public API + webhooks (n8n, Zapier)
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> 50 free Studio AI cards per day
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Early access to new features
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> 3 concurrent services · higher queue priority
              </div>
            </div>
            <button
              onClick={ctaFor('creator').onClick}
              disabled={isProcessing === 'creator'}
              className="w-full py-3 text-sm font-semibold text-[#5a55d1] bg-white rounded-lg hover:bg-gray-50 transition-all shadow-sm"
            >
              {ctaFor('creator').label}
            </button>
          </div>

          {/* Pro Plan */}
          <div id="plan-pro" className="scroll-mt-24 bg-[#fcfcfd] border border-[#e5e7eb] rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 hover:-translate-y-1 hover:shadow-lg">
            <h4 className="text-sm font-bold text-on-surface mb-2">{PLANS.pro.name}</h4>
            <CadenceToggle tier="pro" />
            <div className="text-4xl font-extrabold text-on-surface tracking-tight mb-1">{priceLabel('pro')}<span className="text-base font-semibold text-[#9ca3af]">{periodLabel('pro')}</span></div>
            <p className="text-[11px] text-[#9ca3af] mb-2">{isAnnual('pro') ? `billed annually — $${PLANS.pro.priceAnnual}/yr` : 'billed monthly'} · excl. tax</p>
            <p className="text-xs text-on-surface-variant font-medium mb-1">{PLANS.pro.monthlyCredits.toLocaleString()} shared credits/month: up to {PLANS.pro.fileHours} file hours OR {PLANS.pro.liveHours} live hours, or a mix of features. Daily file credits are extra.</p>
            <p className="text-sm text-primary font-semibold mb-6">Business · website chat and connected actions</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Everything in Creator
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Publish website chat using your business knowledge
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant"><span className="text-primary text-xs">✓</span>Messenger, calendar bookings and business actions</div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant"><span className="text-primary text-xs">✓</span>Private chat has no extra monthly conversation cap; conversations still use your shared credits</div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Full API incl. Chat Assistant endpoints
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> 100 free Studio AI cards per day
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Top queue priority — front of the line
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Up to 7 concurrent services
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Highest API rate limits
              </div>
            </div>
            <button
              onClick={ctaFor('pro').onClick}
              disabled={isProcessing === 'pro'}
              className="w-full py-3 text-sm font-semibold text-white bg-[#5a55d1] rounded-lg hover:brightness-110 transition-colors"
            >
              {ctaFor('pro').label}
            </button>
          </div>

        </div>

        <p className="mt-5 max-w-3xl text-center text-sm text-on-surface-variant">Private chat allowances reset on the first of each calendar month at 00:00 UTC. Each successful new conversation uses 1 shared credit as well as an allowance slot; empty and failed chats use neither. Monthly plan credits renew with your billing cycle; annual plan credits refresh each UTC calendar month. Website chat, Messenger, bookings and Chat API require Pro or an active trial.</p>
        <p className="text-center text-xs text-gray-400 mt-6 max-w-2xl">
          Plans renew automatically — monthly, or yearly if you pick Annual. Either way your monthly credits reset in full each month (unused monthly credits don't roll over).
          Cancel anytime — your plan stays active until the end of the paid period, and add-on credits are yours forever.
        </p>

        {/* Add-on credit packs */}
        <div className="mt-16 w-full">
          <div className="text-center mb-8">
            <span className="text-sm font-semibold text-primary uppercase tracking-wide">
              Ran out mid-month?
            </span>
            <h3 className="text-2xl font-bold mt-2 text-on-surface">Add-on credit packs</h3>
            <p className="text-gray-500 mt-2">
              {user?.access_summary?.credit_bundles
                ? 'For subscribers. Add-on credits never expire — they’re used only after your monthly credits run out.'
                : 'Subscribe to a plan to unlock add-on packs. Add-on credits never expire.'}
            </p>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 max-w-3xl mx-auto">
            {(() => {
              // Add-ons are subscriber-only (matches backend access_control).
              const canBuyAddons = user?.access_summary?.credit_bundles ?? false;
              return ADDONS.map((addon) => (
                <div key={addon.name} className="border border-gray-200 rounded-xl p-4 text-center hover:border-primary transition-colors bg-white">
                  <p className="font-bold text-gray-900">{addon.name}</p>
                  <p className="text-2xl font-bold text-primary mt-1">{addon.price}</p>
                  <p className="text-sm text-gray-500 mt-1">{addon.credits.toLocaleString()} credits</p>
                  <p className="text-xs text-gray-400 mt-1">{addon.fileHours} hrs file · {addon.liveHours} hrs live</p>
                  <p className="text-[11px] font-medium text-primary/80 mt-1">Never expires</p>
                  <p className="text-[10px] text-gray-400">excl. tax</p>
                  {canBuyAddons ? (
                    <button
                      className="mt-3 w-full py-1.5 border border-primary text-primary rounded-lg text-sm font-semibold hover:bg-primary hover:text-white transition-all"
                      onClick={() => handleAddonPurchase(addon.id)}
                    >
                      Buy
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => navigate('/pricing')}
                      title="Subscribe to a plan to buy add-on packs"
                      className="mt-3 w-full py-1.5 border border-outline text-on-surface-variant/70 rounded-lg text-sm font-semibold hover:border-primary hover:text-primary transition-all inline-flex items-center justify-center gap-1"
                    >
                      <Lock size={12} />
                      Subscribe
                    </button>
                  )}
                </div>
              ));
            })()}
          </div>
          <p className="text-center text-xs text-gray-400 mt-4">
            Subscribers only. Your monthly credits are always spent first — add-ons kick in when they run out, and never expire.
          </p>
        </div>

        {/* Per-feature credit rates */}
        <div className="mt-16 w-full max-w-3xl">
          <div className="text-center mb-8">
            <span className="text-sm font-semibold text-primary uppercase tracking-wide">
              Transparent rates
            </span>
            <h3 className="text-2xl font-bold mt-2 text-on-surface">What credits buy</h3>
            <p className="text-gray-500 mt-2">Whole numbers everywhere. No surprises.</p>
          </div>
          <div className="border border-gray-200 rounded-2xl overflow-hidden bg-white">
            {[
              ["Transcription (file & URL)", "1 credit per 3 minutes — daily free credits apply here"],
              ["Live Transcription", "1 credit per 2 minutes"],
              ["AI assistant (Interview, Sales, Discovery)", "FREE — included in every live session (Creator+; 5 previews/week on Starter)"],
              ["Live Translator", "regular live rate — no surcharge"],
              ["TTS Translator", "1 credit per capture — voice playback included"],
              ["Private Chat Assistant (Starter+)", "1 credit per new successful conversation; Starter 50/month, Creator 200/month, Pro no extra conversation cap"],
              ["Website chat, Messenger and Chat API (Pro)", "1 shared credit per conversation; active trial access included"],
              ["Studio AI cards", "free daily allowance (20 / 50 / 100 by plan · 3/day on the free trial · none on Free), then 1 credit per card"],
              ["Transcript translation", "3 credits under 30 min · 6 credits above"],
            ].map(([feature, rate]) => (
              <div key={feature} className="flex flex-col sm:flex-row sm:items-center justify-between gap-1 px-5 py-3 border-b border-gray-100 last:border-b-0">
                <span className="text-sm font-medium text-gray-900">{feature}</span>
                <span className="text-sm text-gray-500">{rate}</span>
              </div>
            ))}
          </div>
        </div>

      </main>
    </div>
  );
}
