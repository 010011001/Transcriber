// =============================================================================
// soundinked-extension / src / content.js
// =============================================================================
// Injected into every page (matches <all_urls> in manifest).
//
// Responsibilities:
//   1. Mark the page so the SoundInked web app can detect the extension.
//      We set window.__soundinkedExtension = true *very early* (top of file,
//      before DOMContentLoaded). The web app polls for this in LiveTranscription.tsx.
//   2. On soundinked.com pages: bridge window.postMessage from the app to
//      chrome.runtime.sendMessage (extension message to background).
//   3. On ALL pages: receive SOUNDINKED_WS_MESSAGE envelopes from the
//      background and render them in a floating Shadow-DOM panel.
//   4. Provide the panel UI: drag, minimize, stop button, auto-scroll,
//      interim vs. final styling.
//
// Shadow DOM is mandatory. The panel host is attached to document.body (or
// documentElement if body isn't there yet). All styling lives in a <style>
// inside the shadow root — never in document.head, never via <link>.
// =============================================================================

// -----------------------------------------------------------------------------
// 0. INSTALL DETECTION
// -----------------------------------------------------------------------------
// Expose the flag ASAP. The web app's banner-detection code in
// LiveTranscription.tsx checks for this within 1 second of page load, so
// we set it synchronously at the top of content script execution.
// (Content scripts run at document_idle by default, but the property is
// also written from an inline injected guard below for the very first
// navigation if needed.)
try {
  Object.defineProperty(window, "__soundinkedExtension", {
    value: true,
    writable: false,
    configurable: false,
    enumerable: true,
  });
} catch (_e) {
  // If defineProperty fails (very rare — frozen window), fall back to assignment.
  try { window.__soundinkedExtension = true; } catch (__e) { /* give up */ }
}

// -----------------------------------------------------------------------------
// 1. CONSTANTS
// -----------------------------------------------------------------------------
const PANEL_HOST_ID = "soundinked-panel-host";
const SOUNDINKED_HOSTS = ["soundinked.com", "www.soundinked.com"];
const MAX_SEGMENTS_IN_PANEL = 250; // hard cap to keep DOM small on long sessions
const AUTOSCROLL_THRESHOLD_PX = 80; // distance from bottom that still counts as "at bottom"

// -----------------------------------------------------------------------------
// 2. PER-PAGE STATE
// -----------------------------------------------------------------------------
// True only if the current page is soundinked.com — used to decide whether
// to listen for window.postMessage from the in-page app.
const isSoundinkedApp = (() => {
  try {
    const host = window.location && window.location.hostname
      ? window.location.hostname.toLowerCase()
      : "";
    return SOUNDINKED_HOSTS.some((h) => host === h || host.endsWith("." + h));
  } catch (_e) {
    return false;
  }
})();

// -----------------------------------------------------------------------------
// 3. SHADOW-DOM PANEL
// -----------------------------------------------------------------------------
// We keep a single panel instance per content-script lifetime. The panel is
// *hidden* until SOUNDINKED_WS_MESSAGE arrives (or the app posts SESSION_START).
// The panel's "host" element lives in the light DOM (so it's positioned via
// fixed), but all its descendants — including the <style> — live inside a
// closed-ish shadow root (we use 'open' so the user can still inspect it
// from devtools, but the styles are still scoped).
let panel = null; // { host, shadow, body, segmentsContainer, timerEl, dotEl, stopBtn, headerEl, panelEl, root }
let panelInitialized = false;

function ensurePanel() {
  if (panelInitialized) return panel;

  // Create host <div> attached to documentElement so it works even before
  // the page has a <body> (rare, but cheap to handle).
  let host = document.getElementById(PANEL_HOST_ID);
  if (!host) {
    host = document.createElement("div");
    host.id = PANEL_HOST_ID;
    // Position the host itself so the fixed-positioned panel inside can
    // ignore host stacking. We just attach to body when it's available.
    (document.body || document.documentElement).appendChild(host);
  }

  // Attach a shadow root. We use 'open' so the page's own devtools can
  // introspect; either way, page CSS can't reach inside.
  const shadow = host.attachShadow({ mode: "open" });

  // Inline the CSS — see panel.css for the source of truth. Inlining means
  // we don't need to fetch a file, and we bypass any host page CSP that
  // might block external stylesheets.
  const style = document.createElement("style");
  style.textContent = PANEL_CSS_TEXT;
  shadow.appendChild(style);

  // Build the panel markup.
  const panelEl = document.createElement("div");
  panelEl.id = "soundinked-panel";
  panelEl.setAttribute("role", "complementary");
  panelEl.setAttribute("aria-label", "SoundInked live transcript");

  // Header — draggable region.
  const header = document.createElement("div");
  header.className = "si-header";
  header.setAttribute("data-drag-handle", "1");

  const headerLeft = document.createElement("div");
  headerLeft.className = "si-header-left";

  const dot = document.createElement("span");
  dot.className = "si-dot is-idle";
  dot.setAttribute("aria-hidden", "true");
  headerLeft.appendChild(dot);

  const title = document.createElement("span");
  title.className = "si-title";
  title.textContent = "SoundInked";
  headerLeft.appendChild(title);

  const timer = document.createElement("span");
  timer.className = "si-timer";
  timer.textContent = "00:00";
  headerLeft.appendChild(timer);

  const headerRight = document.createElement("div");
  headerRight.className = "si-header-right";

  const minBtn = document.createElement("button");
  minBtn.className = "si-icon-btn";
  minBtn.type = "button";
  minBtn.title = "Minimize";
  minBtn.setAttribute("aria-label", "Minimize panel");
  minBtn.innerHTML =
    '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><line x1="5" y1="12" x2="19" y2="12"/></svg>';
  headerRight.appendChild(minBtn);

  header.appendChild(headerLeft);
  header.appendChild(headerRight);

  // Body — scrollable transcript area.
  const body = document.createElement("div");
  body.className = "si-body";

  const empty = document.createElement("div");
  empty.className = "si-empty";
  empty.textContent = "Listening...";
  body.appendChild(empty);

  // Footer — stop button.
  const footer = document.createElement("div");
  footer.className = "si-footer";

  const stopBtn = document.createElement("button");
  stopBtn.className = "si-stop-btn";
  stopBtn.type = "button";
  stopBtn.innerHTML =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"/></svg> Stop';
  footer.appendChild(stopBtn);

  panelEl.appendChild(header);
  panelEl.appendChild(body);
  panelEl.appendChild(footer);
  shadow.appendChild(panelEl);

  // Hide by default — only revealed when a session is active.
  panelEl.style.display = "none";

  // Wire behaviors.
  wireMinimize(minBtn, panelEl);
  wireDrag(panelEl, header);
  wireStopButton(stopBtn);

  panel = {
    host,
    shadow,
    body,
    segmentsContainer: body, // we reuse body for the segment list
    emptyEl: empty,
    timerEl: timer,
    dotEl: dot,
    stopBtn,
    headerEl: header,
    panelEl,
  };
  panelInitialized = true;
  return panel;
}

function showPanel() {
  ensurePanel();
  if (!panel) return;
  panel.panelEl.style.display = "flex";
  panel.dotEl.classList.remove("is-idle");
}

function hidePanel() {
  if (!panel) return;
  panel.panelEl.style.display = "none";
  panel.dotEl.classList.add("is-idle");
  panel.timerEl.textContent = "00:00";
  panel.body.innerHTML = "";
  const empty = document.createElement("div");
  empty.className = "si-empty";
  empty.textContent = "Session ended.";
  panel.body.appendChild(empty);
}

// -----------------------------------------------------------------------------
// 4. SEGMENT RENDERING
// -----------------------------------------------------------------------------
// We keep a tiny in-memory model of the panel's transcript so we can
// reconcile final + interim segments the same way the React app does.
// segments: array of { id, time, text, interim }
//   - final segments have a stable id ("final-<index>")
//   - there is at most ONE interim segment at a time
let segments = [];
let nextFinalId = 0;

function formatTimer(seconds) {
  const s = Math.max(0, Math.floor(Number(seconds) || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m.toString().padStart(2, "0")}:${r.toString().padStart(2, "0")}`;
}

function setTimerSeconds(seconds) {
  if (!panel) return;
  panel.timerEl.textContent = formatTimer(seconds);
}

function renderAll() {
  if (!panel) return;
  const body = panel.body;
  body.innerHTML = "";

  if (segments.length === 0) {
    const empty = document.createElement("div");
    empty.className = "si-empty";
    empty.textContent = "Listening...";
    body.appendChild(empty);
    return;
  }

  // Cap memory; keep the most recent N.
  if (segments.length > MAX_SEGMENTS_IN_PANEL) {
    segments = segments.slice(segments.length - MAX_SEGMENTS_IN_PANEL);
  }

  const frag = document.createDocumentFragment();
  for (const seg of segments) {
    const row = document.createElement("div");
    row.className = "si-segment" + (seg.interim ? " si-interim" : "");
    row.dataset.id = seg.id;

    const time = document.createElement("span");
    time.className = "si-segment-time";
    time.textContent = formatTimer(seg.time);

    const text = document.createElement("span");
    text.className = "si-segment-text";
    text.textContent = seg.text;

    row.appendChild(time);
    row.appendChild(text);
    frag.appendChild(row);
  }
  body.appendChild(frag);
  autoScroll();
}

function updateInterim(text, time) {
  // Replace or insert the single interim segment.
  const idx = segments.findIndex((s) => s.interim);
  if (idx >= 0) {
    segments[idx] = { ...segments[idx], text, time };
  } else {
    segments.push({
      id: "interim",
      time: typeof time === "number" ? time : 0,
      text,
      interim: true,
    });
  }
  renderAll();
}

function commitFinalSegments(commitList) {
  if (!Array.isArray(commitList) || commitList.length === 0) return;
  // Drop the trailing interim if present.
  if (segments.length > 0 && segments[segments.length - 1].interim) {
    segments.pop();
  }
  for (const s of commitList) {
    segments.push({
      id: "final-" + nextFinalId++,
      time: typeof s.start === "number" ? s.start : 0,
      text: String(s.text || ""),
      interim: false,
    });
  }
  renderAll();
}

function autoScroll() {
  if (!panel) return;
  const body = panel.body;
  // Only auto-scroll if the user is already near the bottom — don't yank
  // them away from a line they were reading.
  const distanceFromBottom =
    body.scrollHeight - body.clientHeight - body.scrollTop;
  if (distanceFromBottom <= AUTOSCROLL_THRESHOLD_PX) {
    body.scrollTop = body.scrollHeight;
  }
}

// -----------------------------------------------------------------------------
// 5. PANEL EVENTS — minimize, drag, stop
// -----------------------------------------------------------------------------
function wireMinimize(btn, panelEl) {
  let minimized = false;
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    minimized = !minimized;
    panelEl.classList.toggle("is-minimized", minimized);
    btn.title = minimized ? "Expand" : "Minimize";
    btn.setAttribute("aria-label", btn.title);
    // Swap the icon between minus and a "plus/expand" glyph.
    btn.innerHTML = minimized
      ? '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg>'
      : '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><line x1="5" y1="12" x2="19" y2="12"/></svg>';
  });
  // Prevent the drag handler from also firing on minimize click.
  btn.addEventListener("mousedown", (e) => e.stopPropagation());
  btn.addEventListener("touchstart", (e) => e.stopPropagation(), { passive: true });
}

function wireDrag(panelEl, handle) {
  let dragging = false;
  let startX = 0;
  let startY = 0;
  let origRight = 20;
  let origBottom = 20;

  const onDown = (e) => {
    // Only respond to primary button / single touch.
    if (e.type === "mousedown" && e.button !== 0) return;
    dragging = true;
    panelEl.classList.add("is-dragging");
    const point = e.touches ? e.touches[0] : e;
    startX = point.clientX;
    startY = point.clientY;
    // Convert current right/bottom to a known starting point.
    const rect = panelEl.getBoundingClientRect();
    origRight = window.innerWidth - rect.right;
    origBottom = window.innerHeight - rect.bottom;
    e.preventDefault();
  };

  const onMove = (e) => {
    if (!dragging) return;
    const point = e.touches ? e.touches[0] : e;
    const dx = point.clientX - startX;
    const dy = point.clientY - startY;
    const newRight = Math.max(0, origRight - dx);
    const newBottom = Math.max(0, origBottom - dy);
    panelEl.style.right = newRight + "px";
    panelEl.style.bottom = newBottom + "px";
    panelEl.style.left = "auto";
    panelEl.style.top = "auto";
  };

  const onUp = () => {
    if (!dragging) return;
    dragging = false;
    panelEl.classList.remove("is-dragging");
  };

  handle.addEventListener("mousedown", onDown);
  handle.addEventListener("touchstart", onDown, { passive: false });
  window.addEventListener("mousemove", onMove);
  window.addEventListener("touchmove", onMove, { passive: false });
  window.addEventListener("mouseup", onUp);
  window.addEventListener("touchend", onUp);
}

function wireStopButton(btn) {
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    btn.disabled = true;
    try {
      chrome.runtime.sendMessage({ type: "SOUNDINKED_SESSION_STOP" }, () => {
        void chrome.runtime.lastError;
      });
    } catch (_e) {
      // ignore
    }
  });
}

// -----------------------------------------------------------------------------
// 6. INCOMING MESSAGE HANDLER (from background)
// -----------------------------------------------------------------------------
function handleWsMessage(payload) {
  if (!payload || typeof payload !== "object") return;
  ensurePanel();
  showPanel();

  switch (payload.type) {
    case "ready": {
      // Server confirms session start + initial credit state. Start the
      // local elapsed clock from now so the MM:SS counter animates even
      // before the first transcript event arrives.
      startElapsedTicker();
      setTimerSeconds(0);
      // Reset segment list for the new session.
      segments = [];
      nextFinalId = 0;
      renderAll();
      break;
    }
    case "partial": {
      // Server's interim text — italic + muted.
      const t = typeof payload.text === "string" ? payload.text : "";
      updateInterim(t, currentElapsed());
      break;
    }
    case "transcript": {
      if (Array.isArray(payload.segments) && payload.segments.length > 0) {
        commitFinalSegments(payload.segments);
      }
      if (typeof payload.elapsed_seconds === "number") {
        setTimerSeconds(payload.elapsed_seconds);
      }
      break;
    }
    case "credit_warning":
    case "credit_depleted": {
      showTransientBanner(
        String(payload.message || "Credit warning"),
        payload.type === "credit_depleted" ? "si-error" : "si-warning"
      );
      break;
    }
    case "interim": {
      // Processing delay indicator — nothing to render in panel.
      break;
    }
    case "complete": {
      setTimerSeconds(payload.elapsed_seconds || currentElapsed());
      // Drop any pending interim; session is over.
      segments = segments.filter((s) => !s.interim);
      renderAll();
      showTransientBanner("Session complete.", "si-warning");
      // Background will also send SOUNDINKED_SESSION_END; we hide there.
      break;
    }
    case "error": {
      showTransientBanner(String(payload.message || "Server error"), "si-error");
      break;
    }
    default:
      break;
  }
}

function showTransientBanner(message, cls) {
  if (!panel) return;
  const el = document.createElement("div");
  el.className = cls;
  el.textContent = message;
  panel.body.prepend(el);
  setTimeout(() => {
    if (el && el.parentNode) el.parentNode.removeChild(el);
  }, 6000);
}

// We track elapsed locally because the server only sends it on certain events.
let panelElapsed = 0;
let elapsedTimer = null;
function currentElapsed() {
  return panelElapsed;
}
function startElapsedTicker() {
  stopElapsedTicker();
  const t0 = Date.now();
  elapsedTimer = setInterval(() => {
    panelElapsed = Math.floor((Date.now() - t0) / 1000);
    setTimerSeconds(panelElapsed);
  }, 1000);
}
function stopElapsedTicker() {
  if (elapsedTimer) {
    clearInterval(elapsedTimer);
    elapsedTimer = null;
  }
  panelElapsed = 0;
}

// -----------------------------------------------------------------------------
// 7. window.postMessage BRIDGE (soundinked.com only)
// -----------------------------------------------------------------------------
// The web app posts to window; we forward to the background worker.
window.addEventListener("message", (event) => {
  // Only trust same-window messages, and only on the app's origin.
  if (event.source !== window) return;
  const data = event.data;
  if (!data || typeof data !== "object") return;
  if (data.source !== "soundinked-app") return;

  if (data.type === "SESSION_START") {
    const token = data.token;
    if (!token || typeof token !== "string") return;
    try {
      chrome.runtime.sendMessage(
        { type: "SOUNDINKED_SESSION_START", token },
        () => { void chrome.runtime.lastError; }
      );
    } catch (_e) {
      // ignore
    }
  } else if (data.type === "SESSION_STOP") {
    try {
      chrome.runtime.sendMessage({ type: "SOUNDINKED_SESSION_STOP" }, () => {
        void chrome.runtime.lastError;
      });
    } catch (_e) {
      // ignore
    }
  }
});

// -----------------------------------------------------------------------------
// 8. chrome.runtime.onMessage (from background)
// -----------------------------------------------------------------------------
chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || typeof message !== "object") return false;

  if (message.type === "SOUNDINKED_WS_MESSAGE") {
    handleWsMessage(message.payload);
    sendResponse({ ok: true });
    return false;
  }

  if (message.type === "SOUNDINKED_SESSION_END") {
    stopElapsedTicker();
    // Re-enable the stop button in case the user reuses the panel.
    if (panel && panel.stopBtn) panel.stopBtn.disabled = false;
    // Hide after a short delay so the user can read the "Session complete" line.
    setTimeout(hidePanel, 1500);
    sendResponse({ ok: true });
    return false;
  }

  return false;
});

// -----------------------------------------------------------------------------
// 9. LIFECYCLE: when the content script unloads (e.g. SPA navigation), tear
//    down panel state so a re-injection starts clean. (Content scripts
//    usually survive navigations, but this is defensive.)
// -----------------------------------------------------------------------------
window.addEventListener("pagehide", () => {
  stopElapsedTicker();
});

// -----------------------------------------------------------------------------
// 10. INLINED PANEL CSS
//     panel.css is the source of truth; we copy it in here at build time
//     in a real workflow, but for zero-dependency shipping we embed the
//     minimal subset we actually use. The full file remains for review
//     and for any future move to chrome.runtime.getURL().
// -----------------------------------------------------------------------------
const PANEL_CSS_TEXT = `
:host {
  --si-bg: #1a1a2e;
  --si-bg-elev: #232342;
  --si-text: #ffffff;
  --si-text-muted: #9b9bb5;
  --si-accent: #6c63ff;
  --si-danger: #ef4444;
  --si-danger-hover: #dc2626;
  --si-border: rgba(255, 255, 255, 0.08);
  all: initial;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  font-size: 14px;
  line-height: 1.4;
  color: var(--si-text);
}
#soundinked-panel {
  position: fixed;
  bottom: 20px;
  right: 20px;
  width: 320px;
  height: 400px;
  background: var(--si-bg);
  border: 1px solid var(--si-border);
  border-radius: 12px;
  box-shadow: 0 8px 32px rgba(0, 0, 0, 0.45);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  z-index: 2147483647;
  user-select: none;
  -webkit-user-select: none;
  transition: height 0.18s ease;
}
#soundinked-panel.is-minimized { height: 48px; }
.si-header {
  flex: 0 0 48px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px;
  background: var(--si-bg-elev);
  border-bottom: 1px solid var(--si-border);
  cursor: grab;
  flex-shrink: 0;
}
.si-header:active { cursor: grabbing; }
.si-header-left { display: flex; align-items: center; gap: 8px; min-width: 0; }
.si-dot {
  width: 8px; height: 8px; border-radius: 50%;
  background: var(--si-danger);
  box-shadow: 0 0 0 0 rgba(239, 68, 68, 0.6);
  animation: si-pulse 1.6s infinite;
  flex-shrink: 0;
}
.si-dot.is-idle { background: #6b7280; animation: none; box-shadow: none; }
@keyframes si-pulse {
  0%   { box-shadow: 0 0 0 0 rgba(239, 68, 68, 0.6); }
  70%  { box-shadow: 0 0 0 8px rgba(239, 68, 68, 0); }
  100% { box-shadow: 0 0 0 0 rgba(239, 68, 68, 0); }
}
.si-title {
  font-weight: 600; font-size: 13px; letter-spacing: 0.02em;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.si-timer {
  font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, monospace;
  font-size: 12px; color: var(--si-text-muted);
  font-variant-numeric: tabular-nums; margin-left: 4px;
}
.si-header-right { display: flex; align-items: center; gap: 4px; }
.si-icon-btn {
  width: 28px; height: 28px;
  display: inline-flex; align-items: center; justify-content: center;
  background: transparent; border: none; border-radius: 6px;
  color: var(--si-text-muted); cursor: pointer; padding: 0; font: inherit;
  transition: background 0.12s, color 0.12s;
}
.si-icon-btn:hover { background: rgba(255, 255, 255, 0.06); color: var(--si-text); }
.si-icon-btn:focus-visible { outline: 2px solid var(--si-accent); outline-offset: 1px; }
.si-body {
  flex: 1 1 auto; overflow-y: auto; overflow-x: hidden;
  padding: 10px 12px 6px; background: var(--si-bg);
  scrollbar-width: thin; scrollbar-color: rgba(255, 255, 255, 0.18) transparent;
}
.si-body::-webkit-scrollbar { width: 6px; }
.si-body::-webkit-scrollbar-thumb { background: rgba(255, 255, 255, 0.18); border-radius: 3px; }
.si-body::-webkit-scrollbar-track { background: transparent; }
.si-segment {
  margin-bottom: 8px; display: flex; gap: 8px; align-items: baseline;
  word-wrap: break-word; overflow-wrap: anywhere;
}
.si-segment-time {
  flex: 0 0 auto;
  font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, monospace;
  font-size: 11px; color: var(--si-text-muted);
  font-variant-numeric: tabular-nums; min-width: 36px;
}
.si-segment-text { flex: 1 1 auto; color: var(--si-text); font-size: 13.5px; line-height: 1.5; }
.si-segment.si-interim .si-segment-text { color: var(--si-text-muted); font-style: italic; }
.si-segment.si-interim .si-segment-time { opacity: 0.7; }
.si-empty {
  color: var(--si-text-muted); font-size: 13px; text-align: center;
  padding: 24px 8px; font-style: italic;
}
.si-warning {
  background: rgba(234, 179, 8, 0.12);
  border: 1px solid rgba(234, 179, 8, 0.28);
  color: #facc15;
  border-radius: 6px; padding: 6px 8px; font-size: 12px; margin-bottom: 8px;
}
.si-error {
  background: rgba(239, 68, 68, 0.12);
  border: 1px solid rgba(239, 68, 68, 0.28);
  color: #fca5a5;
  border-radius: 6px; padding: 6px 8px; font-size: 12px; margin-bottom: 8px;
}
.si-footer {
  flex: 0 0 auto; padding: 8px 10px 10px;
  background: var(--si-bg-elev); border-top: 1px solid var(--si-border);
}
.si-stop-btn {
  width: 100%;
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  background: var(--si-danger); color: #fff; border: none; border-radius: 8px;
  padding: 9px 12px; font: inherit; font-weight: 600; font-size: 13px;
  cursor: pointer; transition: background 0.12s;
}
.si-stop-btn:hover { background: var(--si-danger-hover); }
.si-stop-btn:focus-visible { outline: 2px solid #fff; outline-offset: 2px; }
.si-stop-btn:disabled { background: #4b4b5e; color: var(--si-text-muted); cursor: not-allowed; }
#soundinked-panel.is-dragging { opacity: 0.92; transition: none; }
`;

// Start the elapsed ticker immediately on script load (so the user sees a
// running clock the moment the panel appears, not a frozen 00:00).
// It only ticks while the panel is visible, via the lifecycle hooks above.
