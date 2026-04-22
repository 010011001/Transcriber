import React from 'react';
import { Link } from 'react-router-dom';
import { History } from 'lucide-react';

export default function Footer() {
  return (
    <footer className="w-full bg-surface-container-low border-t border-outline/30 pt-16 pb-12 px-6 mt-auto">
      <div className="max-w-[1200px] mx-auto flex flex-col md:flex-row gap-12 justify-between">
        {/* Brand & Description */}
        <div className="flex flex-col items-start max-w-sm">
          <Link to="/" className="flex items-center gap-3 no-underline shrink-0 mb-4">
            <div className="w-10 h-10 rounded-xl bg-surface border border-outline flex items-center justify-center text-primary shadow-sm hover:-translate-y-0.5 transition-transform">
              <History className="w-6 h-6 stroke-2" />
            </div>
            <span className="text-xl font-bold font-display text-on-surface tracking-tight">SoundInked</span>
          </Link>
          <p className="text-sm text-on-surface-variant leading-relaxed">
            Turn any audio or video into accurate transcripts, summaries, and searchable notes — in seconds.
          </p>
        </div>

        {/* Links Grid */}
        <div className="flex flex-wrap gap-12 sm:gap-20">
          {/* Product */}
          <div className="flex flex-col gap-4">
            <h3 className="text-xs font-bold text-on-surface tracking-widest uppercase">Product</h3>
            <Link to="/" className="text-sm text-on-surface-variant hover:text-primary transition-colors">Transcribe</Link>
            <Link to="/" className="text-sm text-on-surface-variant hover:text-primary transition-colors">SoundInked AI</Link>
            <Link to="/pricing" className="text-sm text-on-surface-variant hover:text-primary transition-colors">Pricing</Link>
            <div className="flex items-center gap-2 cursor-not-allowed">
              <span className="text-sm text-on-surface-variant/70">Changelog</span>
              <span className="px-1.5 py-0.5 text-[10px] font-bold bg-primary-fixed text-primary rounded uppercase tracking-wider">Soon</span>
            </div>
          </div>

          {/* Company */}
          <div className="flex flex-col gap-4">
            <h3 className="text-xs font-bold text-on-surface tracking-widest uppercase">Company</h3>
            <div className="flex items-center gap-2 cursor-not-allowed">
              <span className="text-sm text-on-surface-variant/70">About</span>
              <span className="px-1.5 py-0.5 text-[10px] font-bold bg-primary-fixed text-primary rounded uppercase tracking-wider">Soon</span>
            </div>
            <div className="flex items-center gap-2 cursor-not-allowed">
              <span className="text-sm text-on-surface-variant/70">Blog</span>
              <span className="px-1.5 py-0.5 text-[10px] font-bold bg-primary-fixed text-primary rounded uppercase tracking-wider">Soon</span>
            </div>
            <Link to="/" className="text-sm text-on-surface-variant hover:text-primary transition-colors">Contact</Link>
            <Link to="/" className="text-sm text-on-surface-variant hover:text-primary transition-colors">Feedback</Link>
          </div>

          {/* Legal */}
          <div className="flex flex-col gap-4">
            <h3 className="text-xs font-bold text-on-surface tracking-widest uppercase">Legal</h3>
            <Link to="/" className="text-sm text-on-surface-variant hover:text-primary transition-colors">Privacy policy</Link>
            <Link to="/" className="text-sm text-on-surface-variant hover:text-primary transition-colors">Terms of service</Link>
            <Link to="/" className="text-sm text-on-surface-variant hover:text-primary transition-colors">Cookie policy</Link>
          </div>
        </div>
      </div>
    </footer>
  );
}
