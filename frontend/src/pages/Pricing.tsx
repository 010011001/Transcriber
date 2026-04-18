import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Sparkles, Check, Zap } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import Navbar from '../components/Navbar';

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
        <header className="text-center mb-16">
          <div className="inline-flex items-center gap-2 px-4 py-1 mb-6 text-sm font-bold text-primary bg-primary-fixed border border-primary-fixed-dim rounded-full">
            <Sparkles size={16} /> Upgrade to Pro
          </div>
          <h1 className="text-4xl md:text-5xl font-extrabold text-on-surface tracking-tight mb-4 font-display">
            Unlock the power of <span className="text-primary">Studio AI</span>
          </h1>
          <p className="text-lg text-on-surface-variant max-w-xl mx-auto">
            Get permanent access to our intelligent summarization engine and load up on transcription credits.
          </p>
        </header>

        <div className="w-full max-w-4xl grid md:grid-cols-2 gap-8 items-center cursor-default">
          
          {/* Basic Pack */}
          <div className="relative flex flex-col bg-surface border border-outline rounded-3xl p-8 shadow-ambient hover:shadow-glow hover:border-primary/50 transition-all">
            <h3 className="text-2xl font-bold text-on-surface mb-2 font-display">Basic Pack</h3>
            <div className="flex items-end gap-1 mb-6">
              <span className="text-4xl font-extrabold text-on-surface">$4.99</span>
            </div>
            
            <button 
              onClick={() => handlePurchase('basic')}
              disabled={isProcessing !== null}
              className="w-full py-3 px-6 mb-8 bg-surface-container-high hover:bg-primary hover:text-on-primary text-on-surface font-bold rounded-xl transition-colors disabled:opacity-50"
            >
              {isProcessing === 'basic' ? "Processing..." : "Buy Basic Pack"}
            </button>

            <div className="space-y-4 flex-1">
              <div className="flex items-start gap-3">
                <Check className="text-primary mt-0.5" size={20} />
                <span className="text-on-surface font-medium">100 Transcription Credits</span>
              </div>
              <div className="flex items-start gap-3">
                <Check className="text-primary mt-0.5" size={20} />
                <span className="text-on-surface font-medium">Instantly unlocks Studio AI forever</span>
              </div>
              <div className="flex items-start gap-3">
                <Check className="text-primary mt-0.5" size={20} />
                <span className="text-on-surface text-sm text-on-surface-variant">Summarization perfectly free forever</span>
              </div>
            </div>
          </div>

          {/* Pro Pack */}
          <div className="relative flex flex-col bg-gradient-to-b from-primary/10 to-surface border-2 border-primary rounded-3xl p-8 shadow-glow transform md:-translate-y-4">
            <div className="absolute top-0 left-1/2 -translate-x-1/2 -translate-y-1/2 bg-primary text-on-primary text-xs font-bold uppercase tracking-wider py-1 px-4 rounded-full flex items-center gap-1">
              <Zap size={14} /> Best Value
            </div>

            <h3 className="text-2xl font-bold text-on-surface mb-2 font-display">Pro Pack</h3>
            <div className="flex items-end gap-1 mb-6">
              <span className="text-4xl font-extrabold text-on-surface">$9.99</span>
            </div>
            
            <button 
              onClick={() => handlePurchase('pro')}
              disabled={isProcessing !== null}
              className="w-full py-3 px-6 mb-8 bg-primary hover:brightness-110 text-on-primary font-bold rounded-xl transition-all shadow-md disabled:opacity-50"
            >
              {isProcessing === 'pro' ? "Processing..." : "Buy Pro Pack"}
            </button>

            <div className="space-y-4 flex-1">
              <div className="flex items-start gap-3">
                <Check className="text-primary mt-0.5" size={20} />
                <span className="text-on-surface font-medium">250 Transcription Credits</span>
              </div>
              <div className="flex items-start gap-3">
                <Check className="text-primary mt-0.5" size={20} />
                <span className="text-on-surface font-medium">Instantly unlocks Studio AI forever</span>
              </div>
              <div className="flex items-start gap-3">
                <Check className="text-primary mt-0.5" size={20} />
                <span className="text-on-surface font-medium">Priority Queue processing</span>
              </div>
            </div>
          </div>
          
        </div>
      </main>
    </div>
  );
}
