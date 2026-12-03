/**
 * Content for the /for/* audience landing pages.
 *
 * WHY THIS IS DATA AND NOT FOUR COMPONENTS. Every fact below is rendered on the
 * page AND emitted as schema.org JSON-LD by seo.ts. Google requires FAQPage
 * markup to match Q&A text a visitor can actually see; two hand-maintained
 * copies would drift on the first edit and turn valid markup into a structured
 * -data violation. One source, both consumers.
 *
 * ACCURACY RULES FOR ANYONE EDITING THIS FILE.
 *   - Numbers belong in lib/plans.ts. Import them, never retype them here.
 *   - Claim only what ships today. Export is plain text ONLY — there is no
 *     SRT/VTT export (the .vtt code in services/downloader.py is yt-dlp
 *     READING YouTube captions on the way in, not writing subtitles on the way
 *     out). Speaker labelling is an AI card that infers speakers from the
 *     transcript; it is not acoustic diarization. A wrong claim here is a
 *     refund request later.
 */
import { UPLOAD } from '../lib/plans';

export interface UseCaseFaq {
  q: string;
  a: string;
}

export interface UseCaseSampleCard {
  title: string;
  items: string[];
}

export interface UseCase {
  /** URL is `/for/${slug}`. */
  slug: string;
  eyebrow: string;
  /** The <h1>. Written around the search someone actually types. */
  heading: string;
  intro: string;
  /** Audience-specific, not a repeat of the homepage feature list. */
  benefits: { title: string; body: string }[];
  sample: {
    filename: string;
    transcript: string[];
    cards: UseCaseSampleCard[];
  };
  steps: string[];
  faqs: UseCaseFaq[];
  /** Head metadata. Kept beside the copy so they're edited together. */
  metaTitle: string;
  metaDescription: string;
  /** Label used in the footer and in BreadcrumbList. */
  navLabel: string;
}

export const USE_CASES: UseCase[] = [
  {
    slug: 'podcasters',
    navLabel: 'For podcasters',
    eyebrow: 'For podcasters',
    heading: 'Podcast transcription that writes the show notes too',
    intro:
      'Publishing an episode is only half the work. The transcript, the episode summary, the pull-quotes for social — that is another hour per episode, every episode, and it is the part that quietly gets skipped. Upload the audio and get all of it back at once.',
    benefits: [
      {
        title: 'Show notes without the second pass',
        body:
          'The transcript arrives with an episode summary and the key concepts already pulled out, so the description you paste into your host is written before you have opened the tab.',
      },
      {
        title: 'A searchable archive of everything you have said',
        body:
          'Every episode becomes text you can search. Finding the episode where you covered a topic stops being a scrubbing exercise through forty hours of audio.',
      },
      {
        title: 'Guest episodes get attributed',
        body:
          'Run the speaker identification card and the AI works out who said what from the conversation itself, which is what makes a two-person episode readable as a transcript.',
      },
    ],
    sample: {
      filename: 'business-podcast-ep12.mp3',
      transcript: [
        "If you've ever wanted to start a software business and if you thought vibe coding made it easy, it just got a whole lot easier. Because for the last 20 years, if you wanted to build real wealth in tech, there was one thing that everyone chased — SaaS, software as a service.",
        "You build something once and people pay you every single month to use it. It's recurring revenue and it scales infinitely if you do it right.",
      ],
      cards: [
        {
          title: 'Executive summary',
          items: [
            'SaaS generates recurring, scalable revenue',
            'Companies sell for 10-50x annual revenue',
            'Vibe coding has dramatically lowered the barrier',
          ],
        },
        {
          title: 'Key concepts',
          items: ['Recurring revenue', 'Scalable SaaS model', 'Low barrier to entry'],
        },
      ],
    },
    steps: [
      'Upload the episode audio, or paste a link if it is already online.',
      'The transcript comes back, and the AI cards generate from it — summary, key concepts, and a clean read-through version.',
      'Copy the summary into your show notes and download the transcript as text for your site.',
    ],
    faqs: [
      {
        q: 'How long can a podcast episode be?',
        a: `Files up to ${UPLOAD.label}, which comfortably covers a long-form episode at normal podcast bitrates. Long episodes are processed in the background, so you can close the tab and come back to it.`,
      },
      {
        q: 'Can it tell my guest and me apart?',
        a: 'Yes, through the speaker identification card. It reads the conversation and attributes lines to each speaker based on context and turn-taking rather than voice fingerprinting, so it works well on a clean two-person interview.',
      },
      {
        q: 'Can I transcribe an episode that is already published online?',
        a: 'Paste the URL instead of uploading. If the audio or video is reachable at a public link, it can be pulled in and transcribed the same way as an upload.',
      },
      {
        q: 'What format do I get the transcript in?',
        a: 'Plain text, which you can download and paste anywhere. The AI-generated cards — summary, key concepts and the rest — can be copied out individually.',
      },
    ],
    metaTitle: 'Podcast transcription and show notes — SoundInked',
    metaDescription:
      'Transcribe podcast episodes and get the episode summary, key concepts and a searchable transcript back in one pass. Upload a file or paste a link.',
  },

  {
    slug: 'meetings',
    navLabel: 'For meetings',
    eyebrow: 'For teams',
    heading: 'Meeting transcription that ends with action items, not a wall of text',
    intro:
      'Nobody rereads a meeting transcript. What people need afterwards is the three things that were decided and the four things somebody now owns. Record the call, and get the decisions and the action items pulled out automatically.',
    benefits: [
      {
        title: 'Action items, extracted not summarised',
        body:
          'The output separates what was decided from what somebody has to do next, so the follow-up message writes itself instead of requiring you to reread forty minutes of discussion.',
      },
      {
        title: 'Transcribe the meeting as it happens',
        body:
          'Live transcription captures the conversation in real time, so the notes exist the moment the call ends rather than after a processing wait.',
      },
      {
        title: 'A record for whoever missed it',
        body:
          'The person who could not attend gets the summary and the action list instead of a vague verbal recap two days later.',
      },
    ],
    sample: {
      filename: 'team-standup-apr22.mp4',
      transcript: [
        "Alright let's get started. Quick updates from everyone — keep it short. We've got the product demo at two so we need to be out of here by nine thirty.",
        "Engineering, what's the status on the auth fix? We had three support tickets come in overnight and the client is watching closely on this one.",
        'Yeah so we identified the root cause last night. It’s a token expiry edge case. Fix is ready, just needs a code review before we push to staging.',
      ],
      cards: [
        {
          title: 'Executive summary',
          items: [
            'Auth fix identified — token expiry edge case',
            'Awaiting code review before staging push',
            'Product demo at 2pm — standup kept short',
          ],
        },
        {
          title: 'Action items',
          items: [
            'Review auth fix PR before noon',
            'Prepare for 2pm product demo',
            'Close 3 overnight support tickets',
          ],
        },
      ],
    },
    steps: [
      'Start a live session to capture the meeting as it happens, or upload the recording afterwards.',
      'The transcript is generated, then the AI pulls out the summary and the action items as separate cards.',
      'Send the action items to the team and keep the transcript as the record of what was actually said.',
    ],
    faqs: [
      {
        q: 'Can it transcribe a meeting live, while it is happening?',
        a: 'Yes. Live transcription streams the text as people speak, and the session is saved to your transcript library at the end so you can generate the summary and action items from it.',
      },
      {
        q: 'Does it join Zoom or Google Meet as a bot?',
        a: 'No. It captures audio from your machine — your microphone and your system audio — rather than joining the call as a separate participant. Nothing appears in the meeting as an extra attendee.',
      },
      {
        q: 'What about a recording we already have?',
        a: `Upload it directly. Video files work as well as audio, up to ${UPLOAD.label}, so a screen recording of the call is fine.`,
      },
      {
        q: 'Do the action items name who owns each one?',
        a: 'Where the meeting made it explicit, yes — the extraction follows what was actually said. If nobody named an owner out loud, the item comes back unassigned rather than the AI inventing an owner.',
      },
    ],
    metaTitle: 'Meeting transcription with action items — SoundInked',
    metaDescription:
      'Transcribe team meetings live or from a recording, and get the decisions and action items extracted automatically. No meeting bot joins your call.',
  },

  {
    slug: 'students',
    navLabel: 'For students',
    eyebrow: 'For students',
    heading: 'Lecture transcription that turns a recording into study notes',
    intro:
      'Trying to write notes and follow the argument at the same time means doing both badly. Record the lecture, and get back a transcript you can search plus the key concepts pulled out — so you can actually listen during the hour you are in the room.',
    benefits: [
      {
        title: 'Listen now, read later',
        body:
          'The full transcript means you can pay attention during the lecture instead of transcribing it by hand and missing the explanation while you write.',
      },
      {
        title: 'Key concepts separated from the digressions',
        body:
          'A ninety-minute lecture contains maybe eight ideas. The summary card pulls those out, which is what you actually revise from.',
      },
      {
        title: 'Lectures in a second language',
        body:
          'Translate a transcript into English to review an unfamiliar term alongside the original lecture.',
      },
    ],
    sample: {
      filename: 'intro-to-ml-lecture3.mp3',
      transcript: [
        "So last week we covered supervised learning and the basic intuition behind gradient descent. Today we're going to go deeper into how neural networks actually learn — specifically backpropagation.",
        'The key idea is this: we want to know how much each weight in the network contributed to the final error. And we do that by working backwards from the output layer, applying the chain rule at each step.',
      ],
      cards: [
        {
          title: 'Executive summary',
          items: [
            'Lecture covers backpropagation in neural networks',
            'Chain rule used to attribute error to each weight',
            'Builds on supervised learning & gradient descent',
          ],
        },
        {
          title: 'Key concepts',
          items: ['Backpropagation', 'Chain rule', 'Weight error attribution'],
        },
      ],
    },
    steps: [
      'Record the lecture live, or upload the recording your department published afterwards.',
      'Read back the transcript with the key concepts already pulled out into a summary card.',
      'Ask questions against the transcript when something in your notes does not make sense.',
    ],
    faqs: [
      {
        q: 'Is there a free option for students?',
        a: 'Yes. The free tier gives you 20 credits every day, which is about an hour of file transcription daily, and it resets each day without a card on file.',
      },
      {
        q: 'Can I record the lecture directly rather than uploading a file?',
        a: 'Yes — live transcription captures from your microphone and shows the text as the lecturer speaks, then saves the session to your library when you stop.',
      },
      {
        q: 'Does it work for lectures that are not in English?',
        a: 'Yes. Live transcription supports Spanish, French, German, Italian and Portuguese as well as English. You can translate a saved transcript into English afterwards.',
      },
      {
        q: 'Am I allowed to record my lectures?',
        a: 'That depends on your institution and your local law, and it is your responsibility to check before recording. Many universities require the lecturer’s permission. Our recording consent guide covers what to consider.',
      },
    ],
    metaTitle: 'Lecture transcription and study notes — SoundInked',
    metaDescription:
      'Transcribe a lecture recording or capture a class live. Search the transcript, review key concepts, and turn the lecture into study notes with AI summaries.',
  },

  {
    slug: 'interviews',
    navLabel: 'For interviews',
    eyebrow: 'For journalists & researchers',
    heading: 'Interview transcription you can quote from with confidence',
    intro:
      'The value of an interview is in the exact words, and getting those out of an hour of audio by hand takes most of a morning. Transcribe the recording, get the speakers attributed, and search the text for the line you half-remember.',
    benefits: [
      {
        title: 'Quote from the text, not from memory',
        body:
          'A searchable transcript means the sentence you remember hearing can be found and quoted exactly, which is the difference between a usable quote and a paraphrase.',
      },
      {
        title: 'Who said what, attributed',
        body:
          'The speaker identification card works through the conversation and attributes lines to interviewer and subject, so the transcript reads as a dialogue.',
      },
      {
        title: 'Ask the transcript questions',
        body:
          'Rather than rereading the whole thing, ask what the subject said about a specific topic and get the relevant passage back.',
      },
    ],
    sample: {
      filename: 'founder-interview-sara.mp3',
      transcript: [
        'So tell me about the moment you decided to go full-time on the startup. What was the tipping point?',
        'Honestly it was when we hit a thousand users without any marketing. I was still at my day job, responding to support emails at midnight, and I realised — if this is growing on its own, I need to give it my full attention or I’ll always wonder what could have been.',
      ],
      cards: [
        {
          title: 'Executive summary',
          items: [
            'Tipping point: 1,000 organic users with no marketing',
            'Was working a day job while supporting users at night',
            'Decided growth on its own merit justified going full-time',
          ],
        },
        {
          title: 'Speakers identified',
          items: ['Interviewer — opening question on the decision point', 'Sara — the tipping-point answer'],
        },
      ],
    },
    steps: [
      'Upload the interview recording, or capture it live as you conduct it.',
      'Generate the speaker identification card so the transcript reads as an attributed dialogue.',
      'Search the transcript for the passage you need, or ask it directly what was said about a topic.',
    ],
    faqs: [
      {
        q: 'How accurate is the attribution between speakers?',
        a: 'The speaker card infers speakers from the flow of conversation rather than from voice fingerprinting, so it is strong on a clear two-person interview with distinct turn-taking. Verify attribution before publishing a direct quote.',
      },
      {
        q: 'Can I transcribe an interview in another language?',
        a: 'Yes. For live interviews, choose English, Spanish, French, German, Italian or Portuguese. You can translate a saved transcript into English and keep the original text.',
      },
      {
        q: 'Do I need consent to record an interview?',
        a: 'Recording law varies by country and by state, and some jurisdictions require every participant to agree. It is your responsibility to get consent before recording — our recording consent guide explains what to check.',
      },
      {
        q: 'What happens to my recordings afterwards?',
        a: 'Transcripts and recordings stay in your account and you can delete them at any time. The privacy policy sets out exactly what is stored and for how long.',
      },
    ],
    metaTitle: 'Interview transcription with speaker labels — SoundInked',
    metaDescription:
      'Transcribe an interview recording or capture it live. Generate suggested speaker labels, search for quotes, and download the interview transcript as text.',
  },
];

export const USE_CASE_BY_SLUG: Record<string, UseCase> = Object.fromEntries(
  USE_CASES.map((u) => [u.slug, u]),
);
