import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import { Mail, LifeBuoy, Bug, ShieldCheck } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';

const SUPPORT_EMAIL = 'support@soundinked.com';

/**
 * A findable way to reach a human.
 *
 * The address was already on the site — fourteen times, across Privacy, Terms,
 * Cookies, Signup and Profile. All of those are places you land when you
 * already trust the product. Someone still deciding whether to upload a private
 * recording looks for a contact route BEFORE reading the terms, and had none.
 *
 * Deliberately not a form. A form on a solo product implies a queue and a
 * ticketing system behind it; a plain address sets the right expectation and
 * cannot silently fail the way an unmonitored form endpoint does.
 */
export default function Contact() {
  const { user } = useAuth();
  useEffect(() => { window.scrollTo(0, 0); }, []);

  return (
    <div className="w-full pt-8 pb-16 px-6">
      <div className="max-w-2xl mx-auto">

        <div className="mb-10">
          <p className="text-xs font-bold text-primary uppercase tracking-widest mb-3">Contact</p>
          <h1 className="text-4xl font-extrabold text-on-surface tracking-tight mb-4">Get in touch</h1>
          <p className="text-lg text-on-surface-variant leading-relaxed">
            SoundInked is built and run by one person, so an email here reaches the developer
            directly rather than a support queue. That also means replies usually take a day or so
            rather than an hour.
          </p>
        </div>

        <a
          href={`mailto:${SUPPORT_EMAIL}`}
          className="flex items-center gap-4 rounded-2xl border-2 border-outline hover:border-primary transition-colors p-6 mb-10 group"
        >
          <Mail className="w-6 h-6 text-primary flex-none" aria-hidden="true" />
          <div className="min-w-0">
            <span className="block text-xs font-bold text-on-surface-variant uppercase tracking-widest mb-1">
              Email
            </span>
            <span className="block text-lg font-bold text-on-surface group-hover:text-primary transition-colors break-all">
              {SUPPORT_EMAIL}
            </span>
          </div>
        </a>

        <h2 className="text-xl font-extrabold text-on-surface mb-5">Before you write</h2>
        <p className="text-on-surface-variant leading-relaxed mb-6">
          Some things have a faster route than email.
        </p>

        <div className="space-y-5 mb-10">
          <div className="flex gap-4 items-start">
            <LifeBuoy className="w-5 h-5 text-primary flex-none mt-1" aria-hidden="true" />
            <div>
              <h3 className="text-base font-bold text-on-surface mb-1">Setup and how-to questions</h3>
              <p className="text-on-surface-variant leading-relaxed">
                Connecting a Facebook Page, embedding the website widget, getting appointments
                booking, and what each feature costs are all covered in the{' '}
                <Link to="/help" className="text-primary font-semibold hover:underline">help and setup guides</Link>.
                If something there is wrong or missing, that is worth an email — it means the guide
                needs fixing.
              </p>
            </div>
          </div>

          <div className="flex gap-4 items-start">
            <Bug className="w-5 h-5 text-primary flex-none mt-1" aria-hidden="true" />
            <div>
              <h3 className="text-base font-bold text-on-surface mb-1">Something is broken</h3>
              <p className="text-on-surface-variant leading-relaxed">
                {user ? (
                  <>Use <strong className="text-on-surface">Report a problem</strong> in the menu rather than
                  emailing. It sends the context along with your message, which usually saves an
                  entire round of back-and-forth asking what you were doing at the time.</>
                ) : (
                  <>Once you are signed in there is a <strong className="text-on-surface">Report a problem</strong>{' '}
                  option in the menu. It attaches the context automatically, which is faster than
                  describing it. Not signed in? Email is fine.</>
                )}
              </p>
            </div>
          </div>

          <div className="flex gap-4 items-start">
            <ShieldCheck className="w-5 h-5 text-primary flex-none mt-1" aria-hidden="true" />
            <div>
              <h3 className="text-base font-bold text-on-surface mb-1">Your data</h3>
              <p className="text-on-surface-variant leading-relaxed">
                Delete saved transcripts and chats from Transcripts, and uploaded knowledge
                documents from Chat Assistant → Knowledge. Temporary processing files and backups
                have separate cleanup rules.
                The{' '}
                <Link to="/privacy" className="text-primary font-semibold hover:underline">privacy policy</Link>{' '}
                sets out what is stored and for how long. For anything it does not answer — a
                deletion request, or a question about where data goes — email is the right route.
              </p>
            </div>
          </div>
        </div>

        <div className="rounded-2xl bg-surface-container p-6">
          <h2 className="text-base font-bold text-on-surface mb-2">Reporting a security issue</h2>
          <p className="text-on-surface-variant leading-relaxed">
            Send it to <a href={`mailto:${SUPPORT_EMAIL}`} className="text-primary font-semibold hover:underline">{SUPPORT_EMAIL}</a>{' '}
            with enough detail to reproduce it, and please give it a chance to be fixed before
            publishing. Reports are welcome and taken seriously.
          </p>
        </div>

      </div>
    </div>
  );
}
