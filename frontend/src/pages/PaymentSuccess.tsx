import { useEffect, useState } from 'react';
import { useSearchParams, useNavigate } from 'react-router-dom';
import { CheckCircle, Loader2 } from 'lucide-react';
import { api } from '../lib/api';
import { useAuth } from '../contexts/AuthContext';

export default function PaymentSuccess() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { refreshUser } = useAuth();
  const [status, setStatus] = useState<'verifying' | 'success' | 'error'>('verifying');
  const [message, setMessage] = useState('');

  useEffect(() => {
    const sessionId = searchParams.get('session_id');
    const pack = searchParams.get('pack');
    const bundle = searchParams.get('bundle');

    if (!sessionId) {
      navigate('/pricing');
      return;
    }

    const verify = async () => {
      try {
        const res = await api.get(`/api/payments/verify/${sessionId}`);
        if (res.data.paid) {
          await refreshUser();
          setStatus('success');
          if (pack) {
            setMessage(
              pack === 'basic'
                ? 'Welcome to Basic! 100 credits have been added to your account.'
                : 'Welcome to Pro! 300 credits have been added to your account.'
            );
          } else if (bundle) {
            const credits: Record<string, number> = {
              starter: 25,
              standard: 60,
              plus: 100,
              bulk: 500,
            };
            setMessage(`${credits[bundle] || 0} credits have been added to your account.`);
          }
          // Redirect to dashboard after 3 seconds
          setTimeout(() => navigate('/transcripts'), 3000);
        } else {
          setStatus('error');
          setMessage('Payment could not be verified. Please contact support.');
        }
      } catch {
        setStatus('error');
        setMessage('Something went wrong. Please contact support.');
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
            <h2 className="text-xl font-bold text-gray-900">Something went wrong</h2>
            <p className="text-gray-500 mt-2 text-sm">{message}</p>
            <button
              onClick={() => navigate('/pricing')}
              className="mt-6 px-6 py-2 bg-primary text-white rounded-lg text-sm font-bold hover:brightness-110 transition-all"
            >
              Back to pricing
            </button>
          </>
        )}
      </div>
    </div>
  );
}
