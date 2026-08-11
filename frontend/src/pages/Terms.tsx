import { useEffect } from 'react';
import { Link } from 'react-router-dom';

export default function Terms() {
  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);

  return (
    <div className="w-full pt-8 pb-16 px-6">
      <div className="max-w-3xl mx-auto">
        <div className="mb-10">
            <p className="text-xs font-bold text-primary uppercase tracking-widest mb-3">Legal</p>
            <h1 className="text-4xl font-extrabold text-on-surface mb-2">Terms of Service</h1>
            <p className="text-sm text-on-surface-variant">Last updated: July 31, 2026</p>
          </div>

          <div className="space-y-8 text-on-surface-variant leading-relaxed">

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">1. Agreement to Terms</h2>
              <p>By accessing or using SoundInked (soundinked.com), you agree to be bound by these Terms of Service. If you do not agree, do not use our service.</p>
              <p className="mt-2">SoundInked is operated by Reymark Fallorina, an independent developer from the Philippines. SoundInked is not a registered company — the service is run by an individual.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">2. Description of Service</h2>
              <p>SoundInked is a web-based transcription platform that allows users to:</p>
              <ul className="list-disc pl-5 space-y-1 mt-2">
                <li>Transcribe audio and video files or public video URLs</li>
                <li>Transcribe conversations in real time (Live Transcription)</li>
                <li>Translate live speech into another language in real time (Live Translator)</li>
                <li>Record speech, translate it, and play it back as synthesized voice (TTS Translator)</li>
                <li>Converse with a configurable AI voice agent (Voice/Chat AI Assistant)</li>
                <li>Receive real-time AI coaching suggestions during live sessions (AI Assistant)</li>
                <li>Generate AI-powered summaries, action items, and insights via Studio AI</li>
                <li>Access transcription functionality via API</li>
              </ul>
              <p className="mt-2">For URL transcription, SoundInked may use publicly available captions provided by the hosting platform or retrieve the media for transcription. You must have the right to transcribe any content you submit.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">3. Accounts</h2>
              <p>To use SoundInked you must:</p>
              <ul className="list-disc pl-5 space-y-1 mt-2">
                <li>Be at least 13 years old</li>
                <li>Provide accurate and complete registration information</li>
                <li>Keep your password secure and confidential</li>
                <li>Notify us immediately of any unauthorized account access</li>
              </ul>
              <p className="mt-2">You are responsible for all activity that occurs under your account.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">4. Subscriptions, Credits and Payments</h2>
              <p className="mb-3">
                SoundInked operates on monthly auto-renewing subscriptions with a credit-based
                usage system. One credit covers up to 3 minutes of file/URL transcription, or
                2 minutes of real-time features, on every plan and every pool.
                All prices are set in US dollars and <strong>exclude tax</strong>. Your local
                currency, and any VAT, GST or sales tax due in your country, are shown
                at checkout before you pay.
              </p>

              <div className="space-y-4">
                <div className="bg-surface-container rounded-xl p-4">
                  <p className="font-semibold text-on-surface mb-1">Free</p>
                  <ul className="list-disc pl-5 space-y-1 text-sm">
                    <li>20 free credits per day (1 hour of file/URL transcription), resetting daily at 12:00 PM UTC</li>
                    <li>Studio AI cards are not included on Free (3 per day during the 7-day trial; on paid plans they carry a daily allowance) — outside an allowance each card costs 1 credit</li>
                    <li>Premium features (Live Transcription, AI assistant, TTS Translator, Voice/Chat AI Assistant, API) are not included, but all are unlocked during the 7-day free trial for new accounts (50 trial credits)</li>
                  </ul>
                </div>
                <div className="bg-surface-container rounded-xl p-4">
                  <p className="font-semibold text-on-surface mb-1">Starter ($10/month, auto-renews)</p>
                  <ul className="list-disc pl-5 space-y-1 text-sm">
                    <li>1,000 subscription credits per month + 20 free daily credits</li>
                    <li>Live Transcription and Live Translator</li>
                    <li>5 AI-assistant preview sessions per week (resets weekly)</li>
                    <li>20 free Studio AI cards per day · 2 concurrent services</li>
                    <li>Add-on credit packs available</li>
                  </ul>
                </div>
                <div className="bg-surface-container rounded-xl p-4">
                  <p className="font-semibold text-on-surface mb-1">Creator ($20/month, auto-renews)</p>
                  <ul className="list-disc pl-5 space-y-1 text-sm">
                    <li>2,000 subscription credits per month + 20 free daily credits</li>
                    <li>Everything in Starter, plus unlimited AI assistant (Interview, Sales &amp; Discovery — no per-session charge), TTS Translator, and public API + webhooks (Voice/Chat AI Assistant API not included)</li>
                    <li>50 free Studio AI cards per day · 3 concurrent services · higher queue priority</li>
                  </ul>
                </div>
                <div className="bg-surface-container rounded-xl p-4">
                  <p className="font-semibold text-on-surface mb-1">Pro ($30/month, auto-renews)</p>
                  <ul className="list-disc pl-5 space-y-1 text-sm">
                    <li>3,000 subscription credits per month + 20 free daily credits</li>
                    <li>Everything in Creator, plus Voice/Chat AI Assistant (via the public API) and full API access</li>
                    <li>100 free Studio AI cards per day · up to 7 concurrent services · top queue priority and highest API rate limits</li>
                  </ul>
                </div>
              </div>

              <p className="mt-4 font-semibold text-on-surface">How credits work:</p>
              <ul className="list-disc pl-5 space-y-1 mt-2 text-sm">
                <li><strong>Daily free credits</strong> (20/day, all plans) can be spent on file and URL transcription only, and reset daily at 12:00 PM UTC — they do not accumulate.</li>
                <li><strong>Subscription credits</strong> reset to your plan's full monthly amount at each renewal. Unused subscription credits do NOT roll over.</li>
                <li><strong>Add-on pack credits never expire.</strong> They are spent only after your subscription credits run out, and they remain in your account even if your subscription ends.</li>
                <li><strong>Trial credits</strong> (50 for new accounts) work on every feature and expire 7 days after signup.</li>
                <li>Spend order: daily free credits (file/URL only) → trial credits → subscription credits → add-on credits.</li>
              </ul>

              <p className="mt-4 font-semibold text-on-surface">Per-feature credit rates:</p>
              <ul className="list-disc pl-5 space-y-1 mt-2 text-sm">
                <li>File and URL transcription: 1 credit per started 3 minutes of audio</li>
                <li>Live Transcription: 1 credit per 2 minutes; the AI assistant and Live Translator add NO extra charge</li>
                <li>TTS Translator: 1 credit per successful audio capture (record, transcribe &amp; translate) — voice playback included at no extra charge</li>
                <li>Voice/Chat AI Assistant (Pro, via API): 12 credits per started 3 minutes of conversation, metered at session end; sessions with no user speech are free</li>
                <li>Studio AI cards: free within your plan's daily allowance, then 1 credit per additional card</li>
                <li>Transcript translation: 3 credits for recordings under 30 minutes, 6 credits for longer recordings</li>
              </ul>
              <p className="mt-2 text-sm">Current rates are always displayed in the app before you use a paid feature. We may adjust rates with notice per Section 13.</p>

              <p className="mt-4 font-semibold text-on-surface">Payment and renewal terms:</p>
              <ul className="list-disc pl-5 space-y-1 mt-2">
                <li><strong>Subscriptions renew automatically</strong> on your billing date — monthly, or yearly if you chose an annual plan — and your payment method is charged the plan price until you cancel. <strong>Annual plans still refresh your credit pool every month</strong>, not once a year.</li>
                <li><strong>You can cancel anytime</strong> from your account. Cancellation takes effect at the end of the current billing period — you keep your plan's features and remaining subscription credits until then. No partial-month refunds.</li>
                <li>Changing plans takes effect immediately: you receive the new plan's full monthly credits and a new billing date, and your previous subscription is cancelled</li>
                <li>Add-on credit packs are one-time purchases — no automatic renewal — and their credits never expire</li>
                <li><strong>All prices shown are exclusive of tax.</strong> Any VAT, GST, sales tax or similar duty that applies where you are is calculated at checkout, shown to you in full before you pay, and added to the amount charged. The price on your invoice may therefore be higher than the price on this page.</li>
                <li>Payments are processed by Dodo Payments, who act as merchant of record and are responsible for collecting and remitting any applicable tax</li>
                <li>All sales are final — no refunds except where required by law</li>
                <li>Credits are non-transferable between accounts</li>
                <li>If your subscription ends, unused add-on credits remain in your account and stay usable for file and URL transcription; subscription credits and plan features end with the subscription</li>
                <li>We will give at least 30 days' notice before any subscription price increase; continued renewal after the notice period constitutes acceptance</li>
              </ul>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">5. Acceptable Use</h2>
              <p>You agree NOT to use SoundInked to:</p>
              <ul className="list-disc pl-5 space-y-1 mt-2">
                <li>Transcribe content you do not have the right to use</li>
                <li>Upload illegal, harmful, or offensive content</li>
                <li>Violate any applicable laws or regulations</li>
                <li>Attempt to reverse engineer or exploit the service</li>
                <li>Circumvent credit limits or payment systems</li>
                <li>Share your account with others</li>
                <li>Use the API in ways that violate these terms</li>
              </ul>
              <p className="mt-2">We reserve the right to suspend or terminate accounts that violate these terms.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">6. Intellectual Property</h2>
              <p><strong className="text-on-surface">Your content:</strong> You retain full ownership of all audio, video, and transcript content you upload or generate. We do not claim any rights to your content.</p>
              <p className="mt-2"><strong className="text-on-surface">Our service:</strong> SoundInked, its design, code, and branding are owned by Reymark Fallorina. You may not copy, modify, or distribute any part of the service without written permission.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">7. Disclaimers</h2>
              <p>SoundInked is provided "as is" without warranties of any kind. We do not guarantee:</p>
              <ul className="list-disc pl-5 space-y-1 mt-2">
                <li>100% transcription accuracy</li>
                <li>Uninterrupted service availability</li>
                <li>That AI-generated content is error-free</li>
              </ul>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">8. Recording, Transcription, and AI Analysis</h2>
              <p>8.1 You are solely responsible for ensuring your use of SoundInked's transcription and AI features complies with all applicable laws in every jurisdiction where you and other participants are located, including all laws governing the recording and transcription of conversations.</p>
              <p className="mt-2">8.2 Before using any transcription feature, you must obtain informed consent from all participants where required by applicable law. By initiating any session, you represent that all participants have been notified that the conversation is being transcribed and may be processed by AI.</p>
              <p className="mt-2">8.3 Recording and transcription laws vary by jurisdiction. You are responsible for understanding and complying with the laws applicable to your use. SoundInked does not provide legal advice.</p>
              <p className="mt-2">8.4 You must not use SoundInked's features to: (a) record conversations without required consent; (b) record conversations for any criminal or tortious purpose; (c) record conversations involving individuals under 18 without parental consent; (d) process protected health information (PHI) under HIPAA without a signed Business Associate Agreement with SoundInked.</p>
              <p className="mt-2">8.5 Before each session, SoundInked requires affirmative confirmation that participants have been informed and consented where required. This confirmation is a material representation. False confirmation is a material breach of these Terms.</p>
              <p className="mt-2">8.6 You agree to indemnify and hold harmless SoundInked from any claims arising from your failure to obtain required consents, your violation of recording laws, or your use of transcription features in violation of these Terms.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">9. Voice and AI Features</h2>
              <p>9.1 <strong className="text-on-surface">AI-generated output.</strong> Translations, AI coaching suggestions, Studio AI content, Voice/Chat AI Assistant replies, and synthesized speech are generated by machine-learning models. They may contain errors, omissions, or inaccuracies and must not be relied upon as professional, legal, medical, or financial advice. You are responsible for reviewing AI output before acting on it or sharing it.</p>
              <p className="mt-2">9.2 <strong className="text-on-surface">Translations.</strong> Live Translator and TTS Translator produce automated translations. They are built for understanding a conversation as it happens and perform well for that purpose, but they are not a substitute for a human translator: we do not guarantee translation accuracy, and you should not use them where a certified or legally binding translation is required.</p>
              <p className="mt-2">9.3 <strong className="text-on-surface">How live translation is delivered.</strong> Live Translator supports around 100 spoken languages. Six of them — English, Spanish, French, German, Italian and Portuguese — are transcribed by a true streaming engine and appear almost immediately. Every other language is transcribed in short segments: the service waits for a natural pause in speech before translating, so that it renders complete sentences rather than half-finished fragments. This deliberately trades a few seconds of delay for a noticeably more faithful translation, and it means translated text for those languages normally appears a short time after the words are spoken. Delivery timing also depends on your network and on the third-party AI providers involved, so it will vary between sessions.</p>
              <p className="mt-2">9.4 <strong className="text-on-surface">Spoken-language detection.</strong> The service detects the language actually being spoken rather than assuming the language you selected, so switching languages mid-session is handled gracefully. Detection is highly reliable on normal speech but can be uncertain on very short utterances or in noisy audio. Where the service is unsure, it errs toward translating rather than skipping, so you may occasionally see a translation of text that was already in your target language.</p>
              <p className="mt-2">9.5 <strong className="text-on-surface">Voice/Chat AI Assistant personas.</strong> Voice/Chat AI Assistant lets you configure an agent persona (role, instructions, knowledge, greeting, and guardrails). You are responsible for the content of your persona configuration and must not configure agents to impersonate real people without authorization, produce unlawful content, or mislead others into believing they are speaking with a human where disclosure is required by law.</p>
              <p className="mt-2">9.6 <strong className="text-on-surface">Synthesized voice.</strong> Voice output is machine-synthesized. You may not use synthesized speech to deceive, defraud, or impersonate any person or organization.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">10. Limitation of Liability</h2>
              <p>To the maximum extent permitted by Philippine law, Reymark Fallorina shall not be liable for any indirect, incidental, special, or consequential damages arising from your use of SoundInked.</p>
              <p className="mt-2">Our total liability to you for any claim shall not exceed the amount you paid to SoundInked in the 3 months prior to the claim.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">11. Termination</h2>
              <p>You may delete your account at any time via Profile → Danger Zone. Upon deletion, your personal data and transcripts are permanently removed.</p>
              <p className="mt-2">We reserve the right to suspend or terminate your account at any time for violations of these Terms.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">12. Governing Law</h2>
              <p>These Terms are governed by the laws of the Republic of the Philippines, and the courts of the Philippines have jurisdiction over any dispute arising from them.</p>
              <p className="mt-2">If you are a consumer, nothing in these Terms takes away rights you have under the mandatory consumer protection laws of the country you live in, and nothing here prevents you from bringing a claim or complaint where those laws allow you to.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">13. Changes to Terms</h2>
              <p>We may update these Terms at any time. Significant changes will be communicated via email or website notice. Continued use of SoundInked after changes constitutes acceptance of the new Terms.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">14. Contact</h2>
              <p>Email: <a href="mailto:support@soundinked.com" className="text-primary hover:underline">support@soundinked.com</a></p>
              <p>Website: <a href="https://soundinked.com" className="text-primary hover:underline">soundinked.com</a></p>
            </section>

          </div>

          <div className="mt-12 pt-8 border-t border-outline/20 flex gap-4 text-sm">
            <Link to="/privacy" className="text-primary hover:underline">Privacy Policy</Link>
            <Link to="/cookies" className="text-primary hover:underline">Cookie Policy</Link>
            <Link to="/legal/recording-consent" className="text-primary hover:underline">Recording Consent Guide</Link>
        </div>
      </div>
    </div>
  );
}
