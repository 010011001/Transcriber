import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AppWindow,
  Globe,
  Headphones,
  Shield,
  X,
  Copy,
  Check,
} from 'lucide-react';

// Detects whether the SoundInked extension is currently installed and active
// on this page. The extension's content script sets
// window.__soundinkedExtension = true at document_start. We re-check on
// focus too because the user may install the extension in another tab and
// return here expecting a different state.
function useExtensionInstalled() {
  const [installed, setInstalled] = useState<boolean>(() => {
    if (typeof window === 'undefined') return false;
    return (window as any).__soundinkedExtension === true;
  });

  useEffect(() => {
    const check = () => {
      setInstalled((window as any).__soundinkedExtension === true);
    };
    window.addEventListener('focus', check);
    // Also re-check periodically in case the user installs while staying
    // on the page. 2s is short enough to feel instant, long enough to
    // not waste CPU.
    const interval = window.setInterval(check, 2000);
    return () => {
      window.removeEventListener('focus', check);
      window.clearInterval(interval);
    };
  }, []);

  return installed;
}

// Small "copy to clipboard" button for the manual install steps. Falls back
// gracefully on browsers that block clipboard access.
function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1500);
        } catch {
          // No-op — some browsers block clipboard without a user gesture
          // context. The user can still copy the path manually.
        }
      }}
      className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-on-surface-variant hover:text-primary transition-colors px-2 py-1 rounded-md hover:bg-surface-container"
      aria-label="Copy to clipboard"
    >
      {copied ? <Check size={12} className="text-green-500" /> : <Copy size={12} />}
      {copied ? 'Copied' : 'Copy'}
    </button>
  );
}

export default function Extension() {
  // Always scroll to top when the page mounts — the user may have arrived
  // from a deep link to a specific FAQ anchor and we want consistent
  // behavior with the other public pages (Privacy, Terms, etc.).
  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);

  const extensionInstalled = useExtensionInstalled();

  return (
    <div className="w-full pt-8 pb-20 px-6">
      <div className="max-w-3xl mx-auto">

        {/* ── HERO ─────────────────────────────────────────────────── */}
        <div className="mb-12">
          <p className="text-xs font-bold text-primary uppercase tracking-widest mb-3">
            Browser Extension
          </p>
          <h1 className="text-4xl md:text-5xl font-extrabold text-on-surface mb-4 leading-tight">
            See your live transcript <br className="hidden sm:block" />
            on any tab.
          </h1>
          <p className="text-base text-on-surface-variant leading-relaxed max-w-2xl">
            Start a live transcription on SoundInked and a small floating
            panel follows you around — your meeting, your notes, your email,
            your reference docs. The transcript keeps rolling even when you
            switch tabs.
          </p>

          {extensionInstalled ? (
            <div className="mt-6 inline-flex items-center gap-2 px-4 py-2 rounded-full bg-green-500/10 border border-green-500/30 text-green-600 text-sm font-semibold">
              <Check size={16} />
              SoundInked extension is installed and active on this page.
            </div>
          ) : (
            <div className="mt-6 inline-flex items-center gap-2 px-4 py-2 rounded-full bg-primary/5 border border-primary/20 text-primary text-sm font-semibold">
              <Globe size={16} />
              Not detected on this browser — install instructions below.
            </div>
          )}
        </div>

        {/* ── WHAT IT DOES ────────────────────────────────────────── */}
        <section className="mb-14">
          <h2 className="text-2xl font-bold text-on-surface mb-5">
            What it does
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <FeatureCard
              icon={<Headphones size={20} className="text-primary" />}
              title="Follows you across tabs"
              body="Start a session on soundinked.com/live, then browse anywhere. The panel stays in the bottom-right corner of every tab until you stop."
            />
            <FeatureCard
              icon={<AppWindow size={20} className="text-primary" />}
              title="Draggable & minimizable"
              body="Drag the panel wherever you need it. Minimize it to a 48px header strip when you need the screen real estate."
            />
            <FeatureCard
              icon={<Shield size={20} className="text-primary" />}
              title="Stays on your machine"
              body="Audio never goes through the extension. The panel only mirrors the transcript text that the live page already receives."
            />
            <FeatureCard
              icon={<X size={20} className="text-primary" />}
              title="One click to stop"
              body="Stop the session from anywhere — the floating panel's red Stop button, the soundinked.com page, or close the browser."
            />
          </div>
        </section>

        {/* ── INSTALL: CHROME ─────────────────────────────────────── */}
        <section className="mb-14 scroll-mt-20" id="chrome">
          <h2 className="text-2xl font-bold text-on-surface mb-2">
            Install on Chrome, Edge, Brave, or Opera
          </h2>
          <p className="text-sm text-on-surface-variant mb-6">
            These browsers all use the same extension format (Chromium MV3).
            The extension is not yet listed on the Chrome Web Store — until
            then, install it as an unpacked extension.
          </p>

          <ol className="space-y-4 text-sm text-on-surface-variant">
            <Step n={1} title="Download the extension folder">
              <p>
                Grab the latest build from the{' '}
                <a
                  href="https://github.com/"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-primary font-semibold hover:underline"
                >
                  SoundInked GitHub releases
                </a>
                {' '}page. You're looking for{' '}
                <code className="px-1.5 py-0.5 rounded bg-surface-container text-on-surface text-[12px] font-mono">
                  soundinked-extension-chromium.zip
                </code>
                . Unzip it anywhere you'll remember.
              </p>
            </Step>

            <Step n={2} title="Open the Extensions page">
              <p>
                Navigate to{' '}
                <code className="px-1.5 py-0.5 rounded bg-surface-container text-on-surface text-[12px] font-mono">
                  chrome://extensions
                </code>
                {' '}(or{' '}
                <code className="px-1.5 py-0.5 rounded bg-surface-container text-on-surface text-[12px] font-mono">
                  edge://extensions
                </code>
                {' '}for Edge). Toggle <strong>Developer mode</strong> on
                in the top right.
              </p>
            </Step>

            <Step n={3} title="Load the unpacked extension">
              <p>
                Click <strong>Load unpacked</strong> in the top left, then
                select the unzipped folder. You should see "SoundInked Live
                Transcript" appear in your extensions list.
              </p>
            </Step>

            <Step n={4} title="Pin it (optional)">
              <p>
                Click the puzzle-piece icon in your browser toolbar, then
                the pin icon next to SoundInked. This puts the extension
                icon in your toolbar for easy access.
              </p>
            </Step>
          </ol>

          <div className="mt-6 p-4 rounded-lg bg-surface-container border border-outline/20 text-[13px] text-on-surface-variant leading-relaxed">
            <strong className="text-on-surface">Note:</strong> Chromium
            will show a small "Developer mode" warning banner at the top
            of the extensions page. This is normal for unpacked extensions
            and is the trade-off for using the extension before it's on
            the Chrome Web Store. You can dismiss the warning — it does
            not affect the extension's behavior.
          </div>
        </section>

        {/* ── INSTALL: FIREFOX ────────────────────────────────────── */}
        <section className="mb-14 scroll-mt-20" id="firefox">
          <h2 className="text-2xl font-bold text-on-surface mb-2">
            Install on Firefox
          </h2>
          <p className="text-sm text-on-surface-variant mb-6">
            Firefox uses the older MV2 extension format. The build is a
            "temporary add-on" — it works fully but is removed when
            Firefox restarts. We re-publish for every major release.
          </p>

          <ol className="space-y-4 text-sm text-on-surface-variant">
            <Step n={1} title="Download the extension">
              <p>
                Grab{' '}
                <code className="px-1.5 py-0.5 rounded bg-surface-container text-on-surface text-[12px] font-mono">
                  soundinked-extension-firefox.zip
                </code>
                {' '}from the SoundInked GitHub releases page and unzip it.
              </p>
            </Step>

            <Step n={2} title="Open the Add-ons debugger">
              <p>
                Navigate to{' '}
                <code className="px-1.5 py-0.5 rounded bg-surface-container text-on-surface text-[12px] font-mono">
                  about:debugging#/runtime/this-firefox
                </code>
                {' '}in Firefox.
              </p>
            </Step>

            <Step n={3} title="Load the temporary add-on">
              <p>
                Click <strong>Load Temporary Add-on…</strong>, then
                navigate into the unzipped folder and select{' '}
                <code className="px-1.5 py-0.5 rounded bg-surface-container text-on-surface text-[12px] font-mono">
                  manifest.json
                </code>
                . The extension is now active.
              </p>
            </Step>
          </ol>

          <div className="mt-6 p-4 rounded-lg bg-surface-container border border-outline/20 text-[13px] text-on-surface-variant leading-relaxed">
            <strong className="text-on-surface">Note:</strong> Temporary
            add-ons are cleared on Firefox restart. For a permanent
            install, we'd need to sign the extension through addons.mozilla.org
            (AMO) — that's on our roadmap. Until then, the
            <strong> 24-hour re-install</strong> workflow above is what
            we recommend.
          </div>
        </section>

        {/* ── DEVELOPER / BUILD FROM SOURCE ───────────────────────── */}
        <section className="mb-14 scroll-mt-20" id="source">
          <h2 className="text-2xl font-bold text-on-surface mb-2">
            Build it yourself
          </h2>
          <p className="text-sm text-on-surface-variant mb-6">
            Prefer to read the code first? The extension is open source
            and has zero npm dependencies. You'll need Node.js 18+ on
            your machine.
          </p>

          <div className="rounded-xl bg-surface-container border border-outline/20 overflow-hidden">
            <div className="flex items-center justify-between px-4 py-2 border-b border-outline/20 bg-surface-container-high">
              <span className="text-[11px] font-bold text-on-surface-variant uppercase tracking-widest">
                Terminal
              </span>
              <CopyButton
                text={'cd soundinked-extension\nnode build.js'}
              />
            </div>
            <pre className="px-4 py-3 text-[13px] font-mono text-on-surface overflow-x-auto leading-relaxed">
{`git clone https://github.com/YOUR-USER/soundinked.git
cd soundinked/soundinked-extension
node build.js
# Then load dist/chromium/ as an unpacked extension
# (see Chrome instructions above)`}
            </pre>
          </div>
        </section>

        {/* ── PRIVACY ─────────────────────────────────────────────── */}
        <section className="mb-14 scroll-mt-20" id="privacy">
          <h2 className="text-2xl font-bold text-on-surface mb-2">
            What the extension sees
          </h2>
          <p className="text-sm text-on-surface-variant mb-6">
            We try to be aggressive about minimizing what the extension
            touches. Here's the full list:
          </p>

          <ul className="space-y-3 text-sm text-on-surface-variant">
            <PrivacyItem>
              The extension <strong>reads</strong> the auth token from
              the live page's <code className="px-1 py-0.5 rounded bg-surface-container text-on-surface text-[12px] font-mono">window.postMessage</code>{' '}
              when you start a session. It does not read or store any
              other page content.
            </PrivacyItem>
            <PrivacyItem>
              The token is stored in{' '}
              <code className="px-1 py-0.5 rounded bg-surface-container text-on-surface text-[12px] font-mono">chrome.storage.session</code>,
              which is wiped by the browser on shutdown. Never on disk.
              Never in localStorage.
            </PrivacyItem>
            <PrivacyItem>
              The extension opens a single WebSocket to{' '}
              <code className="px-1 py-0.5 rounded bg-surface-container text-on-surface text-[12px] font-mono">wss://api.soundinked.com/ws/live</code>{' '}
              and only while a session is active.
            </PrivacyItem>
            <PrivacyItem>
              No analytics, no telemetry, no background pings, no
              third-party network calls.
            </PrivacyItem>
            <PrivacyItem>
              The panel is hidden on every tab by default — it only
              appears when a live session is in progress.
            </PrivacyItem>
          </ul>
        </section>

        {/* ── FAQ ─────────────────────────────────────────────────── */}
        <section className="mb-14">
          <h2 className="text-2xl font-bold text-on-surface mb-5">
            Common questions
          </h2>

          <FaqItem q="Does the extension record my audio?">
            No. The extension is a pure UI mirror — your audio is captured
            by the soundinked.com web app via your browser's built-in
            microphone APIs, not by the extension. The extension only
            displays the transcript text the web app already receives.
          </FaqItem>

          <FaqItem q="Why does the Chrome install say 'Developer mode'?">
            Until we publish to the Chrome Web Store, the extension has
            to be loaded as an "unpacked" extension, which requires
            Developer mode. Once we're on the store, you'll be able to
            install with one click and no warning banner.
          </FaqItem>

          <FaqItem q="Will the extension slow down my browser?">
            No. It only injects a single content script (~25 KB, no
            dependencies) and only opens a WebSocket while a session is
            active. The Shadow DOM panel uses minimal CPU even with
            long transcripts.
          </FaqItem>

          <FaqItem q="The panel didn't appear. What now?">
            <ol className="list-decimal pl-5 mt-2 space-y-1">
              <li>Make sure you started a session on the Live page.</li>
              <li>Check that the extension is enabled in your browser's extension list.</li>
              <li>Refresh the tab you want the panel on.</li>
              <li>If it still doesn't show, open the browser's extension error log and email us.</li>
            </ol>
          </FaqItem>
        </section>

        {/* ── CTA ─────────────────────────────────────────────────── */}
        <section className="mb-4 p-6 rounded-2xl bg-gradient-to-br from-primary/5 to-[#6366f1]/5 border border-primary/20">
          <h3 className="text-xl font-bold text-on-surface mb-2">
            Ready to try it?
          </h3>
          <p className="text-sm text-on-surface-variant mb-5">
            Pick your browser above and follow the four steps. The whole
            thing takes about 60 seconds.
          </p>
          <div className="flex flex-col sm:flex-row gap-3">
            <a
              href="#chrome"
              className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg bg-primary text-on-primary text-sm font-bold hover:bg-primary/90 transition-colors"
            >
              <AppWindow size={16} /> Chrome / Edge / Brave
            </a>
            <a
              href="#firefox"
              className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg bg-surface-container text-on-surface text-sm font-bold border border-outline/30 hover:bg-surface-container-high transition-colors"
            >
              <Globe size={16} /> Firefox
            </a>
            <Link
              to="/live"
              className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg text-primary text-sm font-bold hover:bg-primary/10 transition-colors"
            >
              <Headphones size={16} /> Go to Live page
            </Link>
          </div>
        </section>

        <p className="text-xs text-on-surface-variant text-center mt-8">
          Found a bug? Email{' '}
          <a
            href="mailto:support@soundinked.com"
            className="text-primary hover:underline font-semibold"
          >
            support@soundinked.com
          </a>
        </p>
      </div>
    </div>
  );
}

// ── Sub-components (kept local because they're specific to this page) ──────

function FeatureCard({
  icon,
  title,
  body,
}: {
  icon: React.ReactNode;
  title: string;
  body: string;
}) {
  return (
    <div className="p-4 rounded-xl bg-surface-container border border-outline/20">
      <div className="flex items-center gap-2 mb-2">
        {icon}
        <h3 className="text-sm font-bold text-on-surface">{title}</h3>
      </div>
      <p className="text-[13px] text-on-surface-variant leading-relaxed">
        {body}
      </p>
    </div>
  );
}

function Step({
  n,
  title,
  children,
}: {
  n: number;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <li className="flex gap-4">
      <div className="shrink-0 w-7 h-7 rounded-full bg-primary text-on-primary text-[13px] font-bold flex items-center justify-center">
        {n}
      </div>
      <div className="flex-1 pt-0.5">
        <h3 className="text-[14px] font-bold text-on-surface mb-1">{title}</h3>
        <div className="text-[13px] text-on-surface-variant leading-relaxed">
          {children}
        </div>
      </div>
    </li>
  );
}

function PrivacyItem({ children }: { children: React.ReactNode }) {
  return (
    <li className="flex gap-3">
      <Check size={16} className="text-green-500 shrink-0 mt-0.5" />
      <span className="leading-relaxed">{children}</span>
    </li>
  );
}

function FaqItem({
  q,
  children,
}: {
  q: string;
  children: React.ReactNode;
}) {
  return (
    <details className="group mb-2 p-4 rounded-lg bg-surface-container border border-outline/20 [&[open]]:border-primary/30">
      <summary className="cursor-pointer text-[14px] font-bold text-on-surface list-none flex items-center justify-between">
        {q}
        <span className="text-on-surface-variant group-open:rotate-45 transition-transform text-xl leading-none">
          +
        </span>
      </summary>
      <div className="mt-2 text-[13px] text-on-surface-variant leading-relaxed">
        {children}
      </div>
    </details>
  );
}
