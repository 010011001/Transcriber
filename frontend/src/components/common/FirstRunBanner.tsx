import { useEffect } from 'react';
import { Sparkles, X, ArrowRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { markFirstRunSeen, useFirstRunSeen } from '../../lib/firstRun';

// Flip when the /getting-started page ships (PR 2, parked until F-001
// Phase 3 lands) — until then the banner explains the first step inline.
const GUIDE_READY = false;

/**
 * One-time welcome banner for users with zero transcripts. Rendered by the
 * dashboard only when the (loaded) transcript count is 0; dismiss persists
 * to localStorage soundink_first_run_seen. Inline in flow, never a modal.
 */
export default function FirstRunBanner() {
  const seen = useFirstRunSeen();

  useEffect(() => {
    if (seen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') markFirstRunSeen();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [seen]);

  if (seen) return null;

  return (
    <div
      data-testid="first-run-banner"
      role="status"
      className="flex items-start gap-4 bg-gradient-to-r from-primary/10 to-[#9333ea]/10 border border-primary/25 rounded-2xl px-5 py-4"
    >
      <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-[#5a55d1] to-[#9333ea] text-white flex items-center justify-center shrink-0 shadow-md shadow-indigo-500/20">
        <Sparkles size={18} />
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-[15px] font-bold text-on-surface mb-0.5">Welcome to SoundInked!</p>
        <p className="text-[13px] text-on-surface-variant leading-relaxed">
          {GUIDE_READY ? (
            <>
              Here's how to get started:{' '}
              <Link to="/getting-started" className="text-primary font-semibold hover:underline inline-flex items-center gap-1">
                Read the 5-step guide <ArrowRight size={12} />
              </Link>
            </>
          ) : (
            <>Paste a YouTube link below or drop in an audio file — your first transcript takes about two minutes.</>
          )}
        </p>
      </div>
      <button
        type="button"
        onClick={markFirstRunSeen}
        aria-label="Dismiss welcome"
        className="shrink-0 p-1 -m-1 rounded-lg text-on-surface-variant/60 hover:text-on-surface hover:bg-surface-container transition-colors"
      >
        <X size={15} />
      </button>
    </div>
  );
}
