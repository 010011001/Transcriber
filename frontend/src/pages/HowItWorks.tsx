import { useEffect } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Upload, Link2, Radio, Sparkles, Languages, Globe, MessagesSquare, Mic, CalendarCheck } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { PLANS, FREE_TIER, RATES, UPLOAD } from '../lib/plans';
import { USE_CASES } from '../data/useCases';

/**
 * The destination for the hero's "See how it works" button, which pointed
 * nowhere until 2026-08-18.
 *
 * WHY IT IS NOT A FEATURE LIST. The homepage already carries two of those: the
 * "What you get" tabs (sample OUTPUT per use case) and eight feature cards
 * (what EXISTS). Repeating either here would put two of our own pages in
 * competition for the same terms — the exact problem the /for/* split fixed.
 * The gap neither fills is the PROCESS: what a person actually does, in order,
 * and the fact that the product has two halves at all. Someone who clicks
 * "see how it works" is asking "what will I have to do?".
 *
 * Every figure comes from lib/plans.ts. Retyping a price here would put a
 * number we do not charge on a public page the first time billing moved.
 */

const CREDIT_ROWS: { label: string; cost: string; note: string }[] = [
  {
    label: 'Transcribe a file or a link',
    cost: `1 credit = ${RATES.fileMinutesPerCredit} minutes`,
    note: `Files up to ${UPLOAD.label}. Audio or video.`,
  },
  {
    label: 'Live transcription',
    cost: `1 credit = ${RATES.liveMinutesPerCredit} minutes`,
    note: 'Charged while the session is running.',
  },
  {
    label: 'Voice agent',
    cost: `${RATES.voiceCreditsPerBlock} credits / ${RATES.voiceBlockMinutes} minutes`,
    note: 'Spoken conversation, charged per block.',
  },
  {
    label: 'Website widget chat',
    cost: '1 credit per conversation',
    note: 'One charge per visitor conversation, not per message.',
  },
  {
    label: 'Facebook Page message',
    cost: '1 credit per conversation',
    note: 'Charged on the first reply. A 24-hour session counts once.',
  },
];

export default function HowItWorks() {
  const { user } = useAuth();
  const { hash } = useLocation();

  // React Router does not act on the fragment itself, and the scroll-to-top
  // below would beat the browser to it anyway. Footer links point at
  // #recordings and #assistant, so without this they land at the top of the
  // page and read as broken links rather than deep links.
  useEffect(() => {
    if (!hash) { window.scrollTo(0, 0); return; }
    const el = document.getElementById(hash.slice(1));
    if (!el) { window.scrollTo(0, 0); return; }
    // Layout puts a fixed 4rem navbar over the top of the document.
    const NAVBAR_OFFSET = 80;
    window.scrollTo({
      top: el.getBoundingClientRect().top + window.scrollY - NAVBAR_OFFSET,
      behavior: 'smooth',
    });
  }, [hash]);

  const cta = user ? '/transcripts' : '/signup';
  const ctaLabel = user ? 'Go to your transcripts' : 'Start for free';

  return (
    <div className="w-full pt-8 pb-16 px-6">
      <div className="max-w-3xl mx-auto">

        {/* Hero — leads with the framing, because the single most common
            misunderstanding is that this is only a transcription tool. */}
        <div className="mb-14">
          <p className="text-xs font-bold text-primary uppercase tracking-widest mb-3">How it works</p>
          <h1 className="text-4xl sm:text-5xl font-extrabold text-on-surface tracking-tight leading-tight mb-5">
            SoundInked does two things
          </h1>
          <p className="text-lg text-on-surface-variant leading-relaxed">
            It turns recordings into text you can actually use — and it gives you an assistant that
            answers people for you, on your own website and in your Facebook Page messages. You can
            use either half on its own.
          </p>
          <div className="flex flex-wrap gap-3 items-center mt-8">
            <Link to={cta} className="px-6 py-3 bg-primary text-on-primary rounded-xl font-bold hover:brightness-105 transition-all">
              {ctaLabel}
            </Link>
            <Link to="/pricing" className="px-6 py-3 border-2 border-outline text-on-surface hover:border-primary hover:text-primary rounded-xl font-bold transition-colors">
              See pricing
            </Link>
          </div>
        </div>

        {/* ---------------- PART ONE ---------------- */}
        <section id="recordings" className="mb-16 scroll-mt-24">
          <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest mb-2">Part one</p>
          <h2 className="text-3xl font-extrabold text-on-surface mb-3">Recordings in, understanding out</h2>
          <p className="text-on-surface-variant leading-relaxed mb-8">
            There are three ways to get audio in. They all end up in the same place, so pick whichever
            fits what you have.
          </p>

          <div className="grid gap-4 sm:grid-cols-3 mb-10">
            {[
              { icon: Upload, title: 'Upload a file', body: `Drag in audio or video, up to ${UPLOAD.label}.`, best: 'A recording you already have' },
              { icon: Link2, title: 'Paste a link', body: 'Drop in a URL and it fetches the audio.', best: 'Something already online' },
              { icon: Radio, title: 'Record live', body: 'Text appears as people speak.', best: 'Meetings, lectures, interviews' },
            ].map(({ icon: Icon, title, body, best }) => (
              <div key={title} className="rounded-xl border border-outline/20 p-5 flex flex-col gap-3">
                <Icon className="w-5 h-5 text-primary" aria-hidden="true" />
                <h3 className="text-base font-bold text-on-surface">{title}</h3>
                <p className="text-sm text-on-surface-variant leading-relaxed">{body}</p>
                <p className="text-xs text-on-surface-variant mt-auto pt-2 border-t border-outline/15">
                  <span className="font-semibold">Best for:</span> {best}
                </p>
              </div>
            ))}
          </div>

          <div className="space-y-5">
            <div className="flex gap-4 items-start">
              <Sparkles className="w-5 h-5 text-primary flex-none mt-1" aria-hidden="true" />
              <div>
                <h3 className="text-base font-bold text-on-surface mb-1">Then the AI reads it back to you</h3>
                <p className="text-on-surface-variant leading-relaxed">
                  Once the transcript exists you can generate a summary, pull out action items, have
                  speakers labelled, or ask the transcript a direct question. Download the transcript
                  as plain text, or copy any card straight into Notion, Docs or Slack.
                </p>
              </div>
            </div>
            <div className="flex gap-4 items-start">
              <Languages className="w-5 h-5 text-primary flex-none mt-1" aria-hidden="true" />
              <div>
                <h3 className="text-base font-bold text-on-surface mb-1">Or translate it</h3>
                <p className="text-on-surface-variant leading-relaxed">
                  Live Translator transcribes and translates as someone speaks. TTS Translator reads
                  the translation back out loud in a natural voice. Live transcription covers over
                  100 languages.
                </p>
              </div>
            </div>
          </div>
        </section>

        {/* ---------------- PART TWO ---------------- */}
        <section id="assistant" className="mb-16 scroll-mt-24">
          <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest mb-2">Part two</p>
          <h2 className="text-3xl font-extrabold text-on-surface mb-3">An assistant that answers for you</h2>
          <p className="text-on-surface-variant leading-relaxed mb-8">
            This half has nothing to do with your recordings. You teach an assistant about your
            business once, then put it where your customers already are.
          </p>

          <ol className="space-y-8">
            <li className="flex gap-4 items-start">
              <span className="flex-none w-7 h-7 rounded-full bg-surface-container border border-outline/30 text-xs font-bold text-on-surface flex items-center justify-center mt-0.5">1</span>
              <div>
                <h3 className="text-base font-bold text-on-surface mb-1">Teach it what it needs to know</h3>
                <p className="text-on-surface-variant leading-relaxed">
                  You fill in what you do, what you sell, your pricing, and the objections you hear
                  most. That becomes the only thing it is allowed to answer from — it will say it
                  does not know rather than invent something about your business.
                </p>
              </div>
            </li>

            <li className="flex gap-4 items-start">
              <span className="flex-none w-7 h-7 rounded-full bg-surface-container border border-outline/30 text-xs font-bold text-on-surface flex items-center justify-center mt-0.5">2</span>
              <div className="w-full">
                <h3 className="text-base font-bold text-on-surface mb-3">Put it where people will find it</h3>
                <div className="space-y-4">
                  <div className="rounded-xl border border-outline/20 p-5">
                    <div className="flex items-center gap-2 mb-2">
                      <Globe className="w-4 h-4 text-primary" aria-hidden="true" />
                      <h4 className="text-sm font-bold text-on-surface">On your own website</h4>
                    </div>
                    <p className="text-sm text-on-surface-variant leading-relaxed mb-3">
                      One line of HTML, anywhere in your page. A chat bubble appears in the corner
                      and answers your visitors.
                    </p>
                    <div className="overflow-x-auto">
                      <code className="block text-xs bg-surface-container rounded-lg p-3 whitespace-pre text-on-surface">
                        {'<script src="https://soundinked.com/widget.js"\n        data-key="wgt_live_…" async></script>'}
                      </code>
                    </div>
                  </div>

                  <div className="rounded-xl border border-outline/20 p-5">
                    <div className="flex items-center gap-2 mb-2">
                      <MessagesSquare className="w-4 h-4 text-primary" aria-hidden="true" />
                      <h4 className="text-sm font-bold text-on-surface">In your Facebook Page messages</h4>
                    </div>
                    <p className="text-sm text-on-surface-variant leading-relaxed">
                      Connect your Page once, and the assistant replies to people who message it —
                      including outside your working hours. You keep full visibility of every
                      conversation, and you can take over at any point.
                    </p>
                  </div>

                  <div className="rounded-xl border border-outline/20 p-5">
                    <div className="flex items-center gap-2 mb-2">
                      <Mic className="w-4 h-4 text-primary" aria-hidden="true" />
                      <h4 className="text-sm font-bold text-on-surface">As a voice conversation</h4>
                    </div>
                    <p className="text-sm text-on-surface-variant leading-relaxed">
                      Talk to it out loud and it answers out loud — useful for testing how it sounds
                      before you put it in front of customers.
                    </p>
                  </div>
                </div>
              </div>
            </li>

            <li className="flex gap-4 items-start">
              <span className="flex-none w-7 h-7 rounded-full bg-surface-container border border-outline/30 text-xs font-bold text-on-surface flex items-center justify-center mt-0.5">3</span>
              <div>
                <div className="flex items-center gap-2 mb-1">
                  <CalendarCheck className="w-4 h-4 text-primary" aria-hidden="true" />
                  <h3 className="text-base font-bold text-on-surface">Let it book appointments</h3>
                </div>
                <p className="text-on-surface-variant leading-relaxed">
                  Connect your Cal.com calendar and the assistant can offer real times and make the
                  booking inside the conversation, instead of telling someone to email you. Your
                  calendar decides the timezone, so there is nothing to keep in sync.
                </p>
              </div>
            </li>
          </ol>
        </section>

        {/* ---------------- COSTS ---------------- */}
        <section className="mb-16">
          <h2 className="text-3xl font-extrabold text-on-surface mb-3">What things cost</h2>
          <p className="text-on-surface-variant leading-relaxed mb-6">
            Everything runs on one pool of credits, so you are never picking between features.
            One credit is one cent.
          </p>
          <div className="overflow-x-auto rounded-xl border border-outline/20">
            <table className="w-full text-sm">
              <thead className="bg-surface-container">
                <tr>
                  <th className="text-left p-3 font-semibold text-on-surface">What you do</th>
                  <th className="text-left p-3 font-semibold text-on-surface whitespace-nowrap">What it costs</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-outline/10">
                {CREDIT_ROWS.map((r) => (
                  <tr key={r.label}>
                    <td className="p-3 align-top">
                      <span className="font-semibold text-on-surface">{r.label}</span>
                      <span className="block text-xs text-on-surface-variant mt-1">{r.note}</span>
                    </td>
                    <td className="p-3 align-top text-on-surface-variant whitespace-nowrap">{r.cost}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-5 rounded-xl bg-surface-container p-5">
            <h3 className="text-base font-bold text-on-surface mb-2">Starting free</h3>
            <p className="text-sm text-on-surface-variant leading-relaxed">
              You get {FREE_TIER.dailyCredits} credits every day without a card — about{' '}
              {FREE_TIER.dailyFileMinutes} minutes of file or link transcription, renewed daily.
              That free allowance covers file and link transcription; live sessions and the assistant
              channels run on a plan, which starts at {PLANS.starter.price} a month.{' '}
              <Link to="/pricing" className="text-primary font-semibold hover:underline">Full pricing</Link>.
            </p>
          </div>
        </section>

        {/* ---------------- DATA ---------------- */}
        <section className="mb-16">
          <h2 className="text-3xl font-extrabold text-on-surface mb-3">Your content and privacy</h2>
          <p className="text-on-surface-variant leading-relaxed">
            Delete saved transcripts and chats from Transcripts, or knowledge documents from
            Chat Assistant → Knowledge. Enabled knowledge can inform visitor replies; deleting a
            source does not erase earlier saved replies. Temporary files and backups have separate
            cleanup rules. If you are recording other people, consent rules differ by country and that part is
            on you — the{' '}
            <Link to="/legal/recording-consent" className="text-primary font-semibold hover:underline">recording consent guide</Link>{' '}
            covers what to check. The{' '}
            <Link to="/privacy" className="text-primary font-semibold hover:underline">privacy policy</Link>{' '}
            sets out exactly what is stored and for how long.
          </p>
        </section>

        {/* ---------------- NEXT ---------------- */}
        <section className="mb-12">
          <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest mb-4">
            If you want the version for your situation
          </p>
          <div className="flex flex-wrap gap-3">
            {USE_CASES.map((uc) => (
              <Link
                key={uc.slug}
                to={`/for/${uc.slug}`}
                className="px-4 py-2 rounded-lg border border-outline/30 text-sm font-semibold text-on-surface hover:border-primary hover:text-primary transition-colors"
              >
                {uc.navLabel}
              </Link>
            ))}
            <Link
              to="/help"
              className="px-4 py-2 rounded-lg border border-outline/30 text-sm font-semibold text-on-surface hover:border-primary hover:text-primary transition-colors"
            >
              Setup guides
            </Link>
          </div>
        </section>

        <section className="rounded-2xl bg-surface-container p-8 text-center">
          <h2 className="text-2xl font-extrabold text-on-surface mb-3">Try it on one recording</h2>
          <p className="text-on-surface-variant leading-relaxed mb-6 max-w-md mx-auto">
            The free allowance renews every day, so you can run something real through it before
            deciding anything.
          </p>
          <Link to={cta} className="inline-flex items-center gap-2 px-6 py-3 bg-primary text-on-primary rounded-xl font-bold hover:brightness-105 transition-all">
            {ctaLabel}
          </Link>
        </section>

      </div>
    </div>
  );
}
