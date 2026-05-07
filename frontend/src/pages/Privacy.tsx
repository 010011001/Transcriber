import { useEffect } from 'react';
import { Link } from 'react-router-dom';

export default function Privacy() {
  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);

  return (
    <div className="w-full pt-8 pb-16 px-6">
      <div className="max-w-3xl mx-auto">
        <div className="mb-10">
            <p className="text-xs font-bold text-primary uppercase tracking-widest mb-3">Legal</p>
            <h1 className="text-4xl font-extrabold text-on-surface mb-2">Privacy Policy</h1>
            <p className="text-sm text-on-surface-variant">Last updated: May 3, 2026</p>
          </div>

          <div className="prose prose-sm max-w-none space-y-8 text-on-surface-variant leading-relaxed">

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">1. Who We Are</h2>
              <p>SoundInked is operated by Reymark Fallorina, an independent developer based in the Philippines. When we say "SoundInked," "we," "us," or "our" in this policy, we mean Reymark Fallorina operating soundinked.com.</p>
              <p className="mt-2">Contact: <a href="mailto:support@soundinked.com" className="text-primary hover:underline">support@soundinked.com</a></p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">2. What Information We Collect</h2>
              <p className="font-semibold text-on-surface mb-2">Information you provide directly:</p>
              <ul className="list-disc pl-5 space-y-1">
                <li>Full name</li>
                <li>Email address</li>
                <li>Date of birth</li>
                <li>Gender</li>
                <li>Phone number (optional)</li>
                <li>Profile photo (optional)</li>
                <li>Audio and video files you upload for transcription</li>
              </ul>
              <p className="font-semibold text-on-surface mt-4 mb-2">Information collected automatically:</p>
              <ul className="list-disc pl-5 space-y-1">
                <li>IP address</li>
                <li>Browser type and version</li>
                <li>Pages visited and features used</li>
                <li>Date and time of access</li>
                <li>Device information</li>
              </ul>
              <p className="font-semibold text-on-surface mt-4 mb-2">Payment information:</p>
              <p>Payments are processed by Stripe. We never see or store your full card details. Stripe may collect billing name and email.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">3. How We Use Your Information</h2>
              <ul className="list-disc pl-5 space-y-1">
                <li>Create and manage your account</li>
                <li>Process transcriptions and generate AI content</li>
                <li>Process payments and manage credits</li>
                <li>Send account-related emails (receipts, password resets)</li>
                <li>Improve our service</li>
                <li>Detect and prevent fraud or abuse</li>
                <li>Comply with legal obligations</li>
              </ul>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">4. How We Store Your Information</h2>
              <p>Your data is stored on Supabase, a secure cloud database platform. We implement reasonable security measures including encrypted connections (HTTPS) and access controls.</p>
              <p className="mt-2">Audio and video files you upload are deleted immediately after transcription is complete. Transcripts are stored until you delete them or delete your account. URL-level transcript cache (shared across users for the same public video) may be retained to improve service performance.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">5. Third-Party Services</h2>
              <p className="mb-3">To operate SoundInked, your data passes through these trusted third-party services:</p>
              <div className="overflow-x-auto">
                <table className="w-full text-sm border border-outline/20 rounded-lg overflow-hidden">
                  <thead className="bg-surface-container">
                    <tr>
                      <th className="text-left p-3 font-semibold text-on-surface">Service</th>
                      <th className="text-left p-3 font-semibold text-on-surface">Purpose</th>
                      <th className="text-left p-3 font-semibold text-on-surface">Data shared</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-outline/10">
                    {[
                      ["Groq", "Audio transcription", "Audio files"],
                      ["Ollama / qwen3.5", "AI card generation", "Transcript text"],
                      ["Stripe", "Payment processing", "Email, payment info"],
                      ["Supabase", "Database hosting", "All account data"],
                      ["Cloudflare", "Security and DNS", "IP address, web traffic"],
                      ["Google AdSense", "Advertising (free users)", "Usage data, cookies"],
                    ].map(([service, purpose, data]) => (
                      <tr key={service} className="hover:bg-surface-container/50">
                        <td className="p-3 font-medium text-on-surface">{service}</td>
                        <td className="p-3">{purpose}</td>
                        <td className="p-3">{data}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">6. Cookies and Local Storage</h2>
              <p>We use browser localStorage to store your authentication token so you stay logged in. This is not a traditional cookie and does not track you across websites.</p>
              <p className="mt-2">Cloudflare, our security provider, may set cookies on your browser for security purposes. Google AdSense, shown to free-tier users only, uses cookies to serve relevant advertisements. Paid subscribers (Basic and Pro) do not see ads and are not subject to AdSense cookies.</p>
              <p className="mt-2">You can clear localStorage and cookies at any time through your browser settings. Clearing them will log you out of SoundInked.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">7. Your Rights</h2>
              <p className="mb-2">Under the Philippines Data Privacy Act of 2012, you have the right to:</p>
              <ul className="list-disc pl-5 space-y-1">
                <li><strong className="text-on-surface">Access</strong> — request a copy of your personal data</li>
                <li><strong className="text-on-surface">Correction</strong> — update inaccurate information (via Profile settings)</li>
                <li><strong className="text-on-surface">Deletion</strong> — delete your account and associated data (via Profile → Danger Zone)</li>
                <li><strong className="text-on-surface">Objection</strong> — object to certain processing of your data</li>
                <li><strong className="text-on-surface">Data portability</strong> — request your data in a portable format</li>
              </ul>
              <p className="mt-2">To exercise any of these rights, email us at <a href="mailto:support@soundinked.com" className="text-primary hover:underline">support@soundinked.com</a>. We will respond within 30 days.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">8. Data Retention</h2>
              <div className="overflow-x-auto">
                <table className="w-full text-sm border border-outline/20 rounded-lg overflow-hidden">
                  <thead className="bg-surface-container">
                    <tr>
                      <th className="text-left p-3 font-semibold text-on-surface">Data</th>
                      <th className="text-left p-3 font-semibold text-on-surface">Retention period</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-outline/10">
                    {[
                      ["Account information", "Until account deletion"],
                      ["Transcripts", "Until deleted by user or account deletion"],
                      ["Audio/video uploads", "Deleted immediately after transcription"],
                      ["Payment records", "7 years (legal requirement)"],
                      ["Server logs", "30 days"],
                    ].map(([data, retention]) => (
                      <tr key={data} className="hover:bg-surface-container/50">
                        <td className="p-3 font-medium text-on-surface">{data}</td>
                        <td className="p-3">{retention}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">9. Children's Privacy</h2>
              <p>SoundInked is not intended for users under 13 years of age. We do not knowingly collect personal information from children under 13. If you believe a child has provided us with personal information, contact us at <a href="mailto:support@soundinked.com" className="text-primary hover:underline">support@soundinked.com</a>.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">10. International Users</h2>
              <p>SoundInked is operated from the Philippines. If you access our service from outside the Philippines, your data may be transferred to and processed in the Philippines and other countries where our service providers operate. By using SoundInked, you consent to this transfer.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">11. Changes to This Policy</h2>
              <p>We may update this Privacy Policy from time to time. We will notify you of significant changes by email or by posting a notice on the website.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">12. Contact Us</h2>
              <p>Email: <a href="mailto:support@soundinked.com" className="text-primary hover:underline">support@soundinked.com</a></p>
              <p>Website: <a href="https://soundinked.com" className="text-primary hover:underline">soundinked.com</a></p>
            </section>

          </div>

          <div className="mt-12 pt-8 border-t border-outline/20 flex gap-4 text-sm">
            <Link to="/terms" className="text-primary hover:underline">Terms of Service</Link>
            <Link to="/cookies" className="text-primary hover:underline">Cookie Policy</Link>
        </div>
      </div>
    </div>
  );
}
