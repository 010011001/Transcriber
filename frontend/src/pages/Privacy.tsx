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
            <p className="text-sm text-on-surface-variant">Last updated: November 19, 2026</p>
            <p className="mt-3 text-sm text-on-surface-variant">This update covers the move from conversational Voice AI to text-only Chat Assistant, the Knowledge Library, and current processing and storage arrangements.</p>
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
                <li>Chat messages, saved conversations, assistant instructions, greetings and knowledge profile sections</li>
                <li>CVs, project and workflow documents: filenames, titles, tags, extracted text, pending replacement text and assistant document selections</li>
                <li>Recording-notice acknowledgements, connected-service settings and information you submit through an assistant, such as booking details</li>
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
                      ["Run your account, transcribe audio, index selected documents, answer chats, generate AI content and apply credits", "Performance of our contract with you — this is the service you signed up for"],
                      ["Take payment and keep payment records", "Performance of our contract, and legal obligation for the record-keeping"],
                      ["Send account emails such as receipts, verification and password resets", "Performance of our contract"],
                      ["Keep the service secure, detect fraud and abuse, and keep short-lived server logs", "Our legitimate interest in running a service that is not abused"],
                      ["Improve the service using aggregate, non-identifying usage patterns", "Our legitimate interest in making the product better"],
                      ["Keep records required by applicable tax, accounting or dispute rules", "Legal obligation where applicable"],
                    ].map(([activity, basis]) => (
                      <tr key={activity} className="hover:bg-surface-container/50">
                        <td className="p-3 font-medium text-on-surface">{activity}</td>
                        <td className="p-3">{basis}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-2">We do not sell your data or train our own AI models on your content. External AI providers process content to deliver the requested features; their retention and model-improvement rules depend on their terms and the service account settings described in section 5. Where we rely on legitimate interest, you can object — see section 7.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">4. How We Store Your Information</h2>
              <p>Account records, transcripts, assistant settings and Knowledge Library text are stored in Supabase. Application processing, temporary files, Redis queues and the AI worker run on operator-managed equipment. Large media uploads may pass through Cloudflare R2. We use HTTPS for browser connections and access controls for account data.</p>
              <p className="mt-2">Transcription media is temporary working data, with cleanup during processing. Failed or interrupted jobs and unsuccessful cleanup can leave temporary copies that require later cleanup; deletion is not guaranteed to be immediate. Knowledge uploads are different: original file binaries are not retained as library files; their extracted text is retained in your account. Upload handling may use temporary working storage. Public-URL transcripts may be cached and reused across users. See section 8 for retention and deletion limits.</p>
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
                      ["OpenAI (Codex)", "AI cards, CV extraction, translations, live coaching and Chat Assistant replies", "Instructions, chat messages and history, relevant transcript or knowledge text, CV text and tool results as needed for the requested feature"],
                      ["Dodo Payments", "Payment processing and tax compliance (merchant of record)", "Email, payment info, billing country"],
                      ["Supabase", "Database hosting and authentication", "All account data"],
                      ["Cloudflare", "Security, DNS, traffic analytics, temporary media storage and encrypted database backups (R2)", "IP address, web traffic, uploaded media and encrypted backup objects"],
                      ["Resend", "Transactional email (verification, password reset, billing notices)", "Email address, name"],
                      ["Connected services you enable", "Website chat, Facebook Messenger, calendar bookings and configured webhooks or tools", "Messages, booking details, saved conversation events or other information needed by your configured integration"],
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
                <a href="https://openai.com/policies/privacy-policy/" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">OpenAI</a>,{' '}
                <a href="https://supabase.com/privacy" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Supabase</a>,{' '}
                <a href="https://dodopayments.com/privacy-policy" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Dodo Payments</a>,{' '}
                <a href="https://www.cloudflare.com/privacypolicy/" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Cloudflare</a>,{' '}
                <a href="https://resend.com/legal/privacy-policy" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Resend</a>.
              </p>
              <p className="mt-3 text-sm">AI requests use a SoundInked-managed OpenAI account through Codex, currently using GPT-6 Luna. You do not connect your own ChatGPT account. The operator currently uses a personal ChatGPT subscription; API or enterprise no-training commitments do not automatically apply to it. OpenAI model-improvement use depends on that account’s data controls, which are not independently verified by this app. See <a href="https://help.openai.com/en/articles/7730893" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">OpenAI data controls</a>. We do not promise zero provider retention or that provider model-improvement use is disabled.</p>
              <p className="mt-2 text-sm">Speech-provider retention also depends on the product and account configuration. See <a href="https://console.groq.com/docs/your-data" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Groq data handling</a> and <a href="https://www.assemblyai.com/docs/data-retention-and-model-training" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">AssemblyAI retention and model training</a>. Deleting data in SoundInked does not itself submit a deletion request to every provider.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">6. Cookies and Local Storage</h2>
              <p>We use secure, httpOnly session cookies to keep you logged in. These cookies are essential (not used for tracking), are only sent to SoundInked, and cannot be read by scripts running in the page.</p>
              <p className="mt-2">Cloudflare, our security provider, may set cookies on your browser for security purposes.</p>
              <p className="mt-2">We use browser local storage for preferences, dismissed hints and onboarding state. Our embedded chat widget keeps its signed visitor session token in page memory and sends it with chat requests; it does not require a visitor SoundInked login.</p>
              <p className="mt-2">Cloudflare Web Analytics measures aggregate traffic and performance without analytics cookies or device fingerprinting. See our <Link to="/cookies" className="text-primary hover:underline">Cookie Policy</Link> for essential cookies and browser storage.</p>
              <p className="mt-2">You can clear cookies at any time through your browser settings. Clearing them will log you out of SoundInked. Cookies must be enabled to stay signed in.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">7. Your Rights</h2>
              <p className="mb-2">We grant these rights to every user, wherever you live, rather than only where a law requires them. If you are in the EEA or the UK, they broadly correspond to your rights under the GDPR. You have the right to:</p>
              <ul className="list-disc pl-5 space-y-1">
                <li><strong className="text-on-surface">Access and portability</strong> — use Profile → Download my data for a JSON export of your profile, saved transcripts and chats, assistant profiles and knowledge sections, Knowledge Library documents and assistant links, credit history, private-chat charge and monthly-usage records, payment records and recording-notice acknowledgements. Export failures are marked in the file; contact support if a section is incomplete. Original knowledge file binaries are not retained and are not included.</li>
                <li><strong className="text-on-surface">Correction</strong> — update inaccurate information (via Profile settings)</li>
                <li><strong className="text-on-surface">Deletion</strong> — delete documents in Chat Assistant → Knowledge, saved conversations in Transcripts, or your account via Profile → Danger Zone. Section 8 explains temporary copies, backups and records that may need separate handling.</li>
                <li><strong className="text-on-surface">Objection</strong> — object to certain processing of your data</li>
                <li><strong className="text-on-surface">Restriction</strong> — ask us to pause processing your data while a question about it is being resolved, instead of deleting it outright</li>
              </ul>
              <p className="mt-2">For anything the self-serve tools don't cover, email us at <a href="mailto:support@soundinked.com" className="text-primary hover:underline">support@soundinked.com</a>. We will respond within 30 days.</p>
              <p className="mt-2">Website or Messenger visitors can contact the business whose assistant they used, or contact us with the website or Page and approximate conversation time. We may need to verify your identity and locate the relevant records. Where processing relies on consent, you may withdraw it; withdrawal does not undo processing already lawfully carried out.</p>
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
                      ["Saved transcripts and in-app chats", "Until deleted from the active database by you or through account deletion"],
                      ["Knowledge Library documents, extracted text, search chunks and pending replacements", "Until the document or account is deleted; deleting an assistant removes its links, not the account’s library documents"],
                      ["Transcription media and temporary files", "Used during processing and cleanup; failures or interrupted jobs may leave copies requiring later cleanup"],
                      ["Website chat", "Temporary Redis session history; retained in the owner’s Transcripts only when conversation saving is enabled"],
                      ["Inference queues and cached task results", "Inference payloads/results expire after 15 minutes; other session and task caches have separate expiries and may outlast deletion of a database row"],
                      ["Public URL transcript cache", "May remain available for reuse independently of an individual account’s saved transcript"],
                      ["Recording-notice acknowledgements", "Stored with your account until account deletion, subject to any required preservation"],
                      ["Private-chat billing and monthly-usage records", "Conversation identifier, account, UTC month, plan and credits charged are retained until account deletion; these records contain no chat message text and are separate from saved conversations"],
                      ["Payment and operational records", "Held for account operation, billing, dispute handling and applicable legal obligations; contact support for a retention request"],
                      ["Server logs", "Size-based rotation; no fixed 30-day deletion guarantee"],
                      ["Encrypted database backups", "Seven rotating daily slots are configured locally and in R2; a failed backup leaves the previous slot intact, and manual recovery snapshots can remain longer"],
                    ].map(([data, retention]) => (
                      <tr key={data} className="hover:bg-surface-container/50">
                        <td className="p-3 font-medium text-on-surface">{data}</td>
                        <td className="p-3">{retention}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-3">Deletion removes active database records; it does not instantly erase temporary caches, earlier exported or downloaded copies, provider records, integration recipients or backups. Backup copies expire as rotation succeeds or are handled through support. Any restored backup must have deletion requests reapplied before ordinary use. Contact support for residual-copy deletion or preservation questions.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">9. Children's Privacy</h2>
              <p>SoundInked is not intended for users under 13 years of age. We do not knowingly collect personal information from children under 13. If you believe a child has provided us with personal information, contact us at <a href="mailto:support@soundinked.com" className="text-primary hover:underline">support@soundinked.com</a>.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">10. International Users</h2>
              <p>SoundInked is an international service, and using it necessarily means your data crosses borders. We would rather set out exactly where it goes than ask you to accept a vague clause.</p>
              <p className="mt-2"><strong className="text-on-surface">Where your data is processed:</strong> the application and AI worker run on the operator’s own managed equipment, including temporary media and queue storage. Supabase and the providers in section 5 process data in their service regions, which can differ from your country. Public video downloads also use this application infrastructure. The former AWS Sydney hosting and separate residential-download-proxy description no longer describe the deployment.</p>
              <p className="mt-2">SoundInked does not offer a selectable data-residency region. Contact support for current processing locations and available transfer arrangements before submitting data subject to location restrictions. This notice does not itself establish a lawful international-transfer mechanism; applicable safeguards must be assessed for the actual processing.</p>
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
              <p>Live Transcription and Live Translator process microphone audio and, if selected, system audio to generate text. AssemblyAI provides streaming transcription; Groq handles file/URL transcription and supported segmented speech paths. Text may be sent to OpenAI for translation or coaching when requested. Raw live audio is streamed rather than saved as a permanent server recording by this feature; optional local recordings are stored on your device. Provider processing has its own retention rules as described in section 5.</p>
              <p className="mt-2"><strong className="text-on-surface">Translation and Chat Assistant.</strong> Live Translator and TTS Translator continue to process speech through their transcription and synthesis providers. Conversational Voice AI has been retired. Chat Assistant and the website chat box are text-only and do not request microphone access. They use messages, instructions, selected profile sections and relevant enabled-document excerpts through our OpenAI worker. Historical Voice AI transcripts remain subject to the same transcript deletion controls. Website conversation saving follows the owner’s widget setting; in-app chats are saved to the owner’s account.</p>
              <p className="mt-2"><strong className="text-on-surface">URL transcription.</strong> When you submit a public video URL, we retrieve publicly available captions or the media itself from the hosting platform in order to produce your transcript. Transcripts of public URLs may be cached and reused across users who submit the same public URL, to improve speed and reduce cost. This cache contains only content that was publicly accessible at the URL you submitted — never your uploaded files or live sessions.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">14. AI Assistant and Knowledge Base Data</h2>
              <p>Assistant profile sections and the Knowledge Library can contain CVs, projects, workflows and other information you provide. Library files are stored as extracted text and search chunks, with titles, filenames, tags and assistant links. Original file binaries are not retained. A replacement may temporarily keep both the active text and pending new text until indexing finishes.</p>
              <p className="mt-2">New library imports are disabled by default. Enable a document only if its content may inform that assistant’s answers, including answers on your website, Messenger or configured API channels. Relevant excerpts are sent to the AI provider. Raw source previews require the owner’s account, but enabled content and source titles may be disclosed through replies. Do not enable confidential information or third-party personal data that you are not authorized to share.</p>
              <p className="mt-2">Use Chat Assistant → Knowledge to disable or delete a document. Disabling a link stops future retrieval for that assistant. A document reused by another assistant stays available there. Deleting a library document removes its text, chunks and links from the active database across your assistants; it does not remove information already included in saved replies. Deleting an assistant removes its links and profile sections but leaves reusable library documents until you delete them or your account.</p>
              <p className="mt-2">Importing a workflow does not execute it. If you enable calendar bookings, Messenger or external tools/webhooks, information needed for that action may be sent to the connected service under its own terms. The business publishing an assistant is responsible for its visitor notices, lawful use of customer data, enabled sources and connected-service configuration.</p>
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
