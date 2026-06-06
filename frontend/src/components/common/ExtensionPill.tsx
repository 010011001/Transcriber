import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Puzzle, X, Check } from 'lucide-react';

// Storage key for the header pill's dismissal. INTENTIONALLY separate
// from the Live page banner's key (soundinked_ext_banner_dismissed) —
// dismissing one should not silently dismiss the other. Each surface
// gets its own memory of the user's choice.
const DISMISS_KEY = 'soundinked_ext_pill_dismissed';

// Window-typed view of the extension-detection flag. The extension's
// content script sets this property at document_start.
type ExtensionWindow = Window & { __soundinkedExtension?: boolean };

// Hook that reports whether the SoundInked extension is currently active
// on this page. Polls on mount, on focus, and every 2 seconds (so a user
// who installs the extension in another tab and comes back gets instant
// feedback, and a user who installs while staying on the page sees the
// state flip within a couple seconds).
//
// Returns:
//   'loading'    — initial render, no decision yet (we render nothing to
//                  avoid flashing the pill before detection is reliable)
//   'installed'  — extension detected; render the "✓ Installed" state
//   'missing'    — extension not detected; render the "Get Extension" pill
function useExtensionStatus(): 'loading' | 'installed' | 'missing' {
  const [status, setStatus] = useState<'loading' | 'installed' | 'missing'>(
    () => {
      if (typeof window === 'undefined') return 'loading';
      const w = window as ExtensionWindow;
      return w.__soundinkedExtension === true ? 'installed' : 'loading';
    }
  );

  useEffect(() => {
    const check = () => {
      const w = window as ExtensionWindow;
      setStatus(w.__soundinkedExtension === true ? 'installed' : 'missing');
    };

    // Resolve the initial "loading" state on mount. We intentionally don't
    // do this synchronously in the useState initializer above because the
    // content script (which sets the flag) may not have run yet on first
    // page load — give the browser a tick to inject it.
    const initialTimer = window.setTimeout(check, 0);

    window.addEventListener('focus', check);
    const interval = window.setInterval(check, 2000);
    return () => {
      window.clearTimeout(initialTimer);
      window.removeEventListener('focus', check);
      window.clearInterval(interval);
    };
  }, []);

  return status;
}

// Reads/writes the dismissal flag. Wrapped in try/catch because localStorage
// can throw in private-browsing edge cases.
function isDismissed(): boolean {
  try {
    return window.localStorage.getItem(DISMISS_KEY) === '1';
  } catch {
    return false;
  }
}

function setDismissed(): void {
  try {
    window.localStorage.setItem(DISMISS_KEY, '1');
  } catch {
    // ignore
  }
}

export interface ExtensionPillProps {
  /**
   * Optional className appended to the outer wrapper. Useful if a parent
   * wants to override spacing, e.g. on mobile vs. desktop.
   */
  className?: string;
}

/**
 * The "Get Extension" / "✓ Installed" pill shown in the app header.
 *
 * Three visual states:
 *   1. loading  → renders nothing (avoids flash-of-pill before detection)
 *   2. installed → small green "✓ Installed" chip, no link
 *   3. missing   → purple "Get Extension" pill linking to /extension,
 *                 with an X button to dismiss forever (persisted in
 *                 localStorage under DISMISS_KEY)
 *
 * If the user has previously dismissed the pill, this component renders
 * nothing — even if the extension isn't installed. They can always find
 * the install link again on the Profile page.
 */
export default function ExtensionPill({ className = '' }: ExtensionPillProps) {
  const status = useExtensionStatus();
  // We track dismissal in component state (not just localStorage) so a
  // re-render after X-click hides the pill immediately.
  const [dismissed, setDismissedState] = useState<boolean>(() => isDismissed());

  if (status === 'loading' || dismissed) {
    return null;
  }

  if (status === 'installed') {
    return (
      <div
        className={
          // Visible on all viewports — small enough not to crowd the
          // mobile header (Logo is on the left, user is on the right).
          'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-green-500/10 border border-green-500/30 text-green-600 text-xs font-bold whitespace-nowrap ' +
          className
        }
        title="SoundInked browser extension is installed and active on this page."
      >
        <Check size={12} />
        <span>Installed</span>
      </div>
    );
  }

  // status === 'missing'
  return (
    <div
      className={
        'inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full bg-primary/5 border border-primary/30 text-primary text-xs font-bold whitespace-nowrap group ' +
        className
      }
      title="Install the SoundInked browser extension to see your live transcript on any tab."
    >
      <Puzzle size={12} className="shrink-0" />
      <Link
        to="/extension"
        className="hover:underline focus:outline-none focus:underline"
      >
        Get Extension
      </Link>
      <button
        type="button"
        onClick={() => {
          setDismissed();
          setDismissedState(true);
        }}
        className="ml-0.5 -mr-1 w-5 h-5 inline-flex items-center justify-center rounded-full text-primary/70 hover:text-primary hover:bg-primary/10 transition-colors"
        aria-label="Dismiss extension install prompt"
        title="Dismiss"
      >
        <X size={11} />
      </button>
    </div>
  );
}
