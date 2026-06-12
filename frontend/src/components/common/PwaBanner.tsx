import { Download, X } from 'lucide-react';
import { usePwa } from '../../contexts/PwaContext';

export default function PwaBanner() {
  const { isInstalled, deferredPrompt, promptInstall, isInstallBannerDismissed, dismissInstallBanner } = usePwa();

  if (isInstalled || !deferredPrompt || isInstallBannerDismissed) {
    return null;
  }

  return (
    <div className="bg-primary/10 border-b border-primary/20 px-4 py-3 flex items-center justify-between shrink-0">
      <div className="flex items-center gap-3">
        <div className="w-8 h-8 rounded-full bg-primary/20 flex items-center justify-center text-primary shrink-0">
          <Download size={16} />
        </div>
        <div>
          <p className="text-sm font-bold text-on-surface">Install SoundInked</p>
          <p className="text-xs text-on-surface-variant">Install for a cleaner Float mode experience.</p>
        </div>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        <button
          onClick={promptInstall}
          className="px-4 py-1.5 bg-primary text-on-primary text-xs font-bold rounded-lg hover:bg-primary/90 transition-colors"
        >
          Install
        </button>
        <button
          onClick={dismissInstallBanner}
          className="w-8 h-8 rounded-full flex items-center justify-center text-on-surface-variant hover:text-on-surface hover:bg-surface-container transition-colors"
          aria-label="Dismiss banner"
        >
          <X size={16} />
        </button>
      </div>
    </div>
  );
}
