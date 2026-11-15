import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import { Info } from 'lucide-react';

interface Jurisdiction {
  name: string;
  standard: string;
  explanation: string;
  source: string;
  sourceTitle: string;
}

const JURISDICTIONS: Jurisdiction[] = [
  {
    name: 'United States — Federal (Federal Wiretap Act)',
    standard: 'Federal participant-consent exception; state rules can add restrictions',
    explanation:
      '18 U.S.C. § 2511(2)(d) provides an exception where the recorder is a party or one party has given prior consent, unless the interception is for a criminal or tortious purpose. State laws and the type of communication can impose additional requirements. Check every relevant location for interstate calls; a simple list of one-party or all-party states is not enough.',
    source: 'https://uscode.house.gov/us/usc/t18/s2511/',
    sourceTitle: '18 U.S.C. § 2511',
  },
  {
    name: 'European Union (GDPR)',
    standard: 'A lawful basis, transparency and local recording rules',
    explanation:
      'Where the GDPR applies, identify an appropriate lawful basis and provide the required privacy information. Consent is one possible basis, not the only one. Special-category data and national communication-recording laws may impose further conditions. Accepting SoundInked’s terms does not establish a lawful basis for processing other people’s data.',
    source: 'https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng/',
    sourceTitle: 'GDPR, including Articles 6, 9 and 13',
  },
  {
    name: 'United Kingdom',
    standard: 'Assess the lawful basis and applicable recording rules',
    explanation:
      'UK data-protection requirements depend on the purpose and context of processing. Identify a lawful basis and explain what is collected, why, who receives it and how long it is kept. Communication interception, workplace monitoring and sector rules can apply separately; do not assume that a business call is lawful merely because a notice was played.',
    source: 'https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/lawful-basis/a-guide-to-lawful-basis/',
    sourceTitle: 'ICO guide to lawful basis',
  },
  {
    name: 'Canada (PIPEDA)',
    standard: 'Business recording has privacy obligations beyond criminal-law exceptions',
    explanation:
      'For organizations subject to PIPEDA, the privacy regulator’s customer-call guidance requires an appropriate purpose, notice of recording and its purpose, and consent unless a legal exception applies. Offer a suitable alternative when someone objects. Provincial laws and the circumstances of the call may add requirements.',
    source: 'https://www.priv.gc.ca/en/privacy-topics/surveillance/02_05_d_14/',
    sourceTitle: 'OPC guidance on recording customer telephone calls',
  },
  {
    name: 'Australia',
    standard: 'Federal, state and territory rules can apply',
    explanation:
      'Check the applicable telecommunications, surveillance-device and privacy rules for the locations and method involved. State and territory surveillance laws can apply even where the federal Privacy Act does not. This guide does not classify Australian states as allowing participant recording.',
    source: 'https://www.oaic.gov.au/privacy/your-privacy-rights/surveillance-and-monitoring/security-cameras',
    sourceTitle: 'OAIC guidance on surveillance and state or territory laws',
  },
  {
    name: 'United Arab Emirates',
    standard: 'Specific criminal privacy restrictions apply',
    explanation:
      'Article 44 of Federal Decree-Law No. 34 of 2021 addresses technology used to invade privacy without consent or legal authorization, including recording or disclosing communications. Data-protection obligations may also apply. Get advice on the actual use before recording or sharing a conversation; a general recording notice is not a guarantee of permission.',
    source: 'https://uaelegislation.gov.ae/en/legislations/1526/download',
    sourceTitle: 'UAE cybercrimes legislation, Article 44',
  },
  {
    name: 'Philippines',
    standard: 'Private communications have specific anti-wiretapping protection',
    explanation:
      'Republic Act No. 4200 prohibits secretly intercepting or recording private communications without authorization from all parties, subject to its statutory exceptions. Restrictions also address disclosure of unlawfully obtained recordings or transcriptions. Being a participant is not a general permission to record secretly.',
    source: 'https://elibrary.judiciary.gov.ph/thebookshelf/showdocs/2/4442',
    sourceTitle: 'Republic Act No. 4200, Supreme Court E-Library',
  },
];

export default function RecordingConsent() {
  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);

  return (
    <div className="w-full pt-8 pb-16 px-6">
      <div className="max-w-3xl mx-auto">
        <div className="mb-8">
          <p className="text-xs font-bold text-primary uppercase tracking-widest mb-3">
            Legal
          </p>
          <h1 className="text-4xl font-extrabold text-on-surface mb-2">
            Recording Consent Guide
          </h1>
          <p className="text-base text-on-surface-variant">
            Understanding your responsibilities when recording conversations
          </p>
          <p className="text-sm text-on-surface-variant mt-2">Last updated: November 15, 2026</p>
        </div>

        {/* Disclaimer — styled to match the jurisdiction cards below
            (same surface-container + soft border + primary-tinted icon)
            so it reads as friendly information, not a warning. */}
        <div className="mb-10 rounded-lg border border-outline/20 bg-surface-container p-4 text-on-surface-variant text-sm leading-relaxed flex items-start gap-3">
          <Info size={18} className="text-primary mt-0.5 shrink-0" />
          <p>
            This page is for informational purposes only and does not constitute
            legal advice. Consult a licensed attorney for guidance specific to
            your situation. This guidance applies to all SoundInked features
            that capture other people&rsquo;s speech — Live Transcription, Live
            Translator, TTS Translator, and file uploads of recorded
            conversations. Capturing speech for translation or transcription can
            engage these rules even when no permanent audio file is saved.
          </p>
        </div>

        <div className="space-y-6 text-on-surface-variant leading-relaxed">
          <section className="rounded-lg border border-outline/20 bg-surface-container p-5">
            <h2 className="text-base font-bold text-on-surface mb-2">Text chat and uploaded knowledge</h2>
            <p className="text-sm">Conversational Voice AI has been retired. Chat Assistant and the website chat box are text-only and do not request microphone access. Uploading a CV or project document is not a call recording, but you still need authority to process and share its contents. Enabled knowledge can appear in replies to visitors. Tell visitors they are interacting with AI, explain whether chats are saved and disclose connected-service processing in your own privacy notice.</p>
          </section>
          <section className="rounded-lg border border-primary/30 bg-primary/5 p-5">
            <h2 className="text-base font-bold text-on-surface mb-2">Before capturing another person’s speech</h2>
            <ol className="list-decimal pl-5 space-y-2 text-sm">
              <li>Check the rules for everyone’s location, the communication and your intended use. Obtain any required permission before capture starts.</li>
              <li>Explain what is captured, whether it is transcribed, translated or analyzed by AI, who receives the data and how it will be retained or shared.</li>
              <li>Where consent is required, obtain and retain appropriate evidence of it. If someone declines, stop or offer a permitted alternative.</li>
              <li>For an uploaded recording or public URL, confirm that both obtaining the source and your intended transcription or sharing are authorized. Public availability alone is not permission for every use.</li>
            </ol>
            <p className="text-sm mt-3">The Live Transcription checkbox records your acknowledgement, not each participant’s consent. The app attempts to save that acknowledgement, but a failed log does not block starting. Other entry points may not show a checkbox. Neither a notice nor a checkbox guarantees legal compliance.</p>
          </section>
          <p className="text-sm">The examples below are a starting point, not a complete country or state survey. Rules, exceptions and cross-border questions depend on the circumstances. Check current official sources for your intended use.</p>
          {JURISDICTIONS.map((j) => (
            <section
              key={j.name}
              className="rounded-lg border border-outline/20 bg-surface-container p-5"
            >
              <h2 className="text-base font-bold text-on-surface mb-2">
                {j.name}
              </h2>
              <p className="text-sm">
                <span className="font-semibold text-on-surface">Standard: </span>
                {j.standard}
              </p>
              <p className="text-sm mt-2">{j.explanation}</p>
              <p className="text-sm mt-2"><a href={j.source} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">{j.sourceTitle}</a></p>
            </section>
          ))}

          {/* General best practice */}
          <section className="rounded-lg border border-primary/30 bg-primary/5 p-5">
            <h2 className="text-base font-bold text-on-surface mb-2">
              General Best Practice (all jurisdictions)
            </h2>
            <p className="text-sm">
              <span className="font-semibold text-on-surface">Recommendation: </span>
              Give clear notice before capture, minimize what you collect, obtain
              the permissions your use requires and provide a way to decline.
              Notice alone may not be enough. Consent to recording does not
              automatically authorize publication, AI analysis or another use.
            </p>
          </section>
        </div>

        <div className="mt-12 pt-8 border-t border-outline/20 flex flex-wrap gap-4 text-sm">
          <Link
            to="/live"
            className="text-primary hover:underline font-medium"
          >
            ← Back to Live Transcript
          </Link>
          <Link
            to="/legal/privacy"
            className="text-primary hover:underline"
          >
            Privacy Policy
          </Link>
          <Link
            to="/legal/terms"
            className="text-primary hover:underline"
          >
            Terms of Service
          </Link>
        </div>
      </div>
    </div>
  );
}
