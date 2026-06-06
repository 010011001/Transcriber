// =============================================================================
// soundinked-extension / src / background.js
// =============================================================================
// Service worker (MV3) / background script (MV2) — the only place the WebSocket
// lives. We isolate the live-transcription socket from page content scripts so:
//
//   1. The socket survives page reloads, navigation, and tab switching.
//   2. The auth token never touches page-side JS (only the soundinked.com tab
//      posts it once via window.postMessage, and we clear it the moment the
//      session ends or the browser shuts down).
//   3. We can fan-out transcript updates to every open tab from a single owner.
//
// Message vocabulary (all chrome.runtime.sendMessage / onMessage envelopes):
//
//   content  -> background  { type: "SOUNDINKED_SESSION_START", token }
//   content  -> background  { type: "SOUNDINKED_SESSION_STOP"  }
//   background -> content   { type: "SOUNDINKED_WS_MESSAGE", payload }
//   background -> content   { type: "SOUNDINKED_SESSION_END",  reason }
//
// We also persist the active session in chrome.storage.session so the worker
// can recover after a service-worker eviction (MV3 idle-kills workers).
// chrome.storage.session is wiped by the browser on shutdown — exactly the
// semantics we want for an auth token. We never use localStorage.
// =============================================================================

// -----------------------------------------------------------------------------
// Constants
// -----------------------------------------------------------------------------
// The single WebSocket endpoint. Matches the frontend hook (see
// useLiveTranscription.ts: wsUrl = `${proto}//${host}/ws/live?token=...`).
// We always use wss: because the public surface is HTTPS.
const WS_URL_BASE = "wss://api.soundinked.com/ws/live";

// Reconnect policy — only used if the server drops us mid-session.
const RECONNECT_DELAY_MS = 1500;
const MAX_RECONNECT_ATTEMPTS = 3;

// -----------------------------------------------------------------------------
// Module-level state (worker-scoped)
// -----------------------------------------------------------------------------
// The single live socket for the entire extension. There is only ever one
// active session per browser at a time — the server enforces this too via
// /api/live/preflight. Keeping a single reference makes teardown deterministic.
let ws = null;
let reconnectAttempts = 0;
let reconnectTimer = null;
// Cached so we can recover the session if the service worker is woken up
// after eviction (we read this back in onStartup / onInstalled).
let sessionActive = false;

// -----------------------------------------------------------------------------
// Storage helpers
// -----------------------------------------------------------------------------
// All session state lives in chrome.storage.session — in-memory + wiped on
// browser shutdown. We never touch localStorage from this worker.
function setSessionState(state) {
  return new Promise((resolve) => {
    try {
      chrome.storage.session.set({ soundinkedSession: state }, () => resolve());
    } catch (_e) {
      // storage.session can throw in very old browsers — fail closed.
      resolve();
    }
  });
}

function getSessionState() {
  return new Promise((resolve) => {
    try {
      chrome.storage.session.get("soundinkedSession", (res) => {
        resolve(res && res.soundinkedSession ? res.soundinkedSession : null);
      });
    } catch (_e) {
      resolve(null);
    }
  });
}

function clearSessionState() {
  return new Promise((resolve) => {
    try {
      chrome.storage.session.remove("soundinkedSession", () => resolve());
    } catch (_e) {
      resolve();
    }
  });
}

// -----------------------------------------------------------------------------
// Broadcast helpers — push a payload to every tab that has our content script
// -----------------------------------------------------------------------------
// chrome.tabs.sendMessage only targets a single tab. We use it in a loop with
// the * wildcard, filtered at the content-script layer for relevance.
function broadcastToAllTabs(message) {
  // Guard: chrome.tabs may be unavailable in some worker contexts (e.g.
  // onInstalled before browser is fully ready).
  if (!chrome.tabs || !chrome.tabs.query) return;

  chrome.tabs.query({}, (tabs) => {
    if (!tabs) return;
    for (const tab of tabs) {
      // Skip tabs without a real URL (chrome:// pages, devtools, etc.).
      if (!tab || !tab.id || !tab.url) continue;
      if (!/^https?:/i.test(tab.url)) continue;
      try {
        chrome.tabs.sendMessage(tab.id, message, () => {
          // Swallow "Receiving end does not exist" — the tab may not have
          // our content script loaded yet (e.g. opened after install).
          void chrome.runtime.lastError;
        });
      } catch (_e) {
        // best-effort; ignore
      }
    }
  });
}

// -----------------------------------------------------------------------------
// WebSocket lifecycle
// -----------------------------------------------------------------------------
function openSocket(token) {
  // Defensive close — we never want two sockets open at once.
  teardownSocket("superseded");

  const url = `${WS_URL_BASE}?token=${encodeURIComponent(token)}`;
  let socket;
  try {
    socket = new WebSocket(url);
  } catch (err) {
    console.error("[soundinked] WebSocket construction failed", err);
    broadcastToAllTabs({
      type: "SOUNDINKED_SESSION_END",
      reason: "ws_construct_failed",
      message: String(err && err.message ? err.message : err),
    });
    return;
  }
  ws = socket;

  socket.addEventListener("open", () => {
    reconnectAttempts = 0;
    sessionActive = true;
    setSessionState({ active: true, token, startedAt: Date.now() });

    // Tell the server we're ready to receive audio. The protocol mirrors
    // useLiveTranscription.ts: the hook also sends { type: "start" } on open.
    try {
      socket.send(JSON.stringify({ type: "start" }));
    } catch (err) {
      console.error("[soundinked] start send failed", err);
    }
  });

  socket.addEventListener("message", (event) => {
    // The server sends typed JSON envelopes. We forward verbatim to all tabs;
    // the content script decides what to render.
    let payload;
    try {
      payload = JSON.parse(event.data);
    } catch (_e) {
      payload = { type: "raw", data: event.data };
    }

    broadcastToAllTabs({
      type: "SOUNDINKED_WS_MESSAGE",
      payload,
    });

    // Terminal server messages: tear down proactively. The hook on the
    // soundinked.com tab will also stop its own audio pipeline.
    if (payload && (payload.type === "complete" || payload.type === "error")) {
      broadcastToAllTabs({
        type: "SOUNDINKED_SESSION_END",
        reason: payload.type,
        message: payload.message || null,
      });
      teardownSocket(payload.type);
    }
  });

  socket.addEventListener("error", (event) => {
    // The 'error' event gives us almost no info, but it always precedes
    // 'close'. We let close() do the real teardown and reconnect logic.
    console.warn("[soundinked] ws error", event && event.type);
  });

  socket.addEventListener("close", (event) => {
    // Codes 4000+ are application-level rejections (see useLiveTranscription
    // hook: if (event.code >= 4000) reject(new Error(event.reason))).
    const wasActive = sessionActive;
    sessionActive = false;
    ws = null;

    if (wasActive && reconnectAttempts < MAX_RECONNECT_ATTEMPTS) {
      reconnectAttempts += 1;
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null;
        getSessionState().then((state) => {
          if (state && state.active && state.token) {
            openSocket(state.token);
          }
        });
      }, RECONNECT_DELAY_MS);
      return;
    }

    // No reconnect — final teardown.
    clearSessionState();
    broadcastToAllTabs({
      type: "SOUNDINKED_SESSION_END",
      reason: "closed",
      code: event && typeof event.code === "number" ? event.code : null,
      message: event && event.reason ? event.reason : null,
    });
  });
}

function teardownSocket(reason) {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (ws) {
    try {
      // Politely tell the server we're done, but only if the socket is
      // actually open. Sending on a CONNECTING/CLOSING socket throws.
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "stop" }));
      }
    } catch (_e) {
      // ignore
    }
    try {
      ws.close(1000, reason || "client_stop");
    } catch (_e) {
      // ignore
    }
    ws = null;
  }
  sessionActive = false;
  clearSessionState();
}

// -----------------------------------------------------------------------------
// chrome.runtime message router
// -----------------------------------------------------------------------------
chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || typeof message !== "object") return false;

  switch (message.type) {
    case "SOUNDINKED_SESSION_START": {
      const token = message.token;
      if (!token || typeof token !== "string") {
        sendResponse({ ok: false, error: "missing_token" });
        return false;
      }
      // If a session is already running, ignore the duplicate start. The
      // server is single-session per user anyway.
      if (sessionActive || ws) {
        sendResponse({ ok: true, alreadyActive: true });
        return false;
      }
      reconnectAttempts = 0;
      openSocket(token);
      sendResponse({ ok: true });
      return false; // synchronous response
    }

    case "SOUNDINKED_SESSION_STOP": {
      teardownSocket("user_stopped");
      sendResponse({ ok: true });
      return false;
    }

    case "SOUNDINKED_PING": {
      // Used by the content script for keepalive / install detection.
      sendResponse({ ok: true, sessionActive });
      return false;
    }

    default:
      return false;
  }
});

// -----------------------------------------------------------------------------
// Lifecycle hooks — recover the session if the worker was woken from eviction
// -----------------------------------------------------------------------------
chrome.runtime.onInstalled.addListener(() => {
  // Fresh install / update: make sure no stale session lingers.
  clearSessionState();
  sessionActive = false;
  teardownSocket("onInstalled");
});

chrome.runtime.onStartup.addListener(() => {
  // Browser just started — anything in chrome.storage.session is already
  // cleared by the browser, but we still defensively reset our refs.
  sessionActive = false;
  ws = null;
});

// On MV2 Firefox, the background page can be unloaded but its state is
// preserved. On MV3 Chromium, the service worker can be evicted mid-session.
// We rely on chrome.storage.session to rehydrate: if a previous worker set
// {active: true, token}, we reopen the socket when the worker boots.
getSessionState().then((state) => {
  if (state && state.active && state.token && !ws) {
    // Don't auto-reconnect immediately on every wake — wait for the user
    // to actually re-engage. The content script will re-send SESSION_START
    // on the next page load anyway, which is the safer path.
    // We only mark sessionActive=false here; the token has been cleared.
    clearSessionState();
    sessionActive = false;
  }
});
