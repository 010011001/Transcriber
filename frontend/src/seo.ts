/**
 * Per-page <title>, description and canonical URL.
 *
 * WHY THIS EXISTS. Vite serves one index.html for every route, so without this
 * every page inherits the homepage's title and — far worse — the homepage's
 * <link rel="canonical">. A canonical pointing at a different URL is not a
 * hint. It tells Google "this page is a duplicate, index that one instead",
 * which quietly keeps /pricing and /help out of results no matter what
 * sitemap.xml claims. index.html therefore ships NO canonical and NO og:url;
 * this module supplies the canonical per route.
 *
 * WHAT THIS DOES NOT FIX. Social scrapers (Facebook, X, LinkedIn, WhatsApp)
 * do not run JavaScript — they only ever see index.html's static tags. So a
 * shared subpage still previews with the site-wide title and card. Giving each
 * page its own preview needs prerendering or server-side rendering, not this.
 * Google does render JavaScript, which is why the search side works here.
 */
import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';

export const SITE_ORIGIN = 'https://soundinked.com';

export interface PageMeta {
  title: string;
  description: string;
  /** Set when this URL's ranking belongs to a different one. */
  canonical?: string;
  /** Real, crawlable, but shouldn't compete in results. */
  noindex?: boolean;
}

const PRIVACY: PageMeta = {
  title: 'Privacy policy — SoundInked',
  description:
    'What SoundInked stores, how long recordings and transcripts are kept, and how to delete them.',
};

const TERMS: PageMeta = {
  title: 'Terms of service — SoundInked',
  description: 'The terms covering use of SoundInked, billing, and acceptable use.',
};

export const PAGE_META: Record<string, PageMeta> = {
  '/': {
    title: 'SoundInked — AI Transcription & Voice Tools',
    description:
      'SoundInked turns audio into accurate, searchable text — upload files or transcribe live, translate with natural text-to-speech, and work with AI voice tools.',
  },
  '/pricing': {
    title: 'Pricing — SoundInked',
    description:
      'Plans and credit packs for transcription, translation and AI voice tools. Start free and upgrade when you need more.',
  },
  '/help': {
    title: 'Help and setup guides — SoundInked',
    description:
      'How to transcribe files and live audio, connect Cal.com and Facebook Page messages, and set up your AI assistant.',
  },
  '/privacy': PRIVACY,
  '/terms': TERMS,
  '/cookies': {
    title: 'Cookie policy — SoundInked',
    description: 'The cookies SoundInked sets, what each one is for, and how to control them.',
  },
  '/legal/recording-consent': {
    title: 'Recording consent — SoundInked',
    description:
      'Your responsibilities when recording other people, and how consent works across jurisdictions.',
  },

  // These render the same components as /privacy and /terms. Folding them onto
  // the primary URL stops the two copies competing with each other.
  '/legal/privacy': { ...PRIVACY, canonical: '/privacy' },
  '/legal/terms': { ...TERMS, canonical: '/terms' },

  // Public and crawlable, but nobody should arrive here from a search.
  // Kept OUT of robots.txt on purpose: a Disallowed page is never fetched, so
  // this noindex would never be read.
  '/signin': { title: 'Sign in — SoundInked', description: 'Sign in to SoundInked.', noindex: true },
  '/signup': {
    title: 'Create an account — SoundInked',
    description: 'Create a SoundInked account.',
    noindex: true,
  },
  '/forgot-password': {
    title: 'Reset your password — SoundInked',
    description: 'Request a password reset link.',
    noindex: true,
  },
  '/reset-password': {
    title: 'Choose a new password — SoundInked',
    description: 'Set a new password for your account.',
    noindex: true,
  },
};

const FALLBACK: PageMeta = {
  title: 'SoundInked',
  description: PAGE_META['/'].description,
};

/** Trailing slashes make '/pricing/' miss a '/pricing' key. Root stays '/'. */
function normalise(pathname: string): string {
  const trimmed = pathname.replace(/\/+$/, '');
  return trimmed === '' ? '/' : trimmed;
}

function setMeta(name: string, content: string): void {
  let tag = document.head.querySelector<HTMLMetaElement>(`meta[name="${name}"]`);
  if (!tag) {
    tag = document.createElement('meta');
    tag.setAttribute('name', name);
    document.head.appendChild(tag);
  }
  tag.setAttribute('content', content);
}

function setCanonical(href: string): void {
  let tag = document.head.querySelector<HTMLLinkElement>('link[rel="canonical"]');
  if (!tag) {
    tag = document.createElement('link');
    tag.setAttribute('rel', 'canonical');
    document.head.appendChild(tag);
  }
  tag.setAttribute('href', href);
}

/**
 * Keeps the document head in step with the current route.
 *
 * Mounted once, high in the tree, so it runs on every client-side navigation —
 * a page that only got its meta on a full page load would be wrong the moment
 * someone clicked a link to it.
 */
export function usePageMeta(): void {
  const { pathname } = useLocation();

  useEffect(() => {
    const path = normalise(pathname);
    const meta = PAGE_META[path] ?? FALLBACK;

    document.title = meta.title;
    setMeta('description', meta.description);
    setCanonical(`${SITE_ORIGIN}${meta.canonical ?? path}`);

    // Removed rather than set to 'index' — an explicit index tag is noise, and
    // leaving a stale noindex behind after navigating away from /signin would
    // deindex whatever page the user landed on next.
    const robots = document.head.querySelector('meta[name="robots"]');
    if (meta.noindex) {
      setMeta('robots', 'noindex, follow');
    } else if (robots) {
      robots.remove();
    }
  }, [pathname]);
}
