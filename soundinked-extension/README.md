# SoundInked Live Transcript — Browser Extension

A small browser extension that shows a floating live-transcript panel on
**any tab** while you're transcribing on `soundinked.com`.

When you hit **Start** on the Live Transcription page, the SoundInked web
app posts a one-time message to the extension. The extension's background
worker opens a WebSocket to the live-transcription backend, and forwards
every transcript event to a Shadow-DOM panel injected on every open tab.

## How it fits together

```
┌──────────────────────────┐         postMessage        ┌────────────────────────┐
│  soundinked.com page     │  ────────────────────────► │  content script        │
│  (LiveTranscription.tsx) │  { type: SESSION_START,    │  (every tab)           │
│                          │    token }                 │                        │
└──────────────────────────┘                            └─────────┬──────────────┘
                                                                 │ runtime.sendMessage
                                                                 ▼
                                                       ┌────────────────────────┐
                                                       │  background worker     │
                                                       │  - owns WebSocket       │
                                                       │  - stores token in     │
                                                       │    chrome.storage.     │
                                                       │    session only        │
                                                       └─────────┬──────────────┘
                                                                 │ tabs.sendMessage (all)
                                                                 ▼
                                                       ┌────────────────────────┐
                                                       │  content scripts       │
                                                       │  render Shadow-DOM     │
                                                       │  panel                 │
                                                       └────────────────────────┘
```

### Why the WebSocket is in the background

If the socket lived in the content script, it would die the moment the
user navigated away from `soundinked.com`. The whole point of the panel
is to follow them around. The background worker survives navigation and
fans out events to every tab.

### Why Shadow DOM

The panel must work on **any** page, including ones with aggressive CSS
that would otherwise leak into our panel (or vice-versa). All panel
markup and styles live inside a closed-ish `ShadowRoot`, which the host
page cannot reach. The visual styles in `src/panel.css` are also inlined
into a `<style>` inside the shadow root in `content.js`, so the panel
works on pages with strict CSP that block external stylesheets.

### Why `chrome.storage.session`

The auth token must not outlive the browser. `chrome.storage.session` is
wiped by the browser on shutdown, which is the right semantics for a
short-lived access token. We never write to `localStorage` from the
extension; we never persist the token to disk.

## File layout

```
soundinked-extension/
├── src/
│   ├── background.js      Service worker / background script
│   ├── content.js         Content script (Shadow DOM panel + postMessage bridge)
│   ├── panel.css          Panel styles (also inlined into the Shadow DOM)
│   └── icons/
│       ├── 16.png         Placeholder brand icons
│       ├── 48.png
│       └── 128.png
├── manifests/
│   ├── manifest.v3.json   Chromium (Chrome / Edge / Brave / Opera)
│   └── manifest.v2.json   Firefox
├── build.js               Zero-dep builder → dist/{chromium,firefox}/
├── package.json           (none — pure node stdlib)
└── README.md              This file
```

## Build

```bash
cd soundinked-extension
node build.js
```

This produces:

- `dist/chromium/` — load as an unpacked extension in Chrome
- `dist/firefox/` — load as a temporary add-on in Firefox

No `npm install`. No bundler. Source is hand-written modern JS.

## Local test — Chrome / Edge / Brave / Opera (MV3)

1. `node build.js`
2. Open `chrome://extensions` (or `edge://extensions`, etc.)
3. Toggle **Developer mode** on (top right)
4. Click **Load unpacked** → select `dist/chromium/`
5. You should see "SoundInked Live Transcript" in the list. Note the ID.
6. Open a new tab and navigate to `https://soundinked.com`
7. Open a second tab to any other site (e.g. `https://example.com`)
8. Log into SoundInked, start a live transcription session
9. Within ~1s, the floating panel should appear on **both** tabs
10. Speak — final segments appear in white, interim in italic muted
11. The MM:SS timer in the panel header advances once per second
12. Click the **Stop** button on the panel — session ends in the app too
13. Try **dragging** the panel by its header, and the **minimize** button

## Local test — Firefox (MV2)

1. `node build.js`
2. Open `about:debugging#/runtime/this-firefox`
3. Click **Load Temporary Add-on…** → select `dist/firefox/manifest.json`
4. Same flow as Chrome from step 6 onward

Temporary add-ons are removed when Firefox restarts. To install
permanently, the MV2 build would need to be signed via
[addons.mozilla.org](https://addons.mozilla.org/) (AMO). The MV3 build
is the long-term path for Firefox too — Firefox 109+ supports MV3.

## Detection banner

The web app checks for `window.__soundinkedExtension` once per page load.
If it's missing after 1 second, a dismissible banner appears:

> "See your transcript on any tab — Install the SoundInked extension"

Dismissal is stored in `localStorage` under
`soundinked_ext_banner_dismissed`. The banner never reappears after
dismissal.

## Message vocabulary

| Direction            | Type                          | Payload                                    |
| -------------------- | ----------------------------- | ------------------------------------------ |
| app → content        | `window.postMessage`          | `{ source: "soundinked-app", type, token }` |
| content → background | `chrome.runtime.sendMessage`  | `{ type: "SOUNDINKED_SESSION_START", token }` |
| content → background | `chrome.runtime.sendMessage`  | `{ type: "SOUNDINKED_SESSION_STOP" }`        |
| background → content | `chrome.tabs.sendMessage`     | `{ type: "SOUNDINKED_WS_MESSAGE", payload }` |
| background → content | `chrome.tabs.sendMessage`     | `{ type: "SOUNDINKED_SESSION_END", reason }` |

The `payload` of `SOUNDINKED_WS_MESSAGE` mirrors the WebSocket protocol
already implemented in `frontend/src/hooks/useLiveTranscription.ts`:

- `ready` — server confirmed session start
- `partial` — interim text (italic muted)
- `transcript` — final segments (normal text)
- `credit_warning`, `credit_depleted` — banner messages
- `complete` — server finished, session done
- `error` — server-side error

## Privacy

- The WebSocket is opened **only** when a session is started.
- The auth token is stored in `chrome.storage.session` (in-memory,
  cleared on browser shutdown). Never on disk.
- The extension makes no other network requests.
- The panel is hidden when no session is active and removed on
  session end.

## Constraints honored

- No external libraries or bundlers (vanilla JS only)
- Shadow DOM for the panel (no style leakage)
- WebSocket in the background worker (not the content script)
- Token in `chrome.storage.session` only
- Existing production functionality unchanged
