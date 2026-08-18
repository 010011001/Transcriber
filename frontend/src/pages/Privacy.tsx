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
            <p className="text-sm text-on-surface-variant">Last updated: August 11, 2026</p>
          </div>

          <div className="prose prose-sm max-w-none space-y-8 text-on-surface-variant leading-relaxed">

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">1. Who We Are</h2>
              <p>SoundInked is operated by Reymark Fallorina, an independent developer from the Philippines. When we say "SoundInked," "we," "us," or "our" in this policy, we mean Reymark Fallorina operating soundinked.com.</p>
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
              <p>Payments are processed by Dodo Payments. We never see or store your full card details. Dodo Payments may collect billing name, email and billing country — the country is required because Dodo acts as merchant of record and must determine, collect and remit the VAT, GST or sales tax that applies where you are.</p>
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

              <h3 className="text-base font-semibold text-on-surface mt-5 mb-2">Why we are allowed to do this</h3>
              <p className="mb-2">Data protection law asks us to name a lawful basis for each thing we do with your data, rather than just listing the activities. Ours are:</p>
              <div className="overflow-x-auto">
                <table className="w-full text-sm border border-outline/20 rounded-lg">
                  <thead className="bg-surface-container">
                    <tr>
                      <th className="text-left p-3 font-semibold text-on-surface">What we do</th>
                      <th className="text-left p-3 font-semibold text-on-surface">Lawful basis</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-outline/10">
                    {[
                      ["Run your account, transcribe your audio, generate AI content, apply credits", "Performance of our contract with you — this is the service you signed up for"],
                      ["Take payment and keep payment records", "Performance of our contract, and legal obligation for the record-keeping"],
                      ["Send account emails such as receipts, verification and password resets", "Performance of our contract"],
                      ["Keep the service secure, detect fraud and abuse, and keep short-lived server logs", "Our legitimate interest in running a service that is not abused"],
                      ["Improve the service using aggregate, non-identifying usage patterns", "Our legitimate interest in making the product better"],
                      ["Retain payment records for 7 years", "Legal obligation"],
                    ].map(([activity, basis]) => (
                      <tr key={activity} className="hover:bg-surface-container/50">
                        <td className="p-3 font-medium text-on-surface">{activity}</td>
                        <td className="p-3">{basis}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-2">We do not sell your data, and we do not use your transcripts or recordings to train AI models. Where we rely on legitimate interest, you can object — see section 7.</p>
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
                      ["Groq", "Audio transcription and voice synthesis (text-to-speech)", "Audio files, text to be spoken"],
                      ["AssemblyAI", "Live transcription", "Live audio streams"],
                      ["Ollama", "AI card generation, translations, AI assistant and Voice/Chat AI Assistant replies", "Transcript text"],
                      ["Dodo Payments", "Payment processing and tax compliance (merchant of record)", "Email, payment info, billing country"],
                      ["Supabase", "Database hosting and authentication", "All account data"],
                      ["Cloudflare", "Security, DNS, privacy-friendly traffic analytics, and temporary storage of large uploads (R2)", "IP address, web traffic, uploaded media"],
                      ["Amazon Web Services", "Server hosting (EC2)", "All data in transit and processing"],
                      ["Resend", "Transactional email (verification, password reset, billing notices)", "Email address, name"],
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
              <p className="mt-3 text-sm">
                Privacy policies of our processors:{' '}
                <a href="https://www.assemblyai.com/legal/privacy-policy" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">AssemblyAI</a>,{' '}
                <a href="https://groq.com/privacy" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Groq</a>,{' '}
                <a href="https://ollama.com/privacy" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Ollama</a>,{' '}
                <a href="https://supabase.com/privacy" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Supabase</a>,{' '}
                <a href="https://dodopayments.com/privacy-policy" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Dodo Payments</a>,{' '}
                <a href="https://www.cloudflare.com/privacypolicy/" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Cloudflare</a>,{' '}
                <a href="https://aws.amazon.com/privacy/" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">AWS</a>,{' '}
                <a href="https://resend.com/legal/privacy-policy" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Resend</a>.
              </p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">6. Cookies and Local Storage</h2>
              <p>We use secure, httpOnly session cookies to keep you logged in. These cookies are essential (not used for tracking), are only sent to SoundInked, and cannot be read by scripts running in the page.</p>
              <p className="mt-2">Cloudflare, our security provider, may set cookies on your browser for security purposes.</p>
              <p className="mt-2">We also measure aggregate traffic — page views, load times, country, and browser — using Cloudflare Web Analytics. It sets no cookies, does not fingerprint your device, and cannot identify you or follow you across other websites.</p>
              <p className="mt-2">You can clear cookies at any time through your browser settings. Clearing them will log you out of SoundInked. Cookies must be enabled to stay signed in.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">7. Your Rights</h2>
              <p className="mb-2">We grant these rights to every user, wherever you live, rather than only where a law requires them. If you are in the EEA or the UK, they broadly correspond to your rights under the GDPR. You have the right to:</p>
              <ul className="list-disc pl-5 space-y-1">
                <li><strong className="text-on-surface">Access and portability</strong> — download a copy of your personal data at any time from Profile → Download my data. It arrives as a structured JSON file containing your profile, transcripts, AI assistant profiles, credit history and payment records.</li>
                <li><strong className="text-on-surface">Correction</strong> — update inaccurate information (via Profile settings)</li>
                <li><strong className="text-on-surface">Deletion</strong> — delete your account and all associated data (via Profile → Danger Zone)</li>
                <li><strong className="text-on-surface">Objection</strong> — object to certain processing of your data</li>
                <li><strong className="text-on-surface">Restriction</strong> — ask us to pause processing your data while a question about it is being resolved, instead of deleting it outright</li>
              </ul>
              <p className="mt-2">For anything the self-serve tools don't cover, email us at <a href="mailto:support@soundinked.com" className="text-primary hover:underline">support@soundinked.com</a>. We will respond within 30 days.</p>
              <p className="mt-2">If you are in the EEA or the UK and you think we have handled your data wrongly, you can also complain to your national data protection authority. You do not have to raise it with us first, though we would rather you did so we can fix it.</p>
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
              <p>SoundInked is an international service, and using it necessarily means your data crosses borders. We would rather set out exactly where it goes than ask you to accept a vague clause.</p>
              <p className="mt-2"><strong className="text-on-surface">Where your data is processed:</strong> the service runs on Amazon Web Services in Sydney, Australia. Your account data, transcripts and uploaded media are handled there and by the providers listed in section 6, each operating in their own regions. Your data is not stored on the operator's own equipment.</p>
              <p className="mt-2"><strong className="text-on-surface">One exception, for transparency:</strong> when you transcribe a public video from a URL, the download is routed through a residential internet connection before the audio is transcribed, because video platforms block downloads originating from data centres. This applies only to URL-based transcription, and only to the media being fetched — nothing is stored there, and it does not apply to files you upload yourself.</p>
              <p className="mt-2">If you are in a region with specific rules about international data transfers — such as the EEA or the United Kingdom — please review the provider list in section 6 before using SoundInked, so you can decide whether those transfers are acceptable to you.</p>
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

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">13. Live Transcription and Conversation Data</h2>
              <p>When you use SoundInked's live transcription features, we process the audio from your microphone and, if selected, your system audio, to generate real-time transcriptions. We do not permanently store raw audio recordings on our servers. Transcription text is used to provide you with the transcription service and to generate AI assistant suggestions if enabled. We do not use the content of your transcriptions to train our AI models or those of our service providers. Your audio is processed in real time by AssemblyAI, our transcription provider. Transcription data is deleted from AssemblyAI's servers immediately after results are saved to our own database. For file and URL-based transcriptions, content is processed by Groq, which does not permanently retain prompts or outputs and does not use customer data for training. AI assistant suggestions are generated via Ollama's cloud inference service, which processes prompts transiently and does not use inputs or outputs to train AI models.</p>
              <p className="mt-2"><strong className="text-on-surface">Translator and voice features.</strong> When you use Live Translator, TTS Translator, or Voice/Chat AI Assistant, your microphone audio is transcribed by Groq (Whisper speech-to-text) or AssemblyAI depending on the language you select. Translations and Voice/Chat AI Assistant replies are generated via Ollama's cloud inference service. Synthesized speech for TTS Translator and Voice/Chat AI Assistant is generated by Groq's text-to-speech service. As with other transcription, raw audio is processed transiently and is not permanently stored on our servers; the resulting transcripts, translations, and Voice/Chat AI Assistant conversation transcripts are saved to your account like any other transcript and can be deleted by you at any time.</p>
              <p className="mt-2"><strong className="text-on-surface">URL transcription.</strong> When you submit a public video URL, we retrieve publicly available captions or the media itself from the hosting platform in order to produce your transcript. Transcripts of public URLs may be cached and reused across users who submit the same public URL, to improve speed and reduce cost. This cache contains only content that was publicly accessible at the URL you submitted — never your uploaded files or live sessions.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">14. AI Assistant and Knowledge Base Data</h2>
              <p>When you use the AI assistant or Voice/Chat AI Assistant features, you may create Knowledge Base profiles containing professional information, agent persona instructions, or other content. This content is stored securely in your account, used solely to provide AI suggestions during live sessions, and is never shared with other users or used to train AI models. You should not include sensitive personal information of third parties in your Knowledge Base. You can delete individual profiles or all Knowledge Base data at any time from your Profile settings.</p>
            </section>


          </div>

          <div className="mt-12 pt-8 border-t border-outline/20 flex gap-4 text-sm">
            <Link to="/terms" className="text-primary hover:underline">Terms of Service</Link>
            <Link to="/cookies" className="text-primary hover:underline">Cookie Policy</Link>
            <Link to="/legal/recording-consent" className="text-primary hover:underline">Recording Consent Guide</Link>
        </div>
      </div>
    </div>
  );
}
