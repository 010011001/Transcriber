import React, { useState } from 'react';
import { Download, X, Check } from 'lucide-react';
import DeviceSplitIcon from './DeviceSplitIcon';
import { usePwa } from '../../contexts/PwaContext';

export interface PwaInstallBadgeProps {
  className?: string;
}

export default function PwaInstallBadge({ className = '' }: PwaInstallBadgeProps) {
  const { isInstalled, deferredPrompt, promptInstall } = usePwa();
  
  const [dismissed, setDismissedState] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem('si_header_pill_dismissed') === 'true';
    } catch {
      return false;
    }
  });

  const handleDismiss = (e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      window.localStorage.setItem('si_header_pill_dismissed', 'true');
    } catch {
      // ignore
    }
    setDismissedState(true);
  };

  if (isInstalled) {
    return null;
  }

  // Not installed, and prompt is not available, or user dismissed it
  if (!deferredPrompt || dismissed) {
    return null;
  }

  return (
    <div
      className={
        'inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full bg-primary/5 border border-primary/30 text-primary text-xs font-bold whitespace-nowrap group ' +
        className
      }
      title="Install SoundInked as an app."
    >
      <DeviceSplitIcon size={12} className="shrink-0" />
      <button
        type="button"
        onClick={promptInstall}
        className="hover:underline focus:outline-none focus:underline"
      >
        Install app
      </button>
      <button
        type="button"
        onClick={handleDismiss}
        className="ml-0.5 -mr-1 w-5 h-5 inline-flex items-center justify-center rounded-full text-primary/70 hover:text-primary hover:bg-primary/10 transition-colors"
        aria-label="Dismiss app install prompt"
        title="Dismiss"
      >
        <X size={11} />
      </button>
    </div>
  );
}
