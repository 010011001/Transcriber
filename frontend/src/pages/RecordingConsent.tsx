import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import { Info } from 'lucide-react';

interface Jurisdiction {
  name: string;
  standard: string;
  explanation: string;
  notes?: string;
  states?: string[];
}

const JURISDICTIONS: Jurisdiction[] = [
  {
    name: 'United States — Federal (Federal Wiretap Act)',
    standard: 'One-party consent at federal level',
    explanation:
      'Federal law allows recording if at least one party (including you) consents. However, state law can be stricter and overrides federal law.',
  },
  {
    name: 'United States — Two-Party/All-Party Consent States',
    standard: 'All-party consent required',
    explanation:
      'In these states, all parties must consent to recording. Violations can result in criminal charges and civil liability.',
    states: [
      'California',
      'Connecticut',
      'Florida',
      'Illinois',
      'Maryland',
      'Massachusetts',
      'Michigan',
      'Montana',
      'Nevada',
      'New Hampshire',
      'Oregon',
      'Pennsylvania',
      'Washington',
    ],
  },
  {
    name: 'European Union (GDPR)',
    standard: 'Explicit consent required',
    explanation:
      'Recording conversations involving EU residents requires a lawful basis under GDPR, typically explicit informed consent. Participants must be told the purpose of the recording.',
  },
  {
    name: 'United Kingdom',
    standard: 'GDPR-equivalent post-Brexit, plus RIPA',
    explanation:
      'Recording without consent for personal use is generally permitted, but recording for business purposes requires notification and consent.',
  },
  {
    name: 'Canada (PIPEDA)',
    standard: 'One-party consent federally, some provinces stricter',
    explanation:
      'You may record a conversation you are part of. Using the recording for commercial purposes requires consent from all parties.',
  },
  {
    name: 'Australia',
    standard: 'Varies by state — most require one-party consent',
    explanation:
      'The Telecommunications (Interception and Access) Act 1979 applies federally. Check your state law for additional requirements.',
  },
  {
    name: 'United Arab Emirates',
    standard: 'All-party consent strongly recommended',
    explanation:
      'UAE law does not have a specific wiretapping statute but recording without consent can constitute a privacy violation under Federal Decree-Law No. 45 of 2021 on Personal Data Protection. Penalties can be severe.',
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
            conversations. Translating someone&rsquo;s speech is still recording
            and processing it: the same consent obligations apply.
          </p>
        </div>

        <div className="space-y-6 text-on-surface-variant leading-relaxed">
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
              {j.states && j.states.length > 0 && (
                <p className="text-sm mt-2">
                  <span className="font-semibold text-on-surface">States: </span>
                  {j.states.join(', ')}
                </p>
              )}
            </section>
          ))}

          {/* General best practice */}
          <section className="rounded-lg border border-primary/30 bg-primary/5 p-5">
            <h2 className="text-base font-bold text-on-surface mb-2">
              General Best Practice (all jurisdictions)
            </h2>
            <p className="text-sm">
              <span className="font-semibold text-on-surface">Recommendation: </span>
              Always inform all participants at the start of any recorded call
              regardless of local law. A simple &ldquo;I&rsquo;ll be recording
              this call for note-taking purposes&rdquo; is sufficient in most
              cases and eliminates legal risk entirely.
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
