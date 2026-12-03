import { useEffect } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { PLANS, FREE_TIER, TRIAL, ADDONS, RATES, LIMITS } from '../lib/plans';
import HelpVideoGuides from '../components/HelpVideoGuides';

/**
 * Public help centre (/help).
 *
 * EVERY number here is derived from lib/plans.ts — never typed inline. That is
 * deliberate: a docs page is dozens of figures in one file, and hardcoding them
 * is how "2 credits per card" and "PDF, TXT, SRT export" ended up on a live page
 * that no longer matched the product. If a rate changes, change plans.ts (and
 * the backend config it mirrors) and this page follows.
 */

const RESET = `${LIMITS.dailyResetUtcHour}:00 UTC`;

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section id={id} className="scroll-mt-24">
      <h2 className="text-lg font-bold text-on-surface mb-3">{title}</h2>
      <div className="space-y-3">{children}</div>
    </section>
  );
}

function Table({ head, rows }: { head: string[]; rows: React.ReactNode[][] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm border border-outline/20 rounded-lg overflow-hidden">
        <thead>
          <tr className="bg-surface-container">
            {head.map((h) => (
              <th key={h} className="text-left font-semibold text-on-surface px-3 py-2 whitespace-nowrap">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-t border-outline/20">
              {r.map((cell, j) => (
                <td key={j} className="px-3 py-2 align-top">{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const yes = <span className="text-green font-semibold">Yes</span>;
const no = <span className="text-on-surface-variant">—</span>;

export default function Help() {
  const { hash, search } = useLocation();

  // Deep links land here from in-app entry points (credits widget -> #credits,
  // lock screens -> #plans). React Router does NOT scroll to a hash on its own,
  // and scrolling to top unconditionally would swallow those links — so honour
  // the hash when there is one, and only reset to top when there isn't.
  useEffect(() => {
    const id = hash.replace('#', '');
    if (id) {
      const el = document.getElementById(id);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        return;
      }
    }
    window.scrollTo(0, 0);
  }, [hash, search]);

  const tiers = [PLANS.starter, PLANS.creator, PLANS.pro];

  return (
    <div className="w-full pt-8 pb-16 px-6">
      <div className="max-w-6xl mx-auto">
        <div className="mb-10">
          <p className="text-xs font-bold text-primary uppercase tracking-widest mb-3">Help centre</p>
          <h1 className="text-4xl font-extrabold text-on-surface mb-3">Help &amp; guides</h1>
          <p className="max-w-2xl text-base leading-relaxed text-on-surface-variant">
            Upload your CV, teach an assistant about your projects, or turn a recording into useful text. Follow a video or find the instructions below.
          </p>
          <div className="mt-5 flex flex-wrap gap-2 text-xs font-semibold"><Link to="?guide=cv-projects#guides" className="rounded-full bg-primary/10 px-3.5 py-2 text-primary hover:bg-primary/15">I want to upload my CV</Link><Link to="?guide=knowledge-library#guides" className="rounded-full bg-primary/10 px-3.5 py-2 text-primary hover:bg-primary/15">I have lots of project files</Link><Link to="?guide=file-url#guides" className="rounded-full bg-primary/10 px-3.5 py-2 text-primary hover:bg-primary/15">I want to transcribe a link</Link><a href="#help-topics" className="rounded-full px-3.5 py-2 text-on-surface-variant hover:text-primary">Browse written help ↓</a></div>
        </div>

        <div className="space-y-10 text-on-surface-variant leading-relaxed">
          <Section id="guides" title="Watch and follow along">
            <HelpVideoGuides />
          </Section>
          <section id="help-topics" className="scroll-mt-24">
            <h2 className="text-lg font-bold text-on-surface mb-3">Browse written help</h2>
        <nav aria-label="Help contents" className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2">
          {[
            ['guides', 'Video guides'],
            ['start', 'Getting started'],
            ['knowledge', 'CV & project files'],
            ['credits', 'How credits work'],
            ['plans', 'Plans'],
            ['tools', 'The tools'],
            ['connectors', 'Facebook Page'],
            ['results', 'Better results'],
            ['account', 'Your account'],
            ['trouble', 'Troubleshooting'],
            ['limits', 'Limits'],
          ].map(([id, label]) => (
            <a
              key={id}
              href={`#${id}`}
              className="text-sm px-3 py-2 rounded-lg border border-outline/30 text-on-surface-variant hover:text-primary hover:border-primary/50 transition-colors"
            >
              {label}
            </a>
          ))}
        </nav>
          </section>
          <Section id="start" title="Getting started">
            <div className="grid gap-3 sm:grid-cols-2">
              <Link to="/chat-assistant" className="rounded-xl border border-outline/25 bg-surface p-4 hover:border-primary/40"><h3 className="font-semibold text-on-surface">Build a chat assistant</h3><p className="mt-1 text-sm">Create a profile, upload your CV or project files, enable its sources, then test in Playground.</p></Link>
              <Link to="/transcripts" className="rounded-xl border border-outline/25 bg-surface p-4 hover:border-primary/40"><h3 className="font-semibold text-on-surface">Transcribe a recording</h3><p className="mt-1 text-sm">Upload an audio/video file or public link, then read, summarize or export the result.</p></Link>
            </div>
            <h3 className="font-semibold text-on-surface pt-2">Your first transcript</h3>
            <ol className="list-decimal pl-5 space-y-2">
              <li>
                <span className="font-semibold text-on-surface">Add something to transcribe.</span>{' '}
                On the Transcripts page, paste a link or upload an audio or video file. Or open Live
                Transcript to capture a conversation as it happens.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Wait for it to finish.</span>{' '}
                You can leave the page — it keeps working, and you'll get a notification when it's ready.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Read, copy or export.</span>{' '}
                Open the transcript to read it with timestamps, copy it, or download it as a .txt file.
                On a paid plan, Studio AI can summarise it for you.
              </li>
            </ol>
          </Section>

          <Section id="knowledge" title="CVs, projects and the Knowledge Library">
            <p>There are two ways to teach your assistant. Use <strong className="text-on-surface">CV upload</strong> for a short professional profile you can review and edit. Use the <strong className="text-on-surface">Knowledge Library</strong> for complete project documents, workflows and other reference files.</p>
            <div className="space-y-2">
              {[
                ['Where is the CV upload?', <>Open Chat Assistant, choose your assistant, then Settings → Upload CV &amp; add projects / edit instructions. Select a PDF or DOCX up to {LIMITS.cvMaxMB} MB. Review the preview and choose Apply Selected; uploading alone does not apply it. <Link className="font-semibold text-primary" to="?guide=cv-projects#guides">Watch CV upload →</Link></>],
                ['How do I add lots of project or workflow files?', <>Open Chat Assistant → Knowledge. Choose Upload files for multiple files, or Upload folder for a collection on your device. Use TXT, Markdown, text-based PDF or DOCX. Each batch can contain {LIMITS.knowledgeLibrary.batchFiles} files and {LIMITS.knowledgeLibrary.batchMB} MB total, with a {LIMITS.knowledgeLibrary.fileMB} MB limit per file. Review each upload result, then enable the ready documents. <Link className="font-semibold text-primary" to="?guide=knowledge-library#guides">Watch knowledge import →</Link></>],
                ['Why does my PDF fail or have no readable text?', <>The importer needs selectable text. Image-only scans need OCR first. Password protection, unsupported formats, an empty file or a file over the limit can also prevent import. Check the result shown beside that file; a failed file does not mean every file in the batch failed.</>],
                ['Why does the assistant not know a file I uploaded?', <>Confirm that you selected the right assistant, the document is ready and “Use for this assistant” is enabled. New documents start disabled. Preview the text, give the source a clear title and search tags, then ask a specific question in Playground. Check the source titles returned with the reply. Retrieval may omit an unrelated or weakly matched passage.</>],
                ['Can I reuse files or replace an outdated version?', <>Use the existing-document attachment control in Knowledge to reuse your own library sources. Replace updates a document after indexing succeeds. Disabling a document affects retrieval for the selected assistant. Deleting the library document removes it across your assistants; earlier saved chat replies remain.</>],
                ['Will visitors see my CV and project information?', <>Selected profile sections and enabled documents can inform replies on your published channels. Raw library previews require your account, but content and source titles can appear in answers. Include only material you are authorized to share. Review your visitor privacy notice before publishing.</>],
              ].map(([question, answer]) => <details key={String(question)} className="rounded-xl border border-outline/25 bg-surface px-4 py-3"><summary className="cursor-pointer text-sm font-semibold text-on-surface">{question}</summary><div className="mt-3 text-sm leading-relaxed">{answer}</div></details>)}
            </div>
            <p className="text-sm">You can keep up to {LIMITS.knowledgeLibrary.documents.toLocaleString()} documents and {LIMITS.knowledgeLibrary.accountMB} MB of extracted text in an account. Keep your original files: the library retains extracted text rather than an original-file download. See the <Link to="/privacy" className="font-semibold text-primary">Privacy Policy</Link> for retention and deletion details.</p>
          </Section>

          <Section id="credits" title="How credits work">
            <p>
              Everything runs on one shared credit balance — you don't buy minutes for each tool
              separately. These are the rates:
            </p>
            <p className="text-sm">
              One credit is <span className="font-semibold text-on-surface">one US cent</span> —
              a $10 plan is 1,000 credits, a $30 plan is 3,000. Plan prices are set in USD and
              exclude tax; your local currency and any VAT, GST or sales tax due where
              you are is shown at checkout.
            </p>
            <Table
              head={['What you\'re doing', 'What it costs']}
              rows={[
                ['Transcribing a file or link', `1 credit per ${RATES.fileMinutesPerCredit} minutes of audio`],
                ['Live Transcript', `1 credit per ${RATES.liveMinutesPerCredit} minutes`],
                ['AI Assistant during a live session', <span className="text-green font-semibold">Included</span>],
                ['Studio AI card', `Free within your daily allowance, then ${RATES.cardOverflow} credit each`],
                ['TTS Translator capture', `${RATES.ttsCapture} credit per capture — playback included`],
                ['Chat Assistant — chat', '1 credit per conversation, charged on the first successful reply; empty and failed chats are free'],
                [
                  'Translating a transcript',
                  `${RATES.translateShort} credits under ${RATES.translateThresholdMinutes} min · ${RATES.translateLong} credits over`,
                ],
              ]}
            />

            <h3 className="text-base font-bold text-on-surface pt-2">Which credits get used first</h3>
            <p>
              You may hold more than one kind at once. They're always spent in this order, so whatever
              expires soonest goes first:
            </p>
            <ol className="list-decimal pl-5 space-y-2">
              <li>
                <span className="font-semibold text-on-surface">Daily free credits</span> — {FREE_TIER.dailyCredits} a
                day, and they only work on file and link transcription. They reset at {RESET} and don't roll over.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Trial credits</span> — the {TRIAL.credits} credits
                from your {TRIAL.days}-day trial. They work on everything, and they end when the trial does.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Plan credits</span> — your monthly allowance.
                These reset to full at monthly renewal, or on the first of each UTC month for annual plans; unused credits do not carry over.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Add-on credits</span> — bought in a pack.
                These never expire, which is why they're spent last.
              </li>
            </ol>
            <p className="bg-surface-container border-l-2 border-primary rounded-lg px-4 py-3">
              <span className="font-semibold text-on-surface">Your balance is the total of all four.</span>{' '}
              Open <Link to="/profile" className="text-primary font-medium">Profile</Link> to see the
              breakdown. A balance that looks stuck is usually daily credits, which can only be spent on
              file and link transcription.
            </p>
          </Section>

          <Section id="plans" title="Plans">
            <Table
              head={['', 'Free', ...tiers.map((t) => t.name)]}
              rows={[
                ['Price', '$0', ...tiers.map((t) => `${t.price}/mo`)],
                [
                  'Credits',
                  `${FREE_TIER.dailyCredits}/day`,
                  ...tiers.map((t) => `${t.monthlyCredits.toLocaleString()}/mo`),
                ],
                ['File & link transcription', yes, ...tiers.map(() => yes)],
                ['Live Transcript', no, ...tiers.map(() => yes)],
                [
                  'AI Assistant (live)',
                  no,
                  `${LIMITS.starterCoachPreviews} sessions/week`,
                  'Unlimited',
                  'Unlimited',
                ],
                [
                  'Studio AI cards/day',
                  FREE_TIER.cardsPerDay === 0 ? no : String(FREE_TIER.cardsPerDay),
                  ...tiers.map((t) => String(t.cardsPerDay)),
                ],
                ['TTS Translator', no, no, yes, yes],
                ['Private chat conversations / month', no, '50', '200', 'Shared credits; no extra cap'],
                ['Website chat, Messenger, bookings & Chat API', no, no, no, yes],
                ['API & webhooks', no, no, yes, yes],
                ['Jobs at once', String(FREE_TIER.concurrent), ...tiers.map((t) => String(t.concurrent))],
              ]}
            />

            <h3 className="text-base font-bold text-on-surface pt-2">Your free trial</h3>
            <p>
              New accounts get <span className="font-semibold text-on-surface">{TRIAL.days} days with
              everything unlocked</span> and {TRIAL.credits} trial credits — including Live Transcript,
              the AI Assistant, TTS Translator and Chat Assistant, plus {TRIAL.cardsPerDay} Studio AI cards a
              day. The only thing a trial can't do is buy add-on credit packs.
            </p>
            <p>
              When the trial ends your account moves to Free, and any unused trial credits go with it.
              Subscribing during the trial replaces it with your plan straight away.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Add-on credit packs</h3>
            <p>
              If you run out mid-month, subscribers can buy a one-off pack. These credits{' '}
              <span className="font-semibold text-on-surface">never expire</span> and stack on top of your
              monthly allowance.
            </p>
            <Table
              head={['Pack', 'Credits', 'Price', 'Roughly']}
              rows={ADDONS.map((a) => [
                a.name,
                a.credits.toLocaleString(),
                a.price,
                `${a.fileHours} hrs of file audio`,
              ])}
            />
          </Section>

          <Section id="tools" title="The tools">
            <p>
              Prefer watching? The main tools each have a short{' '}
              <a href="#guides" className="text-primary font-medium">video guide</a> above.
            </p>
            <h3 className="text-base font-bold text-on-surface">Transcribe a file or link</h3>
            <p>
              Paste a link or upload a recording from the Transcripts page. Files can be up to{' '}
              <span className="font-semibold text-on-surface">{LIMITS.webUploadGB} GB</span> — large ones
              upload in chunks automatically. Most common audio and video formats work, including MP3,
              M4A, WAV, FLAC, OGG, OPUS, AAC, MP4, MOV, MKV, WEBM and AVI. Video is fine; only the audio
              is used. You can close the tab and come back.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Live Transcript</h3>
            <p>
              Transcribes a conversation as people speak. Choose English, Spanish, French, German,
              Italian, or Portuguese in the spoken-language picker. A session can run up to{' '}
              <span className="font-semibold text-on-surface">{LIMITS.liveMaxHours} hours</span>. Use the
              float window to pop the transcript out while you work elsewhere, and turn on the AI Assistant
              before you start if you want live suggestions. Credits are taken as the session runs, so
              ending it when you're done is the cheapest habit.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Live Translator</h3>
            <p>
              Turn on Translator before starting a live session and you get two panels side by side: the
              speaker's own words on the left, and a running translation on the right. It covers around
              100 spoken languages.
            </p>
            <p>
              <span className="font-semibold text-on-surface">How fast it feels depends on the language.</span>{' '}
              English, Spanish, French, German, Italian and Portuguese stream word by word and appear
              almost instantly. Every other language — Chinese, Japanese, Tagalog, Thai, Arabic and the
              rest — is handled in short segments: it waits for a natural pause before translating, so you
              get whole sentences instead of half-finished fragments. That's a deliberate trade. Translating
              every fragment the moment it arrives is faster but reads badly, because a sentence's meaning
              often isn't clear until it ends. Expect translated text for those languages a few seconds
              behind the speech.
            </p>
            <p>
              It follows the language actually being spoken rather than locking to the one you picked, so
              if someone switches languages mid-conversation the transcript keeps up. If you speak your
              target language, that line simply isn't translated — there's nothing to translate.
            </p>
            <p className="bg-surface-container border-l-2 border-primary rounded-lg px-4 py-3">
              Translation is built for following a conversation as it happens, and it's good at that — but
              it's machine translation. Give it a read before you forward it on, and don't use it where a
              certified translation is required.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Live Coach</h3>
            <p>
              During a live session the assistant listens and suggests what to say next, working from a
              knowledge base you write in advance. There are three kinds — <span className="font-medium text-on-surface">Interview</span>{' '}
              (your background), <span className="font-medium text-on-surface">Sales</span> (your product,
              pricing and objections) and <span className="font-medium text-on-surface">Discovery</span>{' '}
              (your track record and the questions you need answered).
            </p>
            <p>
              Build these on the <Link to="/assistant" className="font-medium text-primary">Live Coach</Link> page: create a profile, add sections, and star the one you
              want live sessions to use. Each section holds up to {LIMITS.knowledgeChars.toLocaleString()}{' '}
              characters. For an interview profile you can upload a CV (.pdf or .docx, up to {LIMITS.cvMaxMB} MB)
              and it will fill the sections for you to review.
            </p>
            <p className="bg-surface-container border-l-2 border-primary rounded-lg px-4 py-3">
              On <span className="font-semibold text-on-surface">{PLANS.starter.name}</span>, you get{' '}
              {LIMITS.starterCoachPreviews} assistant-powered live sessions a week, resetting Monday.{' '}
              {PLANS.creator.name} and {PLANS.pro.name} are unlimited. Building and editing profiles is
              unlimited on every paid plan.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Studio AI</h3>
            <p>
              Open any finished transcript and Studio AI turns it into summaries, action items and other
              cards, or answers questions in Ask anything. Your daily allowance is{' '}
              {tiers.map((t) => `${t.cardsPerDay} on ${t.name}`).join(', ')} — it resets at {RESET}. Past
              the allowance, each extra card costs {RATES.cardOverflow} credit. If it guessed the content
              type wrong, hit Redetect.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">TTS Translator</h3>
            <p>
              Speak in one language, see it transcribed live, then get it translated and played back
              aloud. Built for quick face-to-face translation. Playback is available when the target
              language is English, and it's included in the {RATES.ttsCapture}-credit capture cost.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Chat Assistant</h3>
            <p>Create your assistant, upload CV, project and workflow files in Knowledge, and enable the documents it may use. Starter includes 50 private conversations per UTC calendar month; Creator includes 200. Pro has no extra private-chat conversation cap. Each successful new conversation uses 1 shared credit. Empty or failed chats do not use the allowance. Publishing website chat from Integration, Messenger, bookings and Chat API require Pro or an active trial. Ask private questions in Playground. Chat Assistant is text-only; Live Transcript, Live Coach and the translators still handle speech.</p>
            <p>Original knowledge file binaries are not retained; extracted text is saved in your account. Enable only information you may share in visitor replies. Disable a document to stop future retrieval for that assistant, or delete it from Knowledge to remove it across your assistants. Deleting an assistant leaves reusable library documents in your account, and deleting a source does not erase earlier saved replies. See the <Link to="/privacy" className="text-primary font-medium">Privacy Policy</Link> for storage and deletion details.</p>
            <p>TXT, Markdown, PDF and DOCX imports preserve complete text. Each reply searches the selected assistant's enabled documents. Chat costs 1 credit per conversation, charged on its first successful reply; an empty session is free. Saved conversations appear in Transcripts.</p>

            <h3 className="text-base font-bold text-on-surface pt-2">API &amp; webhooks</h3>
            <p>
              Send work to SoundInked from your own tools and get told automatically when it's done.
              Generate a key, read the endpoint reference and configure webhooks on the{' '}
              <Link to="/developer" className="text-primary font-medium">Integration</Link> page — it has
              live examples for every endpoint, the webhook payloads and a signature-verification snippet.
              Rate limits are {LIMITS.apiPerMinute.creator} requests a minute on {PLANS.creator.name} and{' '}
              {LIMITS.apiPerMinute.pro} on {PLANS.pro.name}. Chat Assistant endpoints are {PLANS.pro.name} only.
            </p>
          </Section>

          <Section id="connectors" title="Facebook Page messages">
            <p>
              Your assistant can answer people who message your Facebook Page —
              the same knowledge and the same rules as your website assistant.
              Set it up under <a href="/connectors" className="text-primary font-medium">Connectors</a>.
            </p>
            <p>
              <span className="font-semibold text-on-surface">You'll create your own
              free Facebook app.</span> That sounds heavier than it is, and it's the
              reason this works at all: Facebook only vets businesses that want to
              message Pages they don't own. You own both, so there's nothing to apply
              for and nothing to wait for. Budget about fifteen minutes.
            </p>
            <ol className="list-decimal pl-5 space-y-1.5">
              <li>
                Create a free app at{' '}
                <a href="https://developers.facebook.com/apps" target="_blank" rel="noreferrer"
                   className="text-primary font-medium">developers.facebook.com</a> —
                choose <strong>Other</strong>, then <strong>Business</strong> — and add
                the <strong>Messenger</strong> product to it.
              </li>
              <li>
                Copy its <strong>App ID</strong> and <strong>App Secret</strong> into
                Connectors and save. Both are under App Settings → Basic.
              </li>
              <li>
                We then show you a <strong>webhook URL</strong> and a{' '}
                <strong>Verify Token</strong>, both belonging only to you. You don't
                invent the token — copy it. Paste both into your app under
                Messenger → Webhooks, then subscribe to <strong>messages</strong> and{' '}
                <strong>messaging_postbacks</strong>.
              </li>
              <li>
                Press <strong>Test this webhook</strong> in Connectors before you leave.
                Facebook reports every setup problem with the same sentence — "the
                callback URL or verify token couldn't be validated" — whether the URL is
                unreachable, the token doesn't match, or something else entirely. Our
                test tells you which one it actually is.
              </li>
              <li>
                Generate a <strong>Page access token</strong> for your Page and paste
                that into Connectors too. You need to be an admin of the Page. Tick{' '}
                <strong>pages_read_engagement</strong> when you generate it — without
                that permission Facebook won't tell us your Page's name, and the
                Connectors card and your saved transcripts show the Page number
                instead. Add it later and the name fills itself in.
              </li>
            </ol>
            <p className="text-on-surface-variant">
              <span className="font-semibold text-on-surface">Do those in order.</span>{' '}
              The webhook URL doesn't exist until you've saved the app details, so
              starting in Facebook means coming back.
            </p>
            <h3 className="text-base font-bold text-on-surface pt-2">What it costs</h3>
            <p>
              <span className="font-semibold text-on-surface">1 credit per conversation,
              not per message.</span> A visitor can send twenty messages and it still
              costs one. You're charged on the first reply, so a message the assistant
              never answers is free.
            </p>
            <p>
              A conversation lasts as long as the thread stays active, and resets after
              24 hours of silence — so someone who writes again the next day starts a new
              one. It spends plan and add-on credits, never your daily free file
              allowance, which stays reserved for transcription. If those run out the
              assistant simply stops replying until you top up.
            </p>
            <p className="text-on-surface-variant">
              Two safety limits you can't currently change: 200 conversations per Page per
              day, and 50 messages within one conversation.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">While you're testing</h3>
            <p>
              A new Facebook app starts in <strong>Development</strong> mode, which means
              only people with a role on it can get a reply — message from the account
              that made the app, or add testers under App Roles. When you're happy, switch
              the app to <strong>Live</strong> and real customers get answered.
            </p>
            <h3 className="text-base font-bold text-on-surface pt-2">Keeping the conversations</h3>
            <p>
              Off by default. These are your customers' messages, so whether to keep them
              is your call — tick the box on the Page if you want each conversation saved
              to your Transcripts once it goes quiet, about fifteen minutes after the last
              message. Left off, nothing is kept beyond 24 hours.
            </p>
            <p>
              Saved conversations are labelled by speaker: your Page's name against the
              assistant's replies, and the visitor's own name where Facebook will tell us
              it. If someone goes quiet and then writes again, the second part is saved as
              its own transcript rather than being lost or repeating the first.
            </p>
            <h3 className="text-base font-bold text-on-surface pt-2">If it stops replying</h3>
            <p>
              Press <strong>Test this webhook</strong> first — it checks the whole path
              the way Facebook does and names the actual problem. Beyond that: if it
              worked before and stopped, it's almost always an expired Page token, so
              generate a new one and paste it in again. If it never replied at all, check
              that the webhook URL and Verify Token in Facebook match Connectors exactly,
              that both subscriptions are ticked, and that you still have credits.
            </p>
          </Section>

          <Section id="website" title="Website assistant & bookings">
            <p>
              Your Chat Assistant can sit on your own website as a chat box. Visitors type,
              it answers from your selected assistant's enabled knowledge, and they never need a
              SoundInked account. Set it up under{' '}
              <Link to="/developer" className="text-primary font-medium">Integration</Link> →
              Website assistant. It's {PLANS.pro.name}-only, and each conversation costs
              1 credit — charged on the first reply, so a chat box someone opens and
              ignores costs you nothing.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Getting it live</h3>
            <ol className="list-decimal pl-5 space-y-2">
              <li>Create it, then copy the one-line snippet and paste it into your site
                just before <code>&lt;/body&gt;</code>.</li>
              <li><span className="font-semibold text-on-surface">Add your website address
                to the allowed list.</span> Until you do, the assistant refuses every
                request. That's deliberate — it's what stops someone else pasting your
                snippet on their site and spending your credits.</li>
              <li>Set a daily limit you're comfortable paying for. When it's reached the
                chat box stays up and says it's unavailable rather than quietly billing on.</li>
            </ol>
            <p>
              Conversations are <span className="font-semibold text-on-surface">not saved by
              default</span> and the widget tells visitors so. Turn on "Save conversations"
              and they appear in your Transcripts, tagged <em>Website</em> so they're easy to
              tell apart from your own in-app chats. Your visitors' messages are your
              responsibility, so check what your country requires you to disclose first.
            </p>
            <p>
              The website assistant uses <span className="font-semibold text-on-surface">text
              chat</span>. Visitors type a message; it answers using the selected profile and
              enabled knowledge sources. They do not need a SoundInked account, and the chat box
              does not request microphone access.
            </p>
            <p>
              Test the published assistant on an allowed website. If it cannot answer a question,
              check the selected profile and enabled sources in Chat Assistant → Knowledge. If it
              cannot load, check the embed snippet, allowed website origin and daily conversation
              limit. Conversational Voice AI has been retired; the transcription and translation
              tools still support speech.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Letting it book appointments</h3>
            <p>
              Under <Link to="/connectors" className="font-medium text-primary">Connectors → Actions</Link> you can connect a calendar, and the
              assistant will check whether a time is genuinely free before it offers or books
              it. Two ways in:
            </p>
            <ul className="list-disc pl-5 space-y-2">
              <li>
                <span className="font-semibold text-on-surface">Cal.com</span> — paste your API
                key, then <span className="font-semibold text-on-surface">pick your appointment
                type from the list</span>. Easiest option: Cal.com already knows your opening
                hours, appointment lengths and buffers, so the assistant only ever offers times
                that are really bookable. It syncs to Google and Outlook for you.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Your own workflow</span> — point
                us at an n8n, Make or Zapier webhook you control. We send the request, your
                workflow answers, and the assistant reads that answer back. Use this if you've
                already automated your calendar or CRM.
              </li>
            </ul>
            <p>
              Either way, hit <span className="font-semibold text-on-surface">Send a test
              call</span> after connecting. It fires a real availability check and shows you
              exactly what came back, failures included — much easier than working out what
              went wrong from inside a live conversation.
            </p>
            <p>
              Connecting a calendar makes its booking tools available to the assistant. Keep
              your instructions consistent with the actions you allow, and review any required
              confirmation before booking, moving or cancelling an appointment. Treat an action
              as completed only when the connected service confirms success.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Four things that catch people out</h3>
            <ul className="list-disc pl-5 space-y-2">
              <li>
                <span className="font-semibold text-on-surface">Don't tell it that it can't
                book.</span> By far the most common reason booking "doesn't work". A line like
                <em> "never take the booking yourself"</em> or <em>"you cannot access the
                diary"</em> in your Instructions or Guardrails is obeyed exactly, and the
                assistant will politely take a message forever while your calendar sits there
                connected and healthy. If you wrote your profile before connecting a calendar,
                re-read it for that sort of sentence.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Pick the appointment type from
                the list, don't type a number.</span> Cal.com shows several IDs that look
                identical. The one in <code>/availability/…</code> is your <em>working hours</em>
                schedule, not an appointment type, and booking against it fails every time with
                nothing to explain why. Choosing from the list makes that impossible. If you
                delete an appointment type and make a new one, Cal.com issues a new ID — come
                back and pick it again.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Check where the appointment
                happens.</span> Cal.com makes every new appointment type a{' '}
                <em>video call</em>, and it never mentions it. If people are coming to you,
                the confirmation email will arrive with a meeting link instead of your
                address — which is the first your customer hears of it. Fix it in Cal.com
                under the appointment type's Location, and pick In Person. The list here
                shows what each one is set to.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Check the timezone we picked
                up.</span> "Tomorrow at 2" has to mean 2pm somewhere, and the somewhere we use is
                the timezone on your <em>Cal.com availability schedule</em> — read automatically
                when you connect, and shown on your Profile page. We follow Cal.com rather than
                asking you twice, because Cal.com is what actually books the appointment and
                emails your customer, so the two can never drift apart.
                <br />
                It is worth a look, because the zone on that schedule is not always the one you
                expect and is easy to leave at a default. If it says something other than where
                you take appointments, a customer asking for 2pm gets booked at 2pm{' '}
                <em>there</em>. That is a real choice some businesses make deliberately — book in
                head-office time, or in the timezone most of your customers are in — so we do not
                override it. Just make it a decision rather than an accident: change it on the
                schedule in Cal.com and reconnect, and this follows.
                <br />
                With no calendar connected there is nothing to read, so you set it yourself on
                your Profile page.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Keep your written hours and your
                calendar in agreement.</span> If your profile says you're open Saturday and
                Cal.com doesn't, the assistant will offer Saturdays it can never book. Cal.com
                decides what is actually bookable; your profile only decides what it says.
              </li>
            </ul>

            <h3 className="text-base font-bold text-on-surface pt-2">What it asks for before booking</h3>
            <p>
              A name plus <span className="font-semibold text-on-surface">either an email or a
              phone number</span> is always required, and that one isn't optional — without a
              contact detail the booking can never be found again, so nobody could move or
              cancel it later. Anything else you tick is yours to choose.
            </p>
            <p>
              One exception: asking for notes never blocks a booking. "Nothing to add" is a real
              answer, so the assistant asks once and books either way.
            </p>
            <p>
              If someone gives an email that can't receive mail — a typo, or a placeholder like
              <code> test@test.com</code> — the appointment is still made against their phone
              number, and the assistant tells them plainly that no confirmation email is coming
              and offers to take a working address. If they gave no phone either, it asks again
              rather than booking someone you'd have no way to reach.
            </p>
            <p>
              Changing any of this later doesn't mean reconnecting: use{' '}
              <span className="font-semibold text-on-surface">Edit settings</span> on the
              connection and your key stays where it is.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">If you use your own workflow</h3>
            <p>
              Reply with a <span className="font-semibold text-on-surface">sentence, not
              data</span>. This is the single thing that decides whether the assistant sounds
              competent. <code>BUSY — 2 PM is taken. Nearest free: 3 PM, 4:30 PM</code> lets it
              offer alternatives and keep the booking alive. <code>{'{"available": false}'}</code>
              is technically accepted but gives it nothing to say, and the conversation stalls.
            </p>
            <p>
              A calendar tells you whether something is already booked — it does not know you're
              closed on Sundays, or that you need two hours' notice. If you're wiring up your own
              workflow, those rules are yours to add. Cal.com handles them for you.
            </p>
            <p>
              Two things that catch people out with n8n: set the Webhook node's response mode to
              "Using Respond to Webhook node", or it replies instantly with its own
              acknowledgement and your sentence never reaches us. And switch on
              "Single Events" on the Google Calendar node, or repeating events won't show up and
              the assistant will book straight over them.
            </p>
            <p>
              Your workflow has six seconds to answer. Someone is waiting in real time, so a slow
              reply becomes "I couldn't check just now" rather than a frozen chat — keep the
              branch quick and don't send email inside it.
            </p>
          </Section>

          <Section id="results" title="Getting better results">
            <ul className="list-disc pl-5 space-y-2">
              <li>
                <span className="font-semibold text-on-surface">Audio quality matters more than anything else.</span>{' '}
                A close microphone in a quiet room beats everything. A phone on the table in a group is the
                hardest case.
              </li>
              <li>
                <span className="font-semibold text-on-surface">One speaker per microphone</span> where you
                can — overlapping voices are the usual reason a line comes out garbled.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Set the language before a live session</span>{' '}
                rather than letting it guess mid-sentence.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Fill the assistant's knowledge base properly.</span>{' '}
                Three lines gives generic advice; real numbers, names and objections give usable advice.
              </li>
              <li>
                <span className="font-semibold text-on-surface">Split very long recordings.</span> A 3-hour
                file works, but a mistake costs the whole job.
              </li>
            </ul>
          </Section>

          <Section id="account" title="Your account">
            <h3 className="text-base font-bold text-on-surface">Seeing what you've used</h3>
            <p>
              <Link to="/profile" className="text-primary font-medium">Profile</Link> shows your plan, your
              balance broken down by credit type, and your payment history.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Changing or cancelling</h3>
            <p>
              Use Change plan on your Profile. Upgrades apply immediately with the new plan's full credit
              allowance. If you cancel, you keep your plan and its credits until the end of the period
              you've already paid for — then the account moves to Free. Your plan credits end, but{' '}
              <span className="font-semibold text-on-surface">any add-on credits you bought stay yours</span>,
              and your transcripts and profiles are untouched. We'll email you when it happens.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Signing in</h3>
            <p>
              You can sign in with an email and password or with Google. If you signed up with email, you
              can link Google later from your Profile so either method works.
            </p>

            <h3 className="text-base font-bold text-on-surface pt-2">Recording other people</h3>
            <p>
              You're responsible for having the right to record and transcribe a conversation. Laws differ
              by country and some require everyone's consent — see the{' '}
              <Link to="/legal/recording-consent" className="text-primary font-medium">recording consent guide</Link>.
              {' '}The live-session checkbox acknowledges your responsibilities; it does not collect consent from the other participants. Text chat does not record speech, but uploaded documents and visitor messages still require appropriate privacy notices and permission to use the data.
            </p>
          </Section>

          <Section id="trouble" title="If something goes wrong">
            <dl className="space-y-4">
              {[
                ['"Not enough credits"', `Check the breakdown on your Profile. The most common cause is holding only daily free credits, which work on file and link transcription but nothing else. Subscribers can buy an add-on pack for an instant top-up.`],
                ['A feature shows a padlock', `It isn't on your plan. The screen names the plan that includes it. If you're mid-trial and still see a lock, your ${TRIAL.days} days have finished.`],
                ['The transcript has the wrong words', 'Almost always audio quality — distance from the microphone, background noise, or people talking over each other. Names, acronyms and technical terms suffer first.'],
                ['A live session stopped on its own', `Sessions end at ${LIMITS.liveMaxHours} hours, and they also end if you run out of credits mid-session. Whatever was captured is saved.`],
                ['My daily credits haven\'t come back', `They refresh at ${RESET}, not at midnight in your timezone.`],
                ['My Studio AI cards ran out', `The daily allowance resets at ${RESET}. Until then you can keep generating cards for ${RATES.cardOverflow} credit each.`],
                ['A job failed', 'Nothing is charged for a failed transcription. Check the file opens and plays normally, then try again.'],
                ['My assistant says it can\'t book, or offers to take a message instead', 'Check your profile first — a line like "never take the booking yourself" or "you cannot access the diary" is obeyed exactly, even with a healthy calendar connected. If your profile is clear, use Send a test call on the connection: it shows the real reason. The usual one is an appointment type that no longer exists, which happens when you delete and recreate it in Cal.com, or when the number came from a page other than the appointment type itself.'],
                ['It offers times I\'m not open, or books an hour out', 'Your calendar decides what is bookable, your profile only decides what it says — if they disagree you get times that can never be booked. A whole-hours difference is almost always the timezone on your Cal.com availability schedule: that is the one we read and the one Cal.com books against, and it is easy to leave sitting on a default that is not where you actually work. Your Profile page shows which zone is in use. Change it on the schedule in Cal.com, reconnect, and both sides move together.'],
                ['My assistant replied in another language', 'It should not — replies are always in English, whatever language your profile is written in. Names, greetings and dish names can stay as they are. If you see a whole reply in another language, that is a bug worth reporting.'],
              ].map(([q, a]) => (
                <div key={q}>
                  <dt className="font-semibold text-on-surface">{q}</dt>
                  <dd className="mt-1">{a}</dd>
                </div>
              ))}
            </dl>
            <p>
              Anything else — use <span className="font-semibold text-on-surface">Feedback</span> at
              the bottom of this page, or <Link to="/contact" className="font-semibold text-primary">Contact</Link>.
              Include the tool, the error message and roughly when it happened. Avoid sending private
              CV or customer content unless support asks for it.
            </p>
          </Section>

          <Section id="limits" title="Limits at a glance">
            <Table
              head={['Thing', 'Limit']}
              rows={[
                ['Upload size', `${LIMITS.webUploadGB} GB in the app · ${LIMITS.apiUploadMB} MB via the API`],
                ['Knowledge file', `${LIMITS.knowledgeLibrary.fileMB} MB · TXT, MD, text-based PDF or DOCX`],
                ['Knowledge batch', `${LIMITS.knowledgeLibrary.batchFiles} files · ${LIMITS.knowledgeLibrary.batchMB} MB total`],
                ['Knowledge account storage', `${LIMITS.knowledgeLibrary.documents.toLocaleString()} documents · ${LIMITS.knowledgeLibrary.accountMB} MB of extracted text`],
                ['Live session length', `${LIMITS.liveMaxHours} hours`],
                ['Daily free credits', `${FREE_TIER.dailyCredits}, reset ${RESET} (file & link only)`],
                ['Studio AI cards', `Daily by plan, reset ${RESET}`],
                [`AI Assistant on ${PLANS.starter.name}`, `${LIMITS.starterCoachPreviews} live sessions per week`],
                ['Assistant knowledge section', `${LIMITS.knowledgeChars.toLocaleString()} characters`],
                ['CV upload', `${LIMITS.cvMaxMB} MB, .pdf or .docx`],
                [
                  'Jobs at once',
                  `${FREE_TIER.concurrent} / ${tiers.map((t) => t.concurrent).join(' / ')} by plan`,
                ],
                [
                  'API rate limit',
                  `${LIMITS.apiPerMinute.creator}/min (${PLANS.creator.name}) · ${LIMITS.apiPerMinute.pro}/min (${PLANS.pro.name})`,
                ],
                ['Export', 'Copy to clipboard, or download as a .txt file'],
              ]}
            />
          </Section>

          <p className="pt-4 border-t border-outline/30 text-sm">
            Looking for pricing? See <Link to="/pricing" className="text-primary font-medium">Plans &amp; pricing</Link>.
            Building an integration? See <Link to="/developer" className="text-primary font-medium">Integration</Link>.
          </p>
        </div>
      </div>
    </div>
  );
}
