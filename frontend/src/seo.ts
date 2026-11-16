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
 *
 * STRUCTURED DATA. Routes may also carry schema.org JSON-LD. It lives here
 * rather than in index.html because the values come from lib/plans.ts — the
 * single source of truth for prices — and a hardcoded price in the markup
 * would drift the first time a plan changed, publishing a number we no longer
 * charge. The site-wide Organization node is the exception and IS static in
 * index.html: it contains no figures, so it cannot go stale.
 */
import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { PLANS } from './lib/plans';
import { USE_CASES } from './data/useCases';

export const SITE_ORIGIN = 'https://soundinked.com';

/** Matches the @id of the Organization node hardcoded in index.html. */
const ORG_ID = `${SITE_ORIGIN}/#organization`;

export interface PageMeta {
  title: string;
  description: string;
  /** Set when this URL's ranking belongs to a different one. */
  canonical?: string;
  /** Real, crawlable, but shouldn't compete in results. */
  noindex?: boolean;
  /**
   * schema.org nodes for this route. A thunk, not a value, so prices are read
   * from lib/plans.ts at render time instead of frozen at module load.
   */
  jsonLd?: () => object[];
}

const PRIVACY: PageMeta = {
  title: 'Privacy policy — SoundInked',
  description:
    'How SoundInked processes transcripts, text chats and knowledge documents, which providers receive them, and your export and deletion options.',
};

const TERMS: PageMeta = {
  title: 'Terms of service — SoundInked',
  description: 'Terms for transcription, Chat Assistant, knowledge uploads, published assistants, billing and acceptable use.',
};

/**
 * The product itself, described for machines.
 *
 * `AggregateOffer` spans the free tier through the most expensive plan and is
 * computed from PLANS, so it stays true when pricing moves. Deliberately NO
 * `AggregateRating`: we have no reviews, and invented ratings are one of the
 * few structured-data offences that draws a human-issued manual penalty.
 */
function softwareApplicationLd(): object[] {
  const monthly = Object.values(PLANS).map((p) => p.priceMonthly);
  return [
    {
      '@context': 'https://schema.org',
      '@type': 'SoftwareApplication',
      '@id': `${SITE_ORIGIN}/#software`,
      name: 'SoundInked',
      url: SITE_ORIGIN,
      applicationCategory: 'BusinessApplication',
      operatingSystem: 'Web browser',
      description: PAGE_META['/'].description,
      featureList: [
        'Transcribe audio and video files',
        'Transcribe from a URL',
        'Live real-time transcription in 100+ languages',
        'AI summaries, action items and key concepts',
        'Speaker identification',
        'Translation with text-to-speech',
        'Voice and chat AI assistant',
        'REST API with webhooks',
      ],
      offers: {
        '@type': 'AggregateOffer',
        priceCurrency: 'USD',
        // The free tier is a real, card-free entry point, so 0 is the honest floor.
        lowPrice: '0',
        highPrice: String(Math.max(...monthly)),
        offerCount: String(monthly.length + 1),
      },
      publisher: { '@id': ORG_ID },
    },
  ];
}

/**
 * /for/* pages. FAQPage is built from the same array the page renders, so the
 * markup can never describe a question the visitor cannot see — which is the
 * condition Google actually enforces.
 */
const USE_CASE_META: Record<string, PageMeta> = Object.fromEntries(
  USE_CASES.map((uc) => {
    const path = `/for/${uc.slug}`;
    return [
      path,
      {
        title: uc.metaTitle,
        description: uc.metaDescription,
        jsonLd: () => [
          {
            '@context': 'https://schema.org',
            '@type': 'FAQPage',
            mainEntity: uc.faqs.map((f) => ({
              '@type': 'Question',
              name: f.q,
              acceptedAnswer: { '@type': 'Answer', text: f.a },
            })),
          },
          {
            '@context': 'https://schema.org',
            '@type': 'BreadcrumbList',
            itemListElement: [
              { '@type': 'ListItem', position: 1, name: 'Home', item: SITE_ORIGIN },
              { '@type': 'ListItem', position: 2, name: uc.navLabel, item: `${SITE_ORIGIN}${path}` },
            ],
          },
        ],
      } satisfies PageMeta,
    ];
  }),
);

export const PAGE_META: Record<string, PageMeta> = {
  '/': {
    title: 'SoundInked — AI Transcription & Voice Tools',
    description:
      'SoundInked turns audio into accurate, searchable text — upload files or transcribe live, translate with natural text-to-speech, and work with AI voice tools.',
    jsonLd: softwareApplicationLd,
  },

  ...USE_CASE_META,
  '/pricing': {
    title: 'Pricing — SoundInked',
    description:
      'Plans and credit packs for transcription, translation and AI voice tools. Start free and upgrade when you need more.',
  },
  '/help': {
    title: 'Help and setup guides — SoundInked',
    description:
      'Captioned video walkthroughs and written help for CV uploads, project knowledge, website chat, YouTube transcription, Studio AI and live tools.',
  },
  '/contact': {
    title: 'Contact — SoundInked',
    description:
      'How to reach SoundInked: support email, where to report a problem, and what to do about your data.',
  },
  '/how-it-works': {
    title: 'How SoundInked works — transcription and AI assistant',
    description:
      'The two halves of SoundInked: turn recordings into transcripts, summaries and translations, and deploy an AI assistant to your website and Facebook Page messages.',
    // No HowTo schema. Google retired HowTo rich results in 2023, so it would
    // buy nothing here; BreadcrumbList still renders in results.
    jsonLd: () => [
      {
        '@context': 'https://schema.org',
        '@type': 'BreadcrumbList',
        itemListElement: [
          { '@type': 'ListItem', position: 1, name: 'Home', item: SITE_ORIGIN },
          { '@type': 'ListItem', position: 2, name: 'How it works', item: `${SITE_ORIGIN}/how-it-works` },
        ],
      },
    ],
  },
  '/privacy': PRIVACY,
  '/terms': TERMS,
  '/cookies': {
    title: 'Cookie policy — SoundInked',
    description: 'SoundInked session cookies, security cookies, browser preferences and embedded chat session storage.',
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

/** Marks the script tags this module owns, so it only ever clears its own. */
const JSON_LD_FLAG = 'data-seo-jsonld';

/**
 * Replaces the route's JSON-LD.
 *
 * Every managed node is removed first. Leaving the previous page's behind would
 * claim, after one client-side navigation, that /privacy is a FAQPage — the
 * same class of bug as a stale noindex, and just as invisible in the browser.
 */
function setJsonLd(nodes: object[]): void {
  document.head.querySelectorAll(`script[${JSON_LD_FLAG}]`).forEach((el) => el.remove());
  for (const node of nodes) {
    const tag = document.createElement('script');
    tag.setAttribute('type', 'application/ld+json');
    tag.setAttribute(JSON_LD_FLAG, '');
    tag.textContent = JSON.stringify(node);
    document.head.appendChild(tag);
  }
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
    setJsonLd(meta.jsonLd?.() ?? []);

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
