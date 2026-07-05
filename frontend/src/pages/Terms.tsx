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
            <p className="text-sm text-on-surface-variant">Last updated: July 5, 2026</p>
          </div>

          <div className="space-y-8 text-on-surface-variant leading-relaxed">

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">1. Agreement to Terms</h2>
              <p>By accessing or using SoundInked (soundinked.com), you agree to be bound by these Terms of Service. If you do not agree, do not use our service.</p>
              <p className="mt-2">SoundInked is operated by Reymark Fallorina, an independent developer based in the Philippines.</p>
            </section>

            <section>
              <h2 className="text-lg font-bold text-on-surface mb-3">2. Description of Service</h2>
              <p>SoundInked is a web-based transcription platform that allows users to:</p>
              <ul className="list-disc pl-5 space-y-1 mt-2">
                <li>Transcribe audio and video files or public video URLs</li>
                <li>Transcribe conversations in real time (Live Transcription)</li>
                <li>Translate live speech into another language in real time (Live Translator)</li>
                <li>Record speech, translate it, and play it back as synthesized voice (TTS Translator)</li>
                <li>Converse with a configurable AI voice agent (Voice AI)</li>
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
              <h2 className="text-lg font-bold text-on-surface mb-3">4. Credits and Payments</h2>
              <p className="mb-3">SoundInked operates on a credit-based system.</p>

              <div className="space-y-4">
                <div className="bg-surface-container rounded-xl p-4">
                  <p className="font-semibold text-on-surface mb-1">Free Plan</p>
                  <ul className="list-disc pl-5 space-y-1 text-sm">
                    <li>5 free credits per day, resetting daily at 12:00 PM UTC</li>
                    <li>1 credit = 10 minutes of audio</li>
                    <li>Premium features (Studio AI, Live Transcription, translator features, Voice AI, API) are not included, but all are unlocked during the 7-day free trial for new accounts</li>
                  </ul>
                </div>
                <div className="bg-surface-container rounded-xl p-4">
                  <p className="font-semibold text-on-surface mb-1">Basic Plan ($9.99)</p>
                  <ul className="list-disc pl-5 space-y-1 text-sm">
                    <li>100 credits included + 5 free credits per day</li>
                    <li>1 paid credit = 30 minutes of audio</li>
                    <li>Studio AI, Live Transcription, Live Translator, TTS Translator, and API access</li>
                    <li>10 free Studio AI card generations per day</li>
                    <li>Credit top-up bundles available</li>
                  </ul>
                </div>
                <div className="bg-surface-container rounded-xl p-4">
                  <p className="font-semibold text-on-surface mb-1">Pro Plan ($29.99)</p>
                  <ul className="list-disc pl-5 space-y-1 text-sm">
                    <li>300 credits included + 5 free credits per day</li>
                    <li>1 paid credit = 30 minutes of audio</li>
                    <li>Everything in Basic, plus AI Assistant (Interview, Sales &amp; Discovery coaching) and Voice AI</li>
                    <li>20 free Studio AI card generations per day</li>
                    <li>Priority processing and higher API rate limits</li>
                  </ul>
                </div>
              </div>

              <p className="mt-4 font-semibold text-on-surface">Per-feature credit rates:</p>
              <ul className="list-disc pl-5 space-y-1 mt-2 text-sm">
                <li>File and URL transcription: 1 free credit per 10 minutes, or 1 paid credit per 30 minutes of audio</li>
                <li>Live Transcription, TTS Translator voice playback, and Voice AI bill paid credits only (pro, then basic) — free daily credits are reserved for file and URL transcription. Exception: during the 7-day free trial these features run on your free daily credits.</li>
                <li>Live session AI mode (AI Assistant or Live Translator enabled): additional flat 0.5 credits per live session; waived while you have free daily credits remaining, and refunded if the session produces no transcript</li>
                <li>Text translation: 0.5 credits per translation</li>
                <li>TTS Translator voice playback: 0.5 paid credits per spoken playback (transcription and text translation in this feature are free)</li>
                <li>Voice AI: 1 paid credit per 15 minutes of conversation, metered at session end</li>
                <li>Studio AI custom analysis: 0.5 credits for recordings under 30 minutes, 1 credit for longer recordings</li>
              </ul>
              <p className="mt-2 text-sm">Current rates are always displayed in the app before you use a paid feature. We may adjust rates with notice per Section 13.</p>

              <p className="mt-4 font-semibold text-on-surface">Payment terms:</p>
              <ul className="list-disc pl-5 space-y-1 mt-2">
                <li>All purchases are one-time payments — no automatic renewals</li>
                <li>Payments are processed by Dodo Payments</li>
                <li>All sales are final — no refunds except where required by law</li>
                <li>Credits are non-transferable between accounts</li>
                <li>When your plan expires, unused credits remain in your account</li>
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
              <p>9.1 <strong className="text-on-surface">AI-generated output.</strong> Translations, AI coaching suggestions, Studio AI content, Voice AI replies, and synthesized speech are generated by machine-learning models. They may contain errors, omissions, or inaccuracies and must not be relied upon as professional, legal, medical, or financial advice. You are responsible for reviewing AI output before acting on it or sharing it.</p>
              <p className="mt-2">9.2 <strong className="text-on-surface">Translations.</strong> Live Translator and TTS Translator produce automated translations. We do not guarantee translation accuracy, and you should not use them where a certified translation is required.</p>
              <p className="mt-2">9.3 <strong className="text-on-surface">Voice AI personas.</strong> Voice AI lets you configure an agent persona (role, instructions, knowledge, greeting, and guardrails). You are responsible for the content of your persona configuration and must not configure agents to impersonate real people without authorization, produce unlawful content, or mislead others into believing they are speaking with a human where disclosure is required by law.</p>
              <p className="mt-2">9.4 <strong className="text-on-surface">Synthesized voice.</strong> Voice output is machine-synthesized. You may not use synthesized speech to deceive, defraud, or impersonate any person or organization.</p>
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
              <p>These Terms are governed by the laws of the Republic of the Philippines. Any disputes shall be subject to the exclusive jurisdiction of the courts of the Philippines.</p>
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
