import { useEffect, useState } from 'react';
import { Calendar, MessageCircle, Plug, ExternalLink, Loader2 } from 'lucide-react';
import { SaaSCard } from '../components';
import ConnectionsManager from '../components/ConnectionsManager';
import FacebookPagesManager from '../components/connectors/FacebookPagesManager';
import { useAuth } from '../contexts/AuthContext';
import { Link } from 'react-router-dom';

/** Everything the assistant plugs into, in one place.
 *
 * These used to live inside the Integration page, below an API-key card. That
 * put "connect your calendar" — a thing a dentist does — under a heading aimed
 * at people writing code, which is the wrong audience for the wrong task.
 *
 * The page is grouped by WHAT A CONNECTOR DOES rather than by vendor, because
 * the three kinds behave differently and a flat list of cards stops making
 * sense once there are more than about four:
 *
 *   Channels      where the assistant answers    (Messenger, and the website
 *                                                 widget, which lives on the
 *                                                 Integration page with its
 *                                                 embed code)
 *   Actions       what it can actually do        (Cal.com, custom webhook)
 *   Destinations  where the output ends up       (nothing yet)
 *
 * A new connector then joins a section instead of becoming another loose card.
 */

function SectionHeading({ icon, title, blurb }: {
  icon: React.ReactNode; title: string; blurb: string;
}) {
  return (
    <div className="flex items-start gap-2.5 mb-3">
      <div className="mt-0.5 text-on-surface-variant shrink-0">{icon}</div>
      <div>
        <h2 className="text-[15px] font-semibold text-on-surface">{title}</h2>
        <p className="text-[12px] text-on-surface-variant mt-0.5">{blurb}</p>
      </div>
    </div>
  );
}

/** Placeholder for a connector that is planned but not built.
 *
 * Shown rather than hidden on purpose: an owner deciding whether SoundInked
 * fits their business wants to know what is coming, and an empty section reads
 * as an abandoned feature. Labelled clearly so it never looks clickable. */
function ComingSoon({ name, why }: { name: string; why: string }) {
  return (
    <div className="flex items-center justify-between gap-4 px-3.5 py-3 rounded-lg
                    border border-dashed border-outline/40">
      <div>
        <div className="text-[13px] font-medium text-on-surface-variant">{name}</div>
        <div className="text-[11.5px] text-on-surface-variant/80 mt-0.5">{why}</div>
      </div>
      <span className="shrink-0 text-[10px] font-semibold uppercase tracking-wider
                       text-on-surface-variant/70 px-2 py-1 rounded-md bg-surface-container">
        Planned
      </span>
    </div>
  );
}

export default function Connectors() {
  const {user}=useAuth();
  const business=user?.access_summary?.business_actions??user?.access_summary?.voice_agent??false;
  const messenger=user?.access_summary?.messenger??user?.access_summary?.voice_agent??false;
  const [ready, setReady] = useState(false);
  useEffect(() => { setReady(true); }, []);

  return (
    <div className="max-w-2xl mx-auto px-4 py-8 space-y-8">
      <div>
        <h1 className="text-[20px] font-semibold text-on-surface">Connectors</h1>
        <p className="text-[13px] text-on-surface-variant mt-1">
          Connect the tools you already use, so your assistant can answer in more
          places and actually do things.
        </p>
      </div>

      {!ready ? (
        <div className="flex items-center gap-2 text-[13px] text-on-surface-variant">
          <Loader2 size={14} className="animate-spin" /> Loading…
        </div>
      ) : (
        <>
          {/* ── Channels ─────────────────────────────────────────────── */}
          <section>
            <SectionHeading
              icon={<MessageCircle size={16} />}
              title="Channels"
              blurb="Where your assistant answers people."
            />
            <div className="space-y-3">
              {messenger?<FacebookPagesManager />:<SaaSCard className="p-4"><p className="text-sm">Messenger is available on Pro or during your free trial.</p><Link to="/pricing" className="mt-2 inline-block text-sm font-semibold text-primary">Upgrade to Pro</Link></SaaSCard>}
              <ComingSoon
                name="WhatsApp Business"
                why="How most customers actually message a business. Needs Meta business verification."
              />
            </div>
            <p className="text-[11.5px] text-on-surface-variant/80 mt-3">
              Your website assistant lives on the{' '}
              <a href="/developer" className="text-primary hover:underline">
                Integration page
              </a>{' '}
              with its embed code.
            </p>
          </section>

          {/* ── Actions ──────────────────────────────────────────────── */}
          <section>
            <SectionHeading
              icon={<Calendar size={16} />}
              title="Actions"
              blurb="What your assistant can do for a customer — check a time, take a booking."
            />
            {business?<ConnectionsManager />:<SaaSCard className="p-4"><p className="text-sm">Business actions and bookings require Pro or an active free trial.</p><Link to="/pricing" className="mt-2 inline-block text-sm font-semibold text-primary">Upgrade to Pro</Link></SaaSCard>}
          </section>

          {/* ── Destinations ─────────────────────────────────────────── */}
          <section>
            <SectionHeading
              icon={<ExternalLink size={16} />}
              title="Destinations"
              blurb="Where your transcripts and summaries end up."
            />
            <div className="space-y-3">
              <ComingSoon
                name="Notion"
                why="Send a transcript and its summary straight into a database."
              />
              <ComingSoon
                name="Google Drive"
                why="Save every transcript to a folder automatically."
              />
            </div>
            <p className="text-[11.5px] text-on-surface-variant/80 mt-3">
              You can already do this today with the custom webhook above — point it
              at Zapier, Make or n8n and route the result anywhere.
            </p>
          </section>

          <SaaSCard className="p-4">
            <div className="flex items-start gap-2.5">
              <Plug size={15} className="text-on-surface-variant mt-0.5 shrink-0" />
              <p className="text-[12.5px] text-on-surface-variant">
                Missing something you use? Tell us on the{' '}
                <a href="/help" className="text-primary hover:underline">Help page</a>{' '}
                — what people ask for is what gets built next.
              </p>
            </div>
          </SaaSCard>
        </>
      )}
    </div>
  );
}
