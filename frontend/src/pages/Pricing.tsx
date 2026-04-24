import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Sparkles, Check, Zap } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { Navbar } from '../components';

export default function Pricing() {
  const { user, refreshUser } = useAuth();
  const navigate = useNavigate();
  const [isProcessing, setIsProcessing] = useState<string | null>(null);

  const handlePurchase = async (packId: "basic" | "pro") => {
    if (!user) {
      navigate('/login');
      return;
    }

    setIsProcessing(packId);

    try {
      const response = await fetch(`${import.meta.env.VITE_API_URL}/api/payments/checkout`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${localStorage.getItem('token')}`
        },
        body: JSON.stringify({ pack: packId })
      });

      if (!response.ok) {
        throw new Error("Failed to process payment");
      }

      await refreshUser();
      
      // Flash a success then return to dashboard
      setTimeout(() => {
        navigate('/');
      }, 500);
      
    } catch (e: any) {
      console.error(e);
      alert("Payment simulation failed");
      setIsProcessing(null);
    }
  };

  return (
    <div className="min-h-screen flex flex-col bg-background text-on-surface">
      <Navbar />
      
      <main className="flex-1 pt-24 pb-12 px-6 flex flex-col items-center">
        <header className="text-center mb-16 mt-8">
          <p className="text-[10px] font-bold text-primary uppercase tracking-widest mb-4">Pricing</p>
          <h1 className="text-4xl md:text-5xl font-extrabold text-on-surface tracking-tight mb-4 font-display">
            Simple, credit-based pricing
          </h1>
          <p className="text-lg text-on-surface-variant max-w-xl mx-auto">
            1 credit = 1 hour of audio. No subscriptions trapping you. No hidden fees.
          </p>
        </header>

        <div className="w-full max-w-5xl grid md:grid-cols-3 gap-6 items-stretch cursor-default">
          
          {/* Free */}
          <div className="bg-[#fcfcfd] border border-[#e5e7eb] rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 hover:-translate-y-1 hover:shadow-lg">
            <h4 className="text-sm font-bold text-on-surface mb-2">Free Plan</h4>
            <div className="text-4xl font-extrabold text-on-surface tracking-tight mb-2">$0</div>
            <p className="text-xs text-[#9ca3af] font-medium mb-1">6 credits / month</p>
            <p className="text-xs text-[#818cf8] font-medium mb-8">Perfect for trying it out</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Transcription
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> TXT export
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> SoundInked AI
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Speaker labels
              </div>
            </div>
            <button
              onClick={() => navigate('/')}
              className="w-full py-3 text-sm font-semibold text-[#5a55d1] bg-transparent border border-[#c7d2fe] rounded-lg hover:bg-[#e0e7ff] transition-colors"
            >
              Current plan
            </button>
          </div>

          {/* Basic Pack */}
          <div className="relative bg-[#5a55d1] text-white rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 md:-translate-y-2 hover:-translate-y-3 shadow-xl">
            <div className="absolute top-4 left-6 bg-[#ffffff33] text-white text-[10px] font-bold uppercase tracking-widest py-1 px-3 rounded-full backdrop-blur-sm">
              Most popular
            </div>
            <h4 className="text-sm font-bold text-white mb-2 mt-8">Basic Plan</h4>
            <div className="text-4xl font-extrabold text-white tracking-tight mb-2">$4.99</div>
            <p className="text-xs text-white/70 font-medium mb-1">140 credits / month</p>
            <p className="text-xs text-[#a5b4fc] font-medium mb-8">Best for individuals & freelancers</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Transcription
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> All export formats
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> SoundInked AI
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Speaker labels
              </div>
            </div>
            <button 
              onClick={() => handlePurchase('basic')}
              disabled={isProcessing !== null}
              className="w-full py-3 text-sm font-semibold text-[#5a55d1] bg-white rounded-lg hover:bg-gray-50 transition-all shadow-sm disabled:opacity-50"
            >
              {isProcessing === 'basic' ? "Processing..." : "Upgrade to Basic Plan"}
            </button>
          </div>

          {/* Pro Pack */}
          <div className="bg-[#fcfcfd] border border-[#e5e7eb] rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 hover:-translate-y-1 hover:shadow-lg">
            <h4 className="text-sm font-bold text-on-surface mb-2">Pro Plan</h4>
            <div className="text-4xl font-extrabold text-on-surface tracking-tight mb-2">$9.99</div>
            <p className="text-xs text-[#9ca3af] font-medium mb-1">200 credits + priority</p>
            <p className="text-xs text-[#818cf8] font-medium mb-8">For teams and power users</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Everything in Basic Plan
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Priority processing
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Studio AI voices
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> API access
              </div>
            </div>
            <button 
              onClick={() => handlePurchase('pro')}
              disabled={isProcessing !== null}
              className="w-full py-3 text-sm font-semibold text-white bg-[#5a55d1] rounded-lg hover:brightness-110 transition-colors disabled:opacity-50"
            >
              {isProcessing === 'pro' ? "Processing..." : "Upgrade to Pro Plan"}
            </button>
          </div>
          
        </div>
      </main>
    </div>
  );
}
