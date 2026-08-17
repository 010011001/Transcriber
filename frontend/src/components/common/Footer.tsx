import 'react';
import { Link } from 'react-router-dom';
import { Logo } from './Logo';
import { USE_CASES } from '../../data/useCases';

export default function Footer() {
  return (
    <footer className="w-full bg-[#111111] pt-16 pb-8 px-6 mt-auto">
      <div className="max-w-[1000px] mx-auto flex flex-col md:flex-row gap-12 justify-between mb-16">
        {/* Brand & Description */}
        <div className="flex flex-col items-start max-w-sm">
          <div className="mb-4 text-white">
            <Logo linkTo="/" />
          </div>
          <p className="text-sm text-[#737373] leading-relaxed">
            Turn any audio or video into transcripts, summaries, and action items — in under 60 seconds.
          </p>
        </div>

        {/* Links Grid */}
        <div className="flex justify-between gap-2 sm:gap-12 md:gap-24 w-full md:w-auto">
          {/* Product */}
          <div className="flex flex-col gap-4">
            <h3 className="text-[10px] font-bold text-[#525252] tracking-widest uppercase">Product</h3>
            <Link to="/" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">Transcribe</Link>
            <Link to="/" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">SoundInked AI</Link>
            <Link to="/how-it-works" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">How it works</Link>
            <Link to="/pricing" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">Pricing</Link>
            <Link to="/help" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">Help &amp; guides</Link>
            <Link to="/" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">Changelog</Link>
          </div>

          {/* Use cases. These pages only get crawled if something links to
              them — an orphan page is one Google finds late and ranks low. */}
          <div className="flex flex-col gap-4">
            <h3 className="text-[10px] font-bold text-[#525252] tracking-widest uppercase">Use cases</h3>
            {USE_CASES.map((uc) => (
              <Link
                key={uc.slug}
                to={`/for/${uc.slug}`}
                className="text-sm text-[#a3a3a3] hover:text-white transition-colors"
              >
                {uc.navLabel}
              </Link>
            ))}
          </div>

          {/* Company */}
          <div className="flex flex-col gap-4">
            <h3 className="text-[10px] font-bold text-[#525252] tracking-widest uppercase">Company</h3>
            <Link to="/" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">Blog</Link>
            <Link to="/" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">Contact</Link>
            <Link to="/" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">Feedback</Link>
          </div>

          {/* Legal */}
          <div className="flex flex-col gap-4">
            <h3 className="text-[10px] font-bold text-[#525252] tracking-widest uppercase">Legal</h3>
            {/* /privacy and /terms, not /legal/*: those render the same
                components but seo.ts folds their canonical onto these URLs.
                Linking the non-canonical copy internally spends crawl budget
                on a page we've already told Google to ignore. */}
            <Link to="/privacy" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">Privacy policy</Link>
            <Link to="/terms" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">Terms of service</Link>
            <Link to="/legal/recording-consent" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">Recording consent guide</Link>
            <Link to="/cookies" className="text-sm text-[#a3a3a3] hover:text-white transition-colors">Cookie policy</Link>
          </div>
        </div>
      </div>
      
      <div className="max-w-[1000px] mx-auto border-t border-[#262626] pt-8 text-center">
        <p className="text-xs text-[#525252]">
          © 2026 SoundInked. All rights reserved.
        </p>
      </div>
    </footer>
  );
}
