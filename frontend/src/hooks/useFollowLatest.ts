import { useEffect, useRef } from 'react';
import type { RefObject } from 'react';

/**
 * Keep a scrollable container pinned to its newest content ("follow latest").
 *
 * - While pinned, every content change (`dep`) snaps the container to the
 *   bottom so the latest transcript/translation/suggestion is always visible.
 * - The user can scroll up freely to read history — that unpins.
 * - If no scroll activity happens for `resnapMs` (default 10s), the view
 *   jumps back to the latest content and re-pins.
 * - Scrolling back to the bottom manually also re-pins immediately.
 *
 * Works with conditionally-rendered containers (attaches on each `dep` run,
 * so it picks the element up as soon as it mounts).
 */
export function useFollowLatest(
  ref: RefObject<HTMLElement | null>,
  dep: unknown,
  resnapMs: number = 10_000,
) {
  const pinnedRef = useRef(true);
  const timerRef = useRef<number | null>(null);
  const autoScrollingRef = useRef(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    if (pinnedRef.current) {
      // Programmatic snap — flag it so the scroll listener below doesn't
      // mistake it for the user scrolling.
      autoScrollingRef.current = true;
      el.scrollTop = el.scrollHeight;
    }

    const onScroll = () => {
      if (autoScrollingRef.current) {
        autoScrollingRef.current = false;
        return;
      }
      const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 100;
      if (atBottom) {
        pinnedRef.current = true;
        if (timerRef.current !== null) {
          window.clearTimeout(timerRef.current);
          timerRef.current = null;
        }
      } else {
        // Free view: user is reading history. Every scroll event pushes the
        // snap-back out — it only fires after resnapMs of NO scrolling.
        pinnedRef.current = false;
        if (timerRef.current !== null) window.clearTimeout(timerRef.current);
        timerRef.current = window.setTimeout(() => {
          timerRef.current = null;
          pinnedRef.current = true;
          const node = ref.current;
          if (node) {
            autoScrollingRef.current = true;
            node.scrollTo({ top: node.scrollHeight, behavior: 'smooth' });
          }
        }, resnapMs);
      }
    };

    el.addEventListener('scroll', onScroll, { passive: true });
    return () => el.removeEventListener('scroll', onScroll);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dep]);

  // Clear any pending snap-back on unmount.
  useEffect(() => () => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
  }, []);
}
