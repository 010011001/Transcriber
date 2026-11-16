# Help centre and video walkthroughs

Updated 2026-11-16 for text-only Chat Assistant and the Knowledge Library.

## What changed

The Help & Guides page now leads with a large, single video player and an immediate
selector for every walkthrough. CV, project-import and transcription shortcuts
deep-link to their guide. Written topics remain available through the contents
list and a shortcut near the page heading. Mobile users no longer need to scroll
past the full topic list before finding a video.

Seven current-interface walkthroughs replace the August clips:

1. Add project files and workflows.
2. Upload your CV and add projects.
3. Publish a website chat assistant.
4. Transcribe a file or YouTube link.
5. Summarize a transcript with Studio AI.
6. Use Live Transcript and Live Coach.
7. Translate a short spoken message.

Each is about a minute long, with narrated steps, English WebVTT captions,
clickable chapter positions, playback-speed selection, full-screen controls,
downloadable video/captions/text and an expandable written walkthrough. A video
error leaves instructions available with a retry control. One player uses
`preload="none"`; the browser does not fetch all the movies on page load.
Search covers titles, descriptions and instructions, with category filters.
Selected-guide links survive reload and support direct sharing.

Written guidance distinguishes CV profile extraction from the reusable document
library, explains folder/batch uploads and ready/enabled states, covers scanned
PDFs and source-retrieval troubleshooting, and explains reuse/deletion and visitor
disclosure. Knowledge limits are mirrored in `frontend/src/lib/plans.ts` for help
copy. The obsolete website voice-mode selection/fallback instructions were
removed. Speech transcription, Live Coach and translators remain documented.

## How the videos were made

The recordings show the actual React interface with a synthetic owner, CV,
projects, transcript and visitor conversation. An isolated browser intercepts
all service requests and rewrites asset requests to a local frontend server.
Chromium uses a fake microphone. No production/customer account is accessed and
no real transcript, booking, billing or outgoing workflow request is created.

The videos explicitly identify example data and simulated responses; their
processing transitions do not represent latency benchmarks. Authored narration
alone uses the app's existing Groq Orpheus TTS, cached by text and voice. Current
LLM/provider settings are unchanged. The renderer shows the actual interactions,
then holds each resulting frame while narration finishes.

Source scripts and reproduction instructions:
[scripts/help_guides/README.md](../scripts/help_guides/README.md).
`catalog.json` owns scripts; `capture.mjs` owns the verified interaction recipes;
`fixture.mjs` owns synthetic responses. Native FFmpeg encodes H.264/yuv420p at
1440×900 with normalized mono AAC at 48 kHz and a front-loaded MP4 index. The
renderer fully decodes every finished file. Metadata, durations, posters,
captions and written downloads are generated together. Caption timing within
each spoken scene is approximated by sentence word count.

Finished assets use versioned `*-20261116` URLs to avoid mixing cached old videos
and new captions. The obsolete voice movie and prior storyboard generator were
removed from the maintained source. Prior assets and the old index were copied
to a private external-volume rollback directory before replacement; Git history
also retains the previous source.

## Verification

- All 35 UI interaction scenes passed rehearsal against the example workspace.
- All seven MP4s passed complete native decoding.
- 27 browser checks passed: seven new help checks plus existing chat, knowledge,
  CV, tier and public-legal-route checks.
- The final layout/selector refinement is checked again by the seven help tests.
- The production frontend build passed. The existing bundle-size advisory remains.
- A full TypeScript check still reports existing unrelated errors in auth, home,
  transcription and other components; it reported none in the changed help,
  guide player or plans files. The repository ESLint configuration does not
  currently select these TS/TSX files, so its ignored-file warnings are not
  described as a successful lint check.

The frontend was deployed by copying the complete versioned media/assets before
atomically replacing the index, keeping earlier hashed bundles for open browsers.
The four previous non-voice direct movie/poster paths now serve the corresponding
updated guides; the obsolete Voice AI movie/poster were removed from public
static storage. No backend restart, account-setting change or schema migration
was required. Existing backend health remains healthy.

All seven help browser checks passed against `https://soundinked.com`, including
real playback and loaded caption cues for all seven MP4s, deep links, downloads,
chapter seeking, playback speed, search/category controls, error fallback and
mobile knowledge/CV instructions. The final seven local help checks also passed
after the layout/selector refinement. Native checks confirmed `moov` precedes
`mdat` in every movie, and all manifest assets/chapter bounds are valid.
