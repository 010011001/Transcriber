import React, { createContext, useContext, useEffect, useState } from 'react';

export interface PwaContextType {
  isInstalled: boolean;
  deferredPrompt: any | null;
  promptInstall: () => Promise<void>;
}

const PwaContext = createContext<PwaContextType | null>(null);

export const PwaProvider = ({ children }: { children: React.ReactNode }) => {
  const [isInstalled, setIsInstalled] = useState(
    typeof window !== 'undefined' && window.matchMedia('(display-mode: standalone)').matches
  );
  const [deferredPrompt, setDeferredPrompt] = useState<any | null>(null);

  useEffect(() => {
    if (typeof window === 'undefined') return;

    // Detect if running in standalone mode (installed PWA)
    const mediaQuery = window.matchMedia('(display-mode: standalone)');
    const handleInstallChange = (e: MediaQueryListEvent) => {
      setIsInstalled(e.matches);
    };
    mediaQuery.addEventListener('change', handleInstallChange);

    // Fallback detection for iOS
    if ((navigator as any).standalone) {
      setIsInstalled(true);
    }

    // Capture the beforeinstallprompt event globally
    const handleBeforeInstallPrompt = (e: Event) => {
      // Prevent Chrome 67 and earlier from automatically showing the prompt
      e.preventDefault();
      // Stash the event so it can be triggered later
      setDeferredPrompt(e);
    };

    window.addEventListener('beforeinstallprompt', handleBeforeInstallPrompt);

    return () => {
      mediaQuery.removeEventListener('change', handleInstallChange);
      window.removeEventListener('beforeinstallprompt', handleBeforeInstallPrompt);
    };
  }, []);

  const promptInstall = async () => {
    if (!deferredPrompt) return;
    deferredPrompt.prompt();
    const { outcome } = await deferredPrompt.userChoice;
    // We can clear the prompt regardless of outcome, since it can only be used once
    if (outcome === 'accepted') {
      setDeferredPrompt(null);
    }
  };


  return (
    <PwaContext.Provider
      value={{
        isInstalled,
        deferredPrompt,
        promptInstall,
      }}
    >
      {children}
    </PwaContext.Provider>
  );
};

export const usePwa = () => {
  const context = useContext(PwaContext);
  if (!context) {
    throw new Error('usePwa must be used within a PwaProvider');
  }
  return context;
};
