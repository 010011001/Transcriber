import { useEffect } from 'react';
import { Link, Navigate, useParams } from 'react-router-dom';
import { Check, ArrowRight } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { USE_CASE_BY_SLUG, USE_CASES } from '../data/useCases';

/**
 * One component behind every /for/* page.
 *
 * The copy lives in data/useCases.ts because seo.ts emits the same FAQ text as
 * JSON-LD — schema that describes Q&A a visitor cannot see is a structured-data
 * violation, so both have to read one source.
 *
 * An unknown slug redirects home rather than rendering an empty shell: a soft
 * 404 that returns 200 with no content is the kind of page Google indexes and
 * then holds against the whole domain.
 */
export default function UseCase() {
  const { slug } = useParams<{ slug: string }>();
  const { user } = useAuth();
  const useCase = slug ? USE_CASE_BY_SLUG[slug] : undefined;

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [slug]);

  if (!useCase) return <Navigate to="/" replace />;

  const others = USE_CASES.filter((u) => u.slug !== useCase.slug);

  return (
    <div className="w-full pt-8 pb-16 px-6">
      <div className="max-w-3xl mx-auto">

        {/* Hero */}
        <div className="mb-12">
          <p className="text-xs font-bold text-primary uppercase tracking-widest mb-3">
            {useCase.eyebrow}
          </p>
          <h1 className="text-4xl sm:text-5xl font-extrabold text-on-surface tracking-tight leading-tight mb-5">
            {useCase.heading}
          </h1>
          <p className="text-lg text-on-surface-variant leading-relaxed">{useCase.intro}</p>
          <div className="flex flex-wrap gap-3 items-center mt-8">
            <Link
              to={user ? '/transcripts' : '/signup'}
              className="px-6 py-3 bg-primary text-on-primary rounded-xl font-bold hover:brightness-105 transition-all"
            >
              {user ? 'Go to your transcripts' : 'Start for free'}
            </Link>
            <Link
              to="/pricing"
              className="px-6 py-3 border-2 border-outline text-on-surface hover:border-primary hover:text-primary rounded-xl font-bold transition-colors"
            >
              See pricing
            </Link>
          </div>
        </div>

        {/* Benefits */}
        <section className="mb-14">
          <div className="grid gap-6 sm:grid-cols-3">
            {useCase.benefits.map((b) => (
              <div key={b.title} className="flex flex-col gap-2">
                <h2 className="text-base font-bold text-on-surface leading-snug">{b.title}</h2>
                <p className="text-sm text-on-surface-variant leading-relaxed">{b.body}</p>
              </div>
            ))}
          </div>
        </section>

        {/* Worked example */}
        <section className="mb-14">
          <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest mb-4">
            What you get back
          </p>
          <div className="rounded-2xl border border-outline/20 overflow-hidden">
            <div className="px-5 py-3 bg-surface-container border-b border-outline/20">
              <span className="font-mono text-xs text-on-surface-variant">{useCase.sample.filename}</span>
            </div>
            <div className="p-5 border-b border-outline/20">
              <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest mb-3">
                Transcript
              </p>
              <div className="space-y-3">
                {useCase.sample.transcript.map((line, i) => (
                  <p key={i} className="text-sm text-on-surface-variant leading-relaxed">{line}</p>
                ))}
              </div>
            </div>
            <div className="p-5 grid gap-6 sm:grid-cols-2">
              {useCase.sample.cards.map((card) => (
                <div key={card.title}>
                  <p className="text-[10px] font-bold text-primary uppercase tracking-widest mb-3">
                    {card.title}
                  </p>
                  <ul className="space-y-2">
                    {card.items.map((item) => (
                      <li key={item} className="flex gap-2 items-start text-sm text-on-surface-variant leading-relaxed">
                        <Check className="w-4 h-4 text-primary flex-none mt-0.5" aria-hidden="true" />
                        <span>{item}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </div>
          <p className="text-xs text-on-surface-variant mt-3">
            An illustration of the output format, not a guarantee of wording.
          </p>
        </section>

        {/* Steps */}
        <section className="mb-14">
          <h2 className="text-2xl font-extrabold text-on-surface mb-6">How it works</h2>
          <ol className="space-y-4">
            {useCase.steps.map((step, i) => (
              <li key={i} className="flex gap-4 items-start">
                <span className="flex-none w-7 h-7 rounded-full bg-surface-container border border-outline/30 text-xs font-bold text-on-surface flex items-center justify-center">
                  {i + 1}
                </span>
                <p className="text-on-surface-variant leading-relaxed pt-0.5">{step}</p>
              </li>
            ))}
          </ol>
        </section>

        {/* FAQ — this text is also emitted as FAQPage JSON-LD by seo.ts. Keep
            them in step by editing data/useCases.ts, never this markup. */}
        <section className="mb-14">
          <h2 className="text-2xl font-extrabold text-on-surface mb-6">Common questions</h2>
          <div className="space-y-6">
            {useCase.faqs.map((faq) => (
              <div key={faq.q}>
                <h3 className="text-base font-bold text-on-surface mb-2">{faq.q}</h3>
                <p className="text-on-surface-variant leading-relaxed">{faq.a}</p>
              </div>
            ))}
          </div>
          <p className="text-sm text-on-surface-variant mt-6">
            More detail in the <Link to="/help" className="text-primary font-semibold hover:underline">help and setup guides</Link>
            {' '}and the <Link to="/legal/recording-consent" className="text-primary font-semibold hover:underline">recording consent guide</Link>.
          </p>
        </section>

        {/* Cross-links. Internal linking is how these pages get discovered — an
            orphan page with no inbound links is one Google deprioritises. */}
        <section className="mb-12">
          <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest mb-4">
            Other ways people use SoundInked
          </p>
          <div className="flex flex-wrap gap-3">
            {others.map((o) => (
              <Link
                key={o.slug}
                to={`/for/${o.slug}`}
                className="px-4 py-2 rounded-lg border border-outline/30 text-sm font-semibold text-on-surface hover:border-primary hover:text-primary transition-colors"
              >
                {o.navLabel}
              </Link>
            ))}
          </div>
        </section>

        {/* Closing CTA */}
        <section className="rounded-2xl bg-surface-container p-8 text-center">
          <h2 className="text-2xl font-extrabold text-on-surface mb-3">Try it on one file</h2>
          <p className="text-on-surface-variant leading-relaxed mb-6 max-w-md mx-auto">
            The free tier renews every day, so you can run a real recording through it before deciding anything.
          </p>
          <Link
            to={user ? '/transcripts' : '/signup'}
            className="inline-flex items-center gap-2 px-6 py-3 bg-primary text-on-primary rounded-xl font-bold hover:brightness-105 transition-all"
          >
            {user ? 'Go to your transcripts' : 'Start for free'}
            <ArrowRight className="w-4 h-4" aria-hidden="true" />
          </Link>
        </section>

      </div>
    </div>
  );
}
