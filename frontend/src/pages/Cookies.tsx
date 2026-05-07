import { useEffect } from 'react';
import { Link } from 'react-router-dom';

export default function Cookies() {
  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);

  return (
    <div className="w-full pt-8 pb-16 px-6">
      <div className="max-w-3xl mx-auto">
        <div className="mb-10">
            <p className="text-xs font-bold text-primary uppercase tracking-widest mb-3">Legal</p>
            <h1 className="text-4xl font-extrabold text-on-surface mb-2">Cookie Policy</h1>
            <p className="text-sm text-on-surface-variant">Last updated: May 3, 2026</p>
          </div>

          <div className="space-y-8 text-on-surface-variant leading-relaxed">

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">1. Overview</h2>
              <p>This Cookie Policy explains how SoundInked (soundinked.com), operated by Reymark Fallorina, uses cookies and similar technologies when you visit our website.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">2. What Are Cookies</h2>
              <p>Cookies are small text files stored on your device by your browser when you visit a website. SoundInked primarily uses browser localStorage rather than traditional cookies for core functionality. However, some third-party services we use may set cookies on your device.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">3. What We Use</h2>

              <p className="font-semibold text-on-surface mb-3">localStorage (not a cookie):</p>
              <div className="overflow-x-auto mb-6">
                <table className="w-full text-sm border border-outline/20 rounded-lg overflow-hidden">
                  <thead className="bg-surface-container">
                    <tr>
                      <th className="text-left p-3 font-semibold text-on-surface">Name</th>
                      <th className="text-left p-3 font-semibold text-on-surface">Purpose</th>
                      <th className="text-left p-3 font-semibold text-on-surface">Expires</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr className="border-t border-outline/10">
                      <td className="p-3 font-mono text-xs text-on-surface">soundink_token</td>
                      <td className="p-3">Keeps you logged in</td>
                      <td className="p-3">Until you log out or clear browser data</td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <p className="font-semibold text-on-surface mb-3">Cloudflare cookies (security):</p>
              <div className="overflow-x-auto mb-6">
                <table className="w-full text-sm border border-outline/20 rounded-lg overflow-hidden">
                  <thead className="bg-surface-container">
                    <tr>
                      <th className="text-left p-3 font-semibold text-on-surface">Name</th>
                      <th className="text-left p-3 font-semibold text-on-surface">Purpose</th>
                      <th className="text-left p-3 font-semibold text-on-surface">Expires</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-outline/10">
                    {[
                      ["__cf_buid", "Bot detection and security", "1 year"],
                      ["cf_clearance", "Security challenge verification", "1 year"],
                    ].map(([name, purpose, expires]) => (
                      <tr key={name}>
                        <td className="p-3 font-mono text-xs text-on-surface">{name}</td>
                        <td className="p-3">{purpose}</td>
                        <td className="p-3">{expires}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <p className="font-semibold text-on-surface mb-3">Google AdSense cookies (free users only):</p>
              <div className="overflow-x-auto">
                <table className="w-full text-sm border border-outline/20 rounded-lg overflow-hidden">
                  <thead className="bg-surface-container">
                    <tr>
                      <th className="text-left p-3 font-semibold text-on-surface">Name</th>
                      <th className="text-left p-3 font-semibold text-on-surface">Purpose</th>
                      <th className="text-left p-3 font-semibold text-on-surface">Expires</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-outline/10">
                    {[
                      ["__gads", "Ad personalization", "2 years"],
                      ["__gpi", "Ad frequency capping", "1 year"],
                      ["IDE", "Ad targeting by Google", "1 year"],
                    ].map(([name, purpose, expires]) => (
                      <tr key={name}>
                        <td className="p-3 font-mono text-xs text-on-surface">{name}</td>
                        <td className="p-3">{purpose}</td>
                        <td className="p-3">{expires}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-3 text-sm bg-primary/5 border border-primary/20 rounded-lg p-3">
                ✦ AdSense cookies only apply to free tier users. Basic and Pro subscribers do not see ads.
              </p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">4. How to Control Cookies</h2>
              <p className="mb-3">You can control and delete cookies through your browser settings:</p>
              <ul className="list-disc pl-5 space-y-1">
                <li><strong className="text-on-surface">Chrome:</strong> Settings → Privacy and Security → Cookies</li>
                <li><strong className="text-on-surface">Firefox:</strong> Settings → Privacy & Security → Cookies and Site Data</li>
                <li><strong className="text-on-surface">Safari:</strong> Preferences → Privacy → Manage Website Data</li>
                <li><strong className="text-on-surface">Edge:</strong> Settings → Cookies and Site Permissions</li>
              </ul>
              <p className="mt-3">Note: Clearing your auth token from localStorage will log you out of SoundInked.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">5. Opting Out of Ad Cookies</h2>
              <p>To opt out of Google AdSense personalized advertising:</p>
              <ul className="list-disc pl-5 space-y-1 mt-2">
                <li>Visit <a href="https://adssettings.google.com" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Google Ad Settings</a></li>
                <li>Or use the <a href="https://optout.networkadvertising.org" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">NAI opt-out tool</a></li>
              </ul>
              <p className="mt-2">Alternatively, upgrading to Basic or Pro removes all ads and ad-related cookies entirely.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">6. Changes to This Policy</h2>
              <p>We may update this Cookie Policy as our service evolves. The "Last updated" date reflects the most recent revision.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">7. Contact</h2>
              <p>Email: <a href="mailto:support@soundinked.com" className="text-primary hover:underline">support@soundinked.com</a></p>
              <p>Website: <a href="https://soundinked.com" className="text-primary hover:underline">soundinked.com</a></p>
            </section>

          </div>

          <div className="mt-12 pt-8 border-t border-outline/20 flex gap-4 text-sm">
            <Link to="/privacy" className="text-primary hover:underline">Privacy Policy</Link>
            <Link to="/terms" className="text-primary hover:underline">Terms of Service</Link>
        </div>
      </div>
    </div>
  );
}
