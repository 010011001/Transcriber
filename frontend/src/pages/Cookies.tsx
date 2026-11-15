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
            <p className="text-sm text-on-surface-variant">Last updated: November 15, 2026</p>
          </div>

          <div className="space-y-8 text-on-surface-variant leading-relaxed">

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">1. Overview</h2>
              <p>This Cookie Policy explains how SoundInked (soundinked.com), operated by Reymark Fallorina, uses cookies and similar technologies when you visit our website.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">2. What Are Cookies</h2>
              <p>Cookies are small text files stored on your device by your browser when you visit a website. SoundInked uses essential first-party cookies to keep you signed in, and some third-party services we use may set their own cookies on your device.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">3. What We Use</h2>

              <p className="font-semibold text-on-surface mb-3">SoundInked session cookies (essential, httpOnly — not readable by page scripts):</p>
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
                    <tr className="border-t border-outline/10">
                      <td className="p-3 font-mono text-xs text-on-surface">si_access</td>
                      <td className="p-3">Keeps you logged in</td>
                      <td className="p-3">1 hour (renewed automatically while you use the site)</td>
                    </tr>
                    <tr>
                      <td className="p-3 font-mono text-xs text-on-surface">si_refresh</td>
                      <td className="p-3">Renews your session so you stay logged in</td>
                      <td className="p-3">30 days, or when you log out</td>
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
                      ["__cf_bm (where enabled)", "Bot detection and security", "Normally 30 minutes of inactivity"],
                      ["cf_clearance (when a challenge is used)", "Security challenge verification", "Duration depends on Cloudflare security configuration; check your browser’s cookie expiry"],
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
              <p className="text-sm">Cloudflare security cookies depend on the protections used for your request. See <a href="https://developers.cloudflare.com/fundamentals/reference/policies-compliances/cloudflare-cookies/" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Cloudflare’s cookie documentation</a>. These security cookies are separate from Cloudflare Web Analytics, which does not use analytics cookies or device fingerprinting.</p>

              <h3 className="font-semibold text-on-surface mt-6 mb-2">Browser storage and embedded chat</h3>
              <p>SoundInked uses local storage to remember preferences, dismissed hints, first-run guidance and live-session interface settings. These entries can remain until you clear site data. Your SoundInked login tokens are carried in httpOnly cookies, not local storage.</p>
              <p className="mt-2">The text-only website chat widget keeps a signed visitor session token in page memory, uses it to continue that chat and does not require a SoundInked login or microphone access. Clearing cookies or closing the page does not necessarily delete conversation records already saved on the server; see the <Link to="/privacy" className="text-primary hover:underline">Privacy Policy</Link>.</p>
              <p className="mt-2">Connected services, including payment checkout or a website hosting our widget, may use their own cookies under their own policies. This policy describes SoundInked’s storage and does not replace that website’s notice.</p>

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
              <p className="mt-3">Note: Clearing or blocking SoundInked's cookies will log you out. Cookies must be enabled to sign in.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">5. Changes to This Policy</h2>
              <p>We may update this Cookie Policy as our service evolves. The "Last updated" date reflects the most recent revision.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">6. Contact</h2>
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
