import { AlertTriangle } from 'lucide-react';

interface StorageFullModalProps {
  onContinue: () => void;
  onStop: () => void;
}

export function StorageFullModal({ onContinue, onStop }: StorageFullModalProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
      <div className="bg-surface rounded-2xl p-6 shadow-xl max-w-sm w-full border border-outline/20">
        <div className="flex items-center gap-3 mb-4">
          <div className="w-10 h-10 rounded-full bg-red-500/10 flex items-center justify-center shrink-0">
            <AlertTriangle className="text-red-500" size={20} />
          </div>
          <h3 className="text-[18px] font-semibold text-on-surface">Storage Full</h3>
        </div>
        <p className="text-[14px] text-on-surface-variant mb-6">
          Your local drive is full. The audio recording can no longer be saved. 
          Your live transcript will not be affected.
        </p>
        <div className="flex flex-col gap-3">
          <button
            onClick={onContinue}
            className="w-full text-[13px] px-4 py-2.5 font-medium bg-primary text-on-primary rounded-lg hover:bg-primary/90 transition-colors"
          >
            Continue Transcript Only
          </button>
          <button
            onClick={onStop}
            className="w-full text-[13px] px-4 py-2.5 font-medium bg-surface-container-high text-on-surface rounded-lg hover:bg-surface-container-highest transition-colors"
          >
            Stop & Save Everything
          </button>
        </div>
      </div>
    </div>
  );
}
