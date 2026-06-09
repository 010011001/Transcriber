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
//   content  -> background  { type: "SOUNDINKED_TAKEOVER", token }
//   content  -> background  { type: "SOUNDINKED_PCM_CHUNK", pcm: ArrayBuffer }
//   content  -> background  { type: "SOUNDINKED_SESSION_STOP"  }
//   background -> content   { type: "SOUNDINKED_WS_MESSAGE", payload }
//   background -> content   { type: "SOUNDINKED_TRANSCRIPT_FOR_APP", payload }
//                              (only sent to the soundinked.com tab)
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

// Keep-alive alarm — Brave (and some Chrome builds) aggressively evict MV3
// service workers after ~30s of inactivity. We use chrome.alarms to ping
// ourselves every ~25s while a session is active. The alarm fires onAlarm,
// which is enough to keep the worker alive; we don't need to do anything
// in the handler beyond logging. The alarm is created on session start and
// cleared on teardown.
const KEEPALIVE_ALARM_NAME = "soundinked-keepalive";
const KEEPALIVE_PERIOD_MINUTES = 25 / 60; // 25 seconds — well under the 30s idle limit

// -----------------------------------------------------------------------------
// Module-level state (worker-scoped)
// -----------------------------------------------------------------------------
// The single live socket for the entire extension. There is only ever one
// active session per browser at a time — the server enforces this too via
// /api/live/preflight. Keeping a single reference makes teardown deterministic.
let ws = null;
let reconnectAttempts = 0;
let reconnectTimer = null;
let stopTimeoutTimer = null;
// Cached so we can recover the session if the service worker is woken up
// after eviction (we read this back in onStartup / onInstalled).
let sessionActive = false;

// -----------------------------------------------------------------------------
// Keep-alive alarm helpers
// -----------------------------------------------------------------------------
function startKeepAlive() {
  if (!chrome.alarms) return; // MV2 without alarms permission — skip.
  try {
    chrome.alarms.create(KEEPALIVE_ALARM_NAME, {
      periodInMinutes: KEEPALIVE_PERIOD_MINUTES,
    });
  } catch (_e) {
    // Older browsers that don't support sub-minute alarms. Fall back to
    // the minimum allowed period (0.5 min = 30s) — still helps.
    try {
      chrome.alarms.create(KEEPALIVE_ALARM_NAME, { periodInMinutes: 0.5 });
    } catch (__e) {
      console.warn("[soundinked] chrome.alarms.create failed", __e);
    }
  }
}

function stopKeepAlive() {
  if (!chrome.alarms) return;
  try {
    chrome.alarms.clear(KEEPALIVE_ALARM_NAME);
  } catch (_e) {
    // ignore
  }
}

// -----------------------------------------------------------------------------
// Storage helpers
// -----------------------------------------------------------------------------
// Allow content scripts to access chrome.storage.session
try {
  chrome.storage.session.setAccessLevel({ accessLevel: 'TRUSTED_AND_UNTRUSTED_CONTEXTS' });
} catch (_e) {
  // ignore in older browsers or environments that don't support it
}

// All session state lives in chrome.storage.session — in-memory + wiped on
// browser shutdown. We never touch localStorage from this worker.
let currentCoachMode = "off";   // 'off' | 'interview' | 'sales'
let currentCoachProfileId = null;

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

// Send a message only to the soundinked.com tab (the one running the app).
// We use this to relay transcript events back to the app's React state
// without spamming every other tab with postMessages the page won't
// process anyway.
function sendToAppTab(message) {
  if (!chrome.tabs || !chrome.tabs.query) return;

  chrome.tabs.query({ url: ["*://soundinked.com/*", "*://www.soundinked.com/*"] }, (tabs) => {
    if (!tabs) return;
    for (const tab of tabs) {
      if (!tab || !tab.id) continue;
      try {
        chrome.tabs.sendMessage(tab.id, message, () => {
          void chrome.runtime.lastError;
        });
      } catch (_e) {
        // best-effort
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
    setSessionState({
      active: true,
      token,
      startedAt: Date.now(),
      coach_mode: currentCoachMode,
      coach_profile_id: currentCoachProfileId,
    });

    // Broadcast the session info to all tabs so non-app tabs (which
    // never see the original EXTENSION_TAKEOVER postMessage) know
    // whether to render the Coach tab in their floating panel.
    broadcastToAllTabs({
      type: "SOUNDINKED_SESSION_INFO",
      coach_mode: currentCoachMode,
      coach_profile_id: currentCoachProfileId,
    });

    // Start the keep-alive alarm so Brave doesn't kill the worker
    // mid-session. Cleared in teardownSocket().
    startKeepAlive();

    // Tell the server we're ready to receive audio. The protocol mirrors
    // useLiveTranscription.ts: the hook also sends { type: "start" } on open.
    // We include coach_mode and coach_profile_id so the server's live.py
    // can drive the AI coach fire-and-forget loop for the duration of
    // this session.
    try {
      socket.send(JSON.stringify({
        type: "start",
        coach_mode: currentCoachMode,
        coach_profile_id: currentCoachProfileId,
      }));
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

    // 1. Send to every tab — used by the floating panel to render the
    //    transcript on every page the user has open.
    broadcastToAllTabs({
      type: "SOUNDINKED_WS_MESSAGE",
      payload,
    });

    // 2. Broadcast to all tabs — used by the app's
    //    React state (segments, elapsed, credits) to update in lockstep
    //    with the server.
    broadcastToAllTabs({
      type: "SOUNDINKED_TRANSCRIPT_FOR_APP",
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
      teardownSocket(payload.type, { skipStop: true });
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

function teardownSocket(reason, { skipStop = false } = {}) {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (stopTimeoutTimer) {
    clearTimeout(stopTimeoutTimer);
    stopTimeoutTimer = null;
  }
  // Stop the keep-alive alarm — no active session to protect.
  stopKeepAlive();
  if (ws) {
    try {
      // Politely tell the server we're done, but only if the socket is
      // actually open and we haven't already sent a stop message.
      if (!skipStop && ws.readyState === WebSocket.OPEN) {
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
  // Reset coach state for the next session. We do this here (rather
  // than only on a new TAKEOVER) so that stale data never leaks into
  // a fresh start.
  currentCoachMode = "off";
  currentCoachProfileId = null;
  clearSessionState();
}

// -----------------------------------------------------------------------------
// chrome.runtime message router
// -----------------------------------------------------------------------------
chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || typeof message !== "object") return false;

  switch (message.type) {
    case "SOUNDINKED_TAKEOVER": {
      // The app has asked the extension to own the WebSocket on its
      // behalf. Same semantics as the old SOUNDINKED_SESSION_START —
      // open the socket, send {type:"start"} on open — but the name
      // reflects the new architecture: the extension takes over the
      // session that the app would otherwise own itself.
      const token = message.token;
      if (!token || typeof token !== "string") {
        sendResponse({ ok: false, error: "missing_token" });
        return false;
      }
      // AI coach fields. The app forwards these from the user's
      // LiveTranscription page selection. If absent or invalid, the
      // coach is disabled for this session.
      const incomingMode = (message.coach_mode || "off");
      if (incomingMode === "interview" || incomingMode === "sales") {
        currentCoachMode = incomingMode;
      } else {
        currentCoachMode = "off";
      }
      const incomingPid = message.coach_profile_id;
      currentCoachProfileId =
        typeof incomingPid === "string" && incomingPid.trim()
          ? incomingPid.trim()
          : null;
      if (sessionActive || ws) {
        sendResponse({ ok: true, alreadyActive: true });
        return false;
      }
      reconnectAttempts = 0;
      openSocket(token);
      sendResponse({ ok: true });
      return false;
    }

    case "SOUNDINKED_PCM_CHUNK": {
      // Binary audio from the app's AudioWorklet, forwarded via
      // postMessage. The app captures audio and we ship it over the
      // WebSocket to the transcription service.
      if (!sessionActive || !ws) {
        // No active session — drop. The app shouldn't be sending
        // chunks, but be defensive.
        sendResponse({ ok: false, error: "no_session" });
        return false;
      }
      if (ws.readyState !== WebSocket.OPEN) {
        sendResponse({ ok: false, error: "ws_not_open" });
        return false;
      }
      if (!message.pcm || !Array.isArray(message.pcm)) {
        sendResponse({ ok: false, error: "missing_pcm" });
        return false;
      }
      try {
        const bufferToSend = new Int16Array(message.pcm).buffer;
        ws.send(bufferToSend);
        sendResponse({ ok: true });
      } catch (err) {
        sendResponse({ ok: false, error: String(err && err.message ? err.message : err) });
      }
      return false;
    }

    case "SOUNDINKED_SESSION_STOP": {
      // Don't tear down immediately — send {type:"stop"} to the server
      // and let the server's 'complete' response (which carries the
      // task_id) flow through the normal message handler. That handler
      // broadcasts SOUNDINKED_TRANSCRIPT_FOR_APP + SOUNDINKED_SESSION_END
      // and then calls teardownSocket. This ensures the app receives the
      // task_id before the session ends.
      if (ws && ws.readyState === WebSocket.OPEN) {
        try {
          ws.send(JSON.stringify({ 
            type: "stop",
            final_segments: message.final_segments || undefined
          }));
        } catch (_e) {
          // Send failed — fall back to immediate teardown.
          teardownSocket("user_stopped");
        }
      } else {
        // Socket not open — clean up directly.
        teardownSocket("user_stopped");
      }
      // Safety timeout: if the server doesn't respond within 30s,
      // force teardown to prevent zombie sessions. The server-side
      // finalization can take time (AssemblyAI termination, Redis
      // storage, Supabase save), so we give it a generous window.
      if (stopTimeoutTimer) clearTimeout(stopTimeoutTimer);
      stopTimeoutTimer = setTimeout(() => {
        stopTimeoutTimer = null;
        if (sessionActive) {
          teardownSocket("stop_timeout", { skipStop: true });
        }
      }, 30000);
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
// Keep-alive alarm handler
// -----------------------------------------------------------------------------
// When the alarm fires, the service worker is woken (if evicted) and this
// handler runs. The handler itself doesn't need to do anything — the mere
// act of waking the worker resets the idle timer. We log for diagnostics.
if (chrome.alarms && chrome.alarms.onAlarm) {
  chrome.alarms.onAlarm.addListener((alarm) => {
    if (alarm.name === KEEPALIVE_ALARM_NAME) {
      // Worker is alive. If the session is no longer active (e.g. cleanup
      // raced with the alarm), stop the alarm to avoid waking us forever.
      if (!sessionActive) {
        stopKeepAlive();
      }
    }
  });
}

// -----------------------------------------------------------------------------
// Lifecycle hooks — recover the session if the worker was woken from eviction
// -----------------------------------------------------------------------------
chrome.runtime.onInstalled.addListener(() => {
  // Fresh install / update: make sure no stale session lingers.
  clearSessionState();
  sessionActive = false;
  stopKeepAlive();
  teardownSocket("onInstalled");
});

chrome.runtime.onStartup.addListener(() => {
  // Browser just started — anything in chrome.storage.session is already
  // cleared by the browser, but we still defensively reset our refs.
  sessionActive = false;
  ws = null;
  stopKeepAlive();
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
