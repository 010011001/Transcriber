import { useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Logo } from './Logo';
import { USE_CASES } from '../../data/useCases';
import { useAuth } from '../../contexts/AuthContext';
import ReportProblemModal from '../ReportProblemModal';

// py-1.5 is not cosmetic: these were 20px tall, under the 24px WCAG 2.5.8
// minimum target size. #a3a3a3 on #111111 is 7.4:1 and already passed.
const LINK = 'text-sm text-[#a3a3a3] hover:text-white transition-colors text-left py-1.5';

/**
 * One column of links.
 *
 * gap-0.5 rather than gap-4: every link already carries py-1.5, so the old
 * gap-4 stacked on top of that padding and left the columns visibly ragged the
 * moment any label wrapped — a one-line item and a two-line item next to each
 * other read as two different rhythms.
 */
function Column({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 min-w-0">
      <h3 className="text-[10px] font-bold text-[#8a8a8a] tracking-widest uppercase mb-2.5">
        {title}
      </h3>
      {children}
    </div>
  );
}

export default function Footer() {
  const { user } = useAuth();
  const [showReport, setShowReport] = useState(false);

  return (
    <footer className="w-full bg-[#111111] pt-16 pb-8 px-6 mt-auto">
      <div className="max-w-[1120px] mx-auto">

        {/*
          Grid, not flex justify-between. The old layout put the brand block and
          a nested justify-between row in the same flex line, which squeezed four
          link columns into whatever the brand left over — around 120px each.
          "Recording consent guide" wrapped to three lines, "SoundInked AI" and
          "Help & guides" to two, and the columns stopped aligning with each
          other.

          Tracks by breakpoint:
            base  2 columns, brand stacked above (spans both)
            sm    4 columns, brand still above (spans all four)
            lg    brand beside 4 equal columns. Equal 1fr tracks rather than
                  content-width `auto` ones: `auto` made the links hug the right
                  edge and left a dead zone the width of a column between them
                  and the brand. At this container width 1fr still clears the
                  longest label ("Terms of service") without wrapping.
        */}
        <div className="grid grid-cols-2 gap-x-8 gap-y-10 sm:grid-cols-4 lg:grid-cols-[minmax(240px,1.1fr)_repeat(4,minmax(0,1fr))] lg:gap-x-10 mb-14">

          {/* Brand */}
          <div className="col-span-2 sm:col-span-4 lg:col-span-1 flex flex-col items-start max-w-sm">
            <div className="mb-4 text-white">
              <Logo linkTo="/" />
            </div>
            <p className="text-sm text-[#a3a3a3] leading-relaxed">
              Turn any audio or video into transcripts, summaries, and action items — in under 60 seconds.
            </p>
          </div>

          {/* Transcribe and SoundInked AI are the product's two halves, so they
              deep-link to the two sections of /how-it-works. Both pointed at "/"
              until 2026-08-18, along with Changelog, Blog, Contact and Feedback —
              six links that silently went home. Changelog and Blog are removed
              rather than repointed: neither exists, and a link to an empty
              changelog reads as an abandoned product, which is worse than no link. */}
          <Column title="Product">
            <Link to="/how-it-works#recordings" className={LINK}>Transcribe</Link>
            <Link to="/how-it-works#assistant" className={LINK}>SoundInked AI</Link>
            <Link to="/how-it-works" className={LINK}>How it works</Link>
            <Link to="/pricing" className={LINK}>Pricing</Link>
            <Link to="/help" className={LINK}>Help &amp; guides</Link>
          </Column>

          {/* Use cases. These pages only get crawled if something links to
              them — an orphan page is one Google finds late and ranks low. */}
          <Column title="Use cases">
            {USE_CASES.map((uc) => (
              <Link key={uc.slug} to={`/for/${uc.slug}`} className={LINK}>
                {uc.navLabel}
              </Link>
            ))}
          </Column>

          <Column title="Company">
            <Link to="/contact" className={LINK}>Contact</Link>
            {/* Feedback reuses the Report a problem modal that already exists in
                the Navbar — it attaches context the user would otherwise have to
                describe. POST /report/bug is Depends(require_auth), so a signed-out
                visitor gets /contact instead of a 401 behind a modal. */}
            {user ? (
              <button type="button" onClick={() => setShowReport(true)} className={LINK}>
                Feedback
              </button>
            ) : (
              <Link to="/contact" className={LINK}>Feedback</Link>
            )}
          </Column>

          {/* /privacy and /terms, not /legal/*: those render the same components
              but seo.ts folds their canonical onto these URLs. Linking the
              non-canonical copy internally spends crawl budget on a page we've
              already told Google to ignore. */}
          <Column title="Legal">
            <Link to="/privacy" className={LINK}>Privacy policy</Link>
            <Link to="/terms" className={LINK}>Terms of service</Link>
            {/* Shortened from "Recording consent guide", which was the single
                longest label here and forced the whole column narrow. */}
            <Link to="/legal/recording-consent" className={LINK}>Recording consent</Link>
            <Link to="/cookies" className={LINK}>Cookie policy</Link>
          </Column>

        </div>

        <div className="border-t border-[#262626] pt-8 text-center">
          <p className="text-xs text-[#a3a3a3] mb-3">
            Terms and Privacy updated November 19, 2026 for package access and private-chat usage records.{' '}
            <Link to="/privacy" className="underline hover:text-white">Read the privacy update</Link>
          </p>
          <p className="text-xs text-[#8a8a8a]">
            © 2026 SoundInked. All rights reserved.
          </p>
        </div>
      </div>
      {showReport && <ReportProblemModal onClose={() => setShowReport(false)} />}
    </footer>
  );
}
