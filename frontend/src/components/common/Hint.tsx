import { useEffect, useState, ReactNode } from 'react';
import { Lightbulb, X } from 'lucide-react';
import { HintId, isHintSeen, markHintSeen } from '../../lib/hints';

interface HintProps {
  id: HintId;
  children: ReactNode;
  /** When this flips true, the hint is marked seen and disappears —
   *  the user has done the thing the hint was explaining. */
  autoDismiss?: boolean;
  className?: string;
}

/**
 * A small, dismissible, first-time-only hint. Renders in normal document
 * flow (never overlays the action it points at), shows once per device,
 * and goes away via X, Esc, or the parent's autoDismiss trigger.
 */
export default function Hint({ id, children, autoDismiss = false, className = '' }: HintProps) {
  const [visible, setVisible] = useState(() => !isHintSeen(id));

  const dismiss = () => {
    markHintSeen(id);
    setVisible(false);
  };

  useEffect(() => {
    if (visible && autoDismiss) dismiss();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoDismiss, visible]);

  useEffect(() => {
    if (!visible) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') dismiss();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible]);

  if (!visible) return null;

  return (
    <div
      data-testid={`hint-${id}`}
      role="status"
      className={`flex items-start gap-3 bg-primary/5 border border-primary/20 rounded-xl px-4 py-3 ${className}`}
    >
      <Lightbulb size={16} className="text-primary shrink-0 mt-0.5" aria-hidden="true" />
      <p className="flex-1 text-[13px] text-on-surface-variant leading-relaxed">{children}</p>
      <button
        type="button"
        onClick={dismiss}
        aria-label="Dismiss hint"
        className="shrink-0 p-1 -m-1 rounded-lg text-on-surface-variant/60 hover:text-on-surface hover:bg-surface-container transition-colors"
      >
        <X size={14} />
      </button>
    </div>
  );
}
