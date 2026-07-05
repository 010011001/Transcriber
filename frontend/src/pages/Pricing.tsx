import { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Sparkles, Check, Zap, Lock } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { useNotificationContext } from '../contexts/NotificationContext';
import { api } from '../lib/api';

export default function Pricing() {
  const { user, refreshUser } = useAuth();
  const navigate = useNavigate();
  const { pushLocalNotification } = useNotificationContext();
  const [isProcessing, setIsProcessing] = useState<string | null>(null);
  const cancelledNotified = useRef(false);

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

  const handlePurchase = async (packId: string) => {
    if (!user) {
      navigate('/login');
      return;
    }

    setIsProcessing(packId);

    try {
      const res = await api.post('/api/payments/checkout/session', {
        pack: packId
      });

      // Redirect to Dodo checkout page
      window.location.href = res.data.checkout_url;

    } catch (e: any) {
      console.error(e);
      alert('Failed to start checkout. Please try again.');
      setIsProcessing(null);
    }
  };

  const handleBundlePurchase = async (bundleId: string) => {
    if (!user) {
      navigate('/login');
      return;
    }

    // Gate: bundles are paid-only by product design (Pricing.tsx says
    // "Available for Basic and Pro subscribers"; backend access_control
    // marks credit_bundles.allow_trial=false). Mirror the policy here so
    // we don't surface a click that would 403 for free or trial users.
    const canBuyBundles = user.access_summary?.credit_bundles ?? false;
    if (!canBuyBundles) {
      alert('Credit bundles are available for Basic and Pro members only. Upgrade to unlock.');
      return;
    }

    setIsProcessing(bundleId);

    try {
      const res = await api.post('/api/payments/checkout/bundle', {
        bundle: bundleId
      });
      window.location.href = res.data.checkout_url;
    } catch (e: any) {
      const msg = e.response?.data?.detail?.message || 'Failed to start checkout.';
      alert(msg);
      setIsProcessing(null);
    }
  };

  // Helper for plan-card CTA: returns the right label / onClick for a
  // given target tier (the tier this card sells). The rule is purely
  // ordinal (free < basic < pro):
  //   - logged out → "Get started free" / "Get started"
  //   - same tier  → "Current plan"
  //   - lower tier than yours → "Included" (a paid plan already covers it)
  //   - higher tier than yours → "Upgrade to X — $price"
  // There is no downgrade flow — tier is derived from credit balances, not
  // a switchable subscription.
  const ctaFor = (targetTier: 'free' | 'basic' | 'pro') => {
    const order: Record<'free' | 'basic' | 'pro', number> = { free: 0, basic: 1, pro: 2 };
    const currentTier = (user?.subscription_tier as 'free' | 'basic' | 'pro') || 'free';

    if (!user) {
      // Logged out — invite them to register
      return { label: targetTier === 'free' ? 'Get started free' : `Get started`, onClick: () => navigate('/register') };
    }
    if (currentTier === targetTier) {
      // They're already on this plan — show as such, send them to dashboard
      return { label: 'Current plan', onClick: () => navigate('/transcripts') };
    }
    if (order[targetTier] < order[currentTier]) {
      // Lower tier than the user's current plan → already covered by it.
      return { label: 'Included', onClick: () => {} };
    }
    // Higher tier → upgrade path.
    return { label: `Upgrade to ${targetTier === 'basic' ? 'Basic' : 'Pro'} — ${targetTier === 'basic' ? '$9.99' : '$29.99'}`, onClick: () => handlePurchase(targetTier) };
  };

  return (
    <div className="flex-1 flex flex-col bg-background text-on-surface">
      <main className="flex-1 py-12 px-6 flex flex-col items-center">
        <header className="text-center mb-8 mt-8">
          <p className="text-[10px] font-bold text-primary uppercase tracking-widest mb-4">Pricing</p>
          <h1 className="text-4xl md:text-5xl font-extrabold text-on-surface tracking-tight mb-4 font-display">
            Simple, credit-based pricing
          </h1>
          <p className="text-lg text-on-surface-variant max-w-xl mx-auto">
            Simple credit-based pricing. No subscriptions trapping you. No hidden fees.
          </p>
        </header>

        {cancelled && (
          <div className="bg-yellow-50 border border-yellow-200 rounded-xl p-3 text-center mb-6 max-w-2xl mx-auto w-full">
            <p className="text-sm text-yellow-800">
              Payment cancelled — no charges were made.
            </p>
          </div>
        )}

        <div className="flex gap-6 justify-center mt-4 mb-8 text-sm text-gray-500">
          <span>🆓 Free credits: <strong>1 credit = 10 min</strong></span>
          <span>⭐ Paid credits: <strong>1 credit = 30 min</strong></span>
        </div>

        <div className="bg-primary/5 border border-primary/20 rounded-2xl p-4 text-center mb-10 max-w-2xl mx-auto w-full">
          <p className="text-sm font-semibold text-primary">
            ✦ All new accounts get a 7-day free trial — every feature unlocked, including Studio AI, Live Transcription, translators, Voice AI, and API access
          </p>
        </div>

        <div className="w-full max-w-5xl grid md:grid-cols-3 gap-6 items-stretch cursor-default">
          
          {/* Free Plan */}
          <div className="bg-[#fcfcfd] border border-[#e5e7eb] rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 hover:-translate-y-1 hover:shadow-lg">
            <h4 className="text-sm font-bold text-on-surface mb-2">Free Plan</h4>
            <div className="text-4xl font-extrabold text-on-surface tracking-tight mb-2">$0</div>
            <p className="text-xs text-[#9ca3af] font-medium mb-1">5 credits/day — resets daily at noon UTC</p>
            <p className="text-xs text-[#818cf8] font-medium mb-8">Perfect for trying it out</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Transcription (videos up to any length)
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> 1 credit = 10 min of audio
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> 5 free credits every day
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> TXT export
              </div>
            </div>
            <button
              onClick={ctaFor('free').onClick}
              className="w-full py-3 text-sm font-semibold text-[#5a55d1] bg-transparent border border-[#c7d2fe] rounded-lg hover:bg-[#e0e7ff] transition-colors"
            >
              {ctaFor('free').label}
            </button>
          </div>

          {/* Basic Plan */}
          <div className="relative bg-[#5a55d1] text-white rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 md:-translate-y-2 hover:-translate-y-3 shadow-xl">
            <div className="absolute top-4 left-6 bg-[#ffffff33] text-white text-[10px] font-bold uppercase tracking-widest py-1 px-3 rounded-full backdrop-blur-sm">
              MOST POPULAR
            </div>
            <h4 className="text-sm font-bold text-white mb-2 mt-8">Basic Plan</h4>
            <div className="text-4xl font-extrabold text-white tracking-tight mb-2">$9.99</div>
            <p className="text-xs text-white/70 font-medium mb-1">100 credits + 5 free credits/day + 10 free daily Studio AI cards</p>
            <p className="text-xs text-[#a5b4fc] font-medium mb-8">Best for individuals & creators</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Everything in Free Plan
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> 1 credit = 30 min of audio (paid credits)
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> 100 credits included (30 days)
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> 10 free Studio AI cards every day
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Studio AI cards — summaries, action items, Q&A
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Live Transcription
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Live Translator — real-time speech translation
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> TTS Translator — record, translate & speak
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Credit top-up bundles
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> API access for automation (n8n, Zapier)
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> All export formats
              </div>
            </div>
            <button
              onClick={ctaFor('basic').onClick}
              className="w-full py-3 text-sm font-semibold text-[#5a55d1] bg-white rounded-lg hover:bg-gray-50 transition-all shadow-sm"
            >
              {ctaFor('basic').label}
            </button>
          </div>

          {/* Pro Plan */}
          <div className="bg-[#fcfcfd] border border-[#e5e7eb] rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 hover:-translate-y-1 hover:shadow-lg">
            <h4 className="text-sm font-bold text-on-surface mb-2">Pro Plan</h4>
            <div className="text-4xl font-extrabold text-on-surface tracking-tight mb-2">$29.99</div>
            <p className="text-xs text-[#9ca3af] font-medium mb-1">300 credits + 5 free credits/day + 20 free daily Studio AI cards</p>
            <p className="text-xs text-[#818cf8] font-medium mb-8">For teams and power users</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Everything in Basic Plan
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> 300 credits included (30 days)
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> 20 free Studio AI cards every day
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Priority processing
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Higher rate limits on API
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> AI assistance — Interview, Sales & Discovery Call
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Voice AI — your own configurable AI voice agent
              </div>
            </div>
            <button
              onClick={ctaFor('pro').onClick}
              className="w-full py-3 text-sm font-semibold text-white bg-[#5a55d1] rounded-lg hover:brightness-110 transition-colors"
            >
              {ctaFor('pro').label}
            </button>
          </div>
          
        </div>

        {/* Credit Top-up Bundles */}
        <div className="mt-16 w-full">
          <div className="text-center mb-8">
            <span className="text-sm font-semibold text-primary uppercase tracking-wide">
              Need more credits?
            </span>
            <h3 className="text-2xl font-bold mt-2 text-on-surface">Credit top-up bundles</h3>
            <p className="text-gray-500 mt-2">
              {user?.access_summary?.credit_bundles
                ? 'Available for Basic and Pro subscribers. Credits never expire.'
                : 'Upgrade to Basic or Pro to unlock bundles. Credits never expire.'}
            </p>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 max-w-3xl mx-auto">
            {(() => {
              // Bundles are paid-only (matches Pricing copy + backend access_control).
              // Reflect this in the button so free / trial users see a clear gate.
              const canBuyBundles = user?.access_summary?.credit_bundles ?? false;
              return [
                { name: "Starter", credits: 25, price: "$3", id: "starter" },
                { name: "Standard", credits: 60, price: "$6", id: "standard" },
                { name: "Plus", credits: 100, price: "$10", id: "plus" },
                { name: "Bulk", credits: 500, price: "$45", id: "bulk" },
              ].map((bundle) => (
                <div key={bundle.name} className="border border-gray-200 rounded-xl p-4 text-center hover:border-primary transition-colors bg-white">
                  <p className="font-bold text-gray-900">{bundle.name}</p>
                  <p className="text-2xl font-bold text-primary mt-1">{bundle.price}</p>
                  <p className="text-sm text-gray-500 mt-1">{bundle.credits} credits</p>
                  {canBuyBundles ? (
                    <button
                      className="mt-3 w-full py-1.5 border border-primary text-primary rounded-lg text-sm font-semibold hover:bg-primary hover:text-white transition-all"
                      onClick={() => handleBundlePurchase(bundle.id)}
                    >
                      Buy
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => navigate('/pricing')}
                      title="Upgrade to Basic or Pro to buy bundles"
                      className="mt-3 w-full py-1.5 border border-outline text-on-surface-variant/70 rounded-lg text-sm font-semibold hover:border-primary hover:text-primary transition-all inline-flex items-center justify-center gap-1"
                    >
                      <Lock size={12} />
                      Upgrade
                    </button>
                  )}
                </div>
              ));
            })()}
          </div>
          <p className="text-center text-xs text-gray-400 mt-4">
            Basic and Pro subscribers only. Credits stack with your plan.
          </p>
        </div>

        {/* Per-feature credit rates */}
        <div className="mt-16 w-full max-w-3xl">
          <div className="text-center mb-8">
            <span className="text-sm font-semibold text-primary uppercase tracking-wide">
              Transparent rates
            </span>
            <h3 className="text-2xl font-bold mt-2 text-on-surface">What credits buy</h3>
            <p className="text-gray-500 mt-2">Every feature has a clear credit rate — no surprises.</p>
          </div>
          <div className="border border-gray-200 rounded-2xl overflow-hidden bg-white">
            {[
              ["Transcription (file & URL)", "1 free credit = 10 min · 1 paid credit = 30 min"],
              ["Live Transcription", "1 paid credit = 30 min — free credits apply only during your trial"],
              ["Live AI mode (Assistant or Live Translator)", "+0.5 credits per session — waived while free daily credits last"],
              ["Text translation", "0.5 credits per translation"],
              ["TTS Translator voice playback", "0.5 paid credits per playback — recording & text translation free"],
              ["Voice AI conversation", "1 paid credit per 15 minutes"],
              ["Studio AI custom analysis", "0.5 credits under 30 min · 1 credit above"],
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
