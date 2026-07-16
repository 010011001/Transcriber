import { useEffect, useState, useRef } from 'react';
import { useSearchParams, useNavigate } from 'react-router-dom';
import { CheckCircle, Loader2 } from 'lucide-react';
import { api } from '../lib/api';
import { useAuth } from '../contexts/AuthContext';
import { useNotificationContext } from '../contexts/NotificationContext';

export default function PaymentSuccess() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { refreshUser } = useAuth();
  const { pushLocalNotification } = useNotificationContext();
  const [status, setStatus] = useState<'verifying' | 'success' | 'error'>('verifying');
  const [message, setMessage] = useState('');
  const hasVerified = useRef(false);

  useEffect(() => {
    if (hasVerified.current) return;
    hasVerified.current = true;

    // Dodo appends ?payment_id=...&status=... to the checkout return_url.
    const paymentId = searchParams.get('payment_id');
    // 2026-07-16: ?sub= for subscription plans, ?addon= for credit packs
    // (?pack= / ?bundle= kept for checkouts started before the redeploy).
    const pack = searchParams.get('sub') || searchParams.get('pack');
    const bundle = searchParams.get('addon') || searchParams.get('bundle');

    if (!paymentId) {
      navigate('/pricing');
      return;
    }

    const verify = async () => {
      try {
        const res = await api.get(`/api/payments/verify/${paymentId}`);
        if (res.data.paid) {
          await refreshUser();
          setStatus('success');

          if (pack) {
            const planInfo: Record<string, { credits: number; label: string }> = {
              starter: { credits: 600, label: 'Starter Plan' },
              creator: { credits: 1300, label: 'Creator Plan' },
              pro: { credits: 2000, label: 'Pro Plan' },
            };
            const info = planInfo[pack] || { credits: 0, label: 'Subscription' };
            setMessage(
              `Welcome to ${info.label.split(' ')[0]}! ${info.credits.toLocaleString()} monthly credits are now active — they reset in full every renewal.`
            );
            pushLocalNotification({
              type: 'subscription',
              title: `${info.label} activated`,
              message: `Your ${info.label} is active with ${info.credits.toLocaleString()} monthly credits. Auto-renews monthly — cancel anytime.`,
              link: '/profile',
              dedup_key: paymentId,
            });
          } else if (bundle) {
            const addonInfo: Record<string, { credits: number; label: string; price: string }> = {
              boost: { credits: 150, label: 'Boost Pack', price: '$3' },
              standard: { credits: 360, label: 'Standard Pack', price: '$6' },
              plus: { credits: 600, label: 'Plus Pack', price: '$10' },
              mega: { credits: 3000, label: 'Mega Pack', price: '$45' },
            };
            const info = addonInfo[bundle] || { credits: 0, label: 'Add-on Pack', price: '' };
            setMessage(`${info.credits.toLocaleString()} add-on credits have been added — they never expire.`);
            pushLocalNotification({
              type: 'credits',
              title: `${info.label} purchased`,
              message: `${info.credits.toLocaleString()} never-expiring credits (${info.price}) have been added to your account.`,
              link: '/profile',
              dedup_key: paymentId,
            });
          }

          // Redirect to dashboard after 3 seconds
          setTimeout(() => navigate('/transcripts'), 3000);
        } else {
          // Payment didn't go through. Dodo gives a specific reason for card
          // declines (e.g. "Your card was declined." / "...insufficient funds.")
          // — wrap it in friendly copy and steer the user to retry, not support.
          setStatus('error');
          const reason: string | undefined = res.data.error_message;
          const friendly = reason
            ? `Your payment didn't go through — ${reason} Please try a different card.`
            : "Your payment didn't go through. Please try again or use a different card.";
          setMessage(friendly);
          pushLocalNotification({
            type: 'credits',
            title: 'Payment not completed',
            message: friendly,
            link: '/pricing',
            dedup_key: paymentId,
          });
        }
      } catch {
        setStatus('error');
        setMessage('Something went wrong while confirming your payment. No charge was made — please try again.');
        pushLocalNotification({
          type: 'credits',
          title: 'Payment error',
          message: 'Something went wrong while confirming your payment. No charge was made — please try again.',
          link: '/pricing',
        });
      }
    };

    verify();
  }, []);

  return (
    <div className="min-h-screen flex items-center justify-center bg-background">
      <div className="bg-white rounded-2xl border border-gray-200 p-10 text-center max-w-md w-full shadow-sm">
        {status === 'verifying' && (
          <>
            <Loader2 size={40} className="animate-spin text-primary mx-auto mb-4" />
            <h2 className="text-xl font-bold text-gray-900">Verifying payment...</h2>
            <p className="text-gray-500 mt-2 text-sm">Please wait a moment.</p>
          </>
        )}

        {status === 'success' && (
          <>
            <CheckCircle size={48} className="text-green-500 mx-auto mb-4" />
            <h2 className="text-xl font-bold text-gray-900">Payment successful!</h2>
            <p className="text-gray-500 mt-2 text-sm">{message}</p>
            <p className="text-gray-400 mt-4 text-xs">
              Redirecting to dashboard...
            </p>
          </>
        )}

        {status === 'error' && (
          <>
            <div className="w-12 h-12 rounded-full bg-red-100 flex items-center justify-center mx-auto mb-4">
              <span className="text-red-500 text-2xl">✕</span>
            </div>
            <h2 className="text-xl font-bold text-gray-900">Payment not completed</h2>
            <p className="text-gray-500 mt-2 text-sm">{message}</p>
            <button
              onClick={() => navigate('/pricing')}
              className="mt-6 px-6 py-2 bg-primary text-white rounded-lg text-sm font-bold hover:brightness-110 transition-all"
            >
              Try again
            </button>
          </>
        )}
      </div>
    </div>
  );
}
