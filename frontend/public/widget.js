/**
 * SoundInked Web Assistant — embeddable support widget.
 *
 *   <script src="https://soundinked.com/widget.js" data-key="wgt_live_xxx" async></script>
 *
 * Deliberately dependency-free vanilla JS: this loads on OTHER PEOPLE'S
 * websites, where shipping a framework would be rude and a version conflict
 * would be our fault.
 *
 * Everything renders inside a Shadow DOM. That is not polish — it is the single
 * most common way embedded widgets break. Without it, the host page's CSS
 * (`* { box-sizing: content-box }`, aggressive `button` resets, `div { margin:
 * 0 !important }`) silently mangles the widget, and our styles leak back out
 * into their site.
 *
 * Untrusted rendering: assistant replies are escaped BEFORE any formatting is
 * applied, so a reply can never inject markup into the customer's page.
 */
(function () {
  'use strict';

  var script = document.currentScript || (function () {
    var all = document.getElementsByTagName('script');
    return all[all.length - 1];
  })();
  if (!script) return;

  var PUBLIC_KEY = script.getAttribute('data-key');
  if (!PUBLIC_KEY) {
    console.warn('[SoundInked] widget.js loaded without data-key — nothing to do.');
    return;
  }
  if (window.__soundinkedWidgetLoaded) return;  // double-paste guard
  window.__soundinkedWidgetLoaded = true;

  // The API lives wherever this script was served from, so the same snippet
  // works against production, staging or a local build with no configuration.
  var API = window.location.origin;
  try {
    API = new URL(script.src, window.location.href).origin;
  } catch (err) {
    // Only reachable if the tag has no resolvable src (e.g. pasted inline).
    // Surfaced rather than swallowed: on a customer's site this is the
    // difference between "the widget is broken" and a one-line explanation.
    console.warn('[SoundInked] could not resolve API origin from script src:', err);
  }

  var state = {
    token: null, open: false, sending: false, started: false, closed: false,
    idleTimer: null, nudges: 0,
    voiceAvailable: false, voiceOn: false, ws: null, audioCtx: null,
    // Set the INSTANT a start begins, because voiceOn is only true once
    // the socket is up — and between those two points sits a microphone
    // permission prompt, which can last as long as the visitor takes to
    // click. Two starts in that window each open their own socket and the
    // assistant talks over itself.
    voiceStarting: false,
    // How the OWNER configured this widget: 'chat', 'voice' or 'both'.
    mode: 'chat',
    // What the VISITOR is actually using. In 'both' they pick once and it
    // sticks for the session; anywhere else it mirrors the mode. Kept separate
    // from mode so a voice-only widget can fall back to typing for someone
    // whose microphone is blocked without pretending the owner chose that.
    channel: 'chat',
    micStream: null, worklet: null, agentSpeaking: false,
    // Speech synthesis died mid-call: replies arrive as text, the mic keeps
    // working, and the visitor has been told once. Not the same as voiceOn=false,
    // which means the socket is gone entirely.
    voiceDegraded: false,
    finishing: false, finishTimer: null
  };

  // PCM16 @16kHz mono — what AssemblyAI expects. Inlined as a string because
  // an AudioWorklet module must be a separate script, and a Blob URL keeps it
  // same-origin to the customer's page rather than needing a second cross-origin
  // fetch that their CSP might block.
  var PCM_WORKLET = 'class P extends AudioWorkletProcessor{' +
    'constructor(o){super();var p=(o&&o.processorOptions)||{};' +
    'this.ratio=(p.inputRate||sampleRate)/16000;this.size=4096;' +
    'this.buf=new Float32Array(this.size);this.n=0;this.pos=0;}' +
    'process(i){var c=i[0]&&i[0][0];if(!c)return true;' +
    'if(this.ratio<=1.0001){for(var k=0;k<c.length;k++){this.buf[this.n++]=c[k];' +
    'if(this.n>=this.size)this.f();}}else{while(this.pos<c.length){' +
    'var x=Math.floor(this.pos),fr=this.pos-x,a=c[x],b=(x+1<c.length?c[x+1]:a);' +
    'this.buf[this.n++]=a+(b-a)*fr;if(this.n>=this.size)this.f();this.pos+=this.ratio;}' +
    'this.pos-=c.length;}return true;}' +
    'f(){var o=new Int16Array(this.size);for(var j=0;j<this.size;j++){' +
    'var s=Math.max(-1,Math.min(1,this.buf[j]));o[j]=s<0?s*0x8000:s*0x7FFF;}' +
    'this.port.postMessage(o.buffer,[o.buffer]);' +
    'this.buf=new Float32Array(this.size);this.n=0;}}' +
    'registerProcessor("pcm-processor",P);';

  // Idle wind-down. Two nudges, then close. A chat left open forever is a
  // session the owner keeps paying Redis rent on and, more importantly, a
  // visitor who walks away mid-conversation never gets their transcript
  // finalised until the server sweep notices 15 minutes later.
  var NUDGE_LIMIT = 2;
  var NUDGES = [
    'Are you still there?',
    "Still with me? I'll close this chat shortly if I don't hear back."
  ];
  var CLOSING_MESSAGE =
    "I'll close this chat for now since it's gone quiet. Reopen it any time — I'm here.";

  // ── Page-level configuration ────────────────────────────────────────────
  // Appearance can be set two ways: the owner's saved `theme` (returned with
  // the session) and data-* attributes on the script tag. The data-* values
  // WIN, because they are the more specific instruction — the person editing
  // the tag is the same person who owns the widget, and this lets one account
  // match different sites without a round trip to the dashboard.
  //
  // Deliberately APPEARANCE ONLY. Nothing that costs money or grants access —
  // the allowlist, the daily cap, storage — is settable from here; those stay
  // server-side where a visitor (or a customer's own page) cannot touch them.
  function attr(name, fallback) {
    var v = script.getAttribute('data-' + name);
    return v === null || v === '' ? fallback : v;
  }

  /** Colours land in a CSS custom property, so keep the value to characters
   *  that can only ever be a colour. */
  function safeColor(value) {
    return /^[#a-zA-Z0-9(),.%\s-]{1,40}$/.test(value || '') ? value : null;
  }

  var cfg = {
    accent: safeColor(attr('accent', null)),
    position: attr('position', null) === 'left' ? 'left' : (attr('position', null) === 'right' ? 'right' : null),
    title: attr('title', null),
    greeting: attr('greeting', null),
    placeholder: attr('placeholder', null),
    autoOpen: attr('open', '') === 'true',
    // Seconds of visitor silence before each nudge. Three of these elapse
    // before the chat closes (two nudges, then the goodbye), so the default
    // works out as prompts at 2 and 4 minutes and closing at 6.
    idleSeconds: Math.max(30, parseInt(attr('idle-seconds', ''), 10) || 120)
  };

  // ── Shadow host ─────────────────────────────────────────────────────────
  var host = document.createElement('div');
  host.setAttribute('data-soundinked-widget', '');
  // The host element itself gets inline styles because it lives in the CUSTOMER'S
  // DOM, outside the shadow boundary, so our stylesheet cannot reach it.
  host.style.cssText = 'all:initial;position:fixed;z-index:2147483000;';
  var root = host.attachShadow ? host.attachShadow({ mode: 'open' }) : host;

  function applyPosition(pos) {
    var side = pos === 'left' ? 'left:20px;' : 'right:20px;';
    host.style.cssText = 'all:initial;position:fixed;z-index:2147483000;bottom:20px;' + side;
  }
  applyPosition('right');

  var CSS = [
    ':host{all:initial}',
    '*{box-sizing:border-box;margin:0;padding:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}',
    '.launcher{display:flex;align-items:center;gap:8px;border:0;border-radius:999px;padding:14px 18px;background:var(--accent);color:#fff;font-size:15px;font-weight:600;cursor:pointer;box-shadow:0 4px 16px rgba(0,0,0,.18);transition:transform .15s,box-shadow .15s}',
    '.launcher:hover{transform:translateY(-1px);box-shadow:0 6px 22px rgba(0,0,0,.24)}',
    '.launcher svg{width:20px;height:20px;flex:none}',
    '.panel{display:none;flex-direction:column;width:min(380px,calc(100vw - 40px));height:min(560px,calc(100vh - 120px));background:var(--bg);border-radius:16px;overflow:hidden;box-shadow:0 12px 48px rgba(0,0,0,.24);border:1px solid var(--border)}',
    '.panel.open{display:flex}',
    '.hdr{display:flex;align-items:center;gap:10px;padding:14px 16px;background:var(--accent);color:#fff;flex:none}',
    '.hdr h3{font-size:15px;font-weight:700;line-height:1.2}',
    '.hdr p{font-size:11px;opacity:.85;margin-top:2px}',
    '.hdr .sp{flex:1}',
    '.x{border:0;background:transparent;color:#fff;font-size:22px;line-height:1;cursor:pointer;padding:4px 6px;border-radius:6px;opacity:.85}',
    '.x:hover{opacity:1;background:rgba(255,255,255,.15)}',
    '.msgs{flex:1;overflow-y:auto;padding:16px;display:flex;flex-direction:column;gap:10px;background:var(--bg)}',
    '.m{max-width:85%;padding:10px 13px;border-radius:14px;font-size:14px;line-height:1.5;white-space:pre-wrap;word-wrap:break-word}',
    '.m.a{align-self:flex-start;background:var(--bubble);color:var(--fg);border-bottom-left-radius:4px}',
    '.m.u{align-self:flex-end;background:var(--accent);color:#fff;border-bottom-right-radius:4px}',
    '.m.e{align-self:center;background:transparent;color:var(--muted);font-size:12px;text-align:center;max-width:100%}',
    '.dots{align-self:flex-start;display:flex;gap:4px;padding:12px 14px;background:var(--bubble);border-radius:14px;border-bottom-left-radius:4px}',
    '.dots i{width:6px;height:6px;border-radius:50%;background:var(--muted);animation:b 1.2s infinite}',
    '.dots i:nth-child(2){animation-delay:.2s}.dots i:nth-child(3){animation-delay:.4s}',
    '@keyframes b{0%,60%,100%{opacity:.3}30%{opacity:1}}',
    '.row{display:flex;gap:8px;padding:12px;border-top:1px solid var(--border);background:var(--bg);flex:none}',
    'textarea{flex:1;resize:none;border:1px solid var(--border);border-radius:10px;padding:10px 12px;font-size:14px;line-height:1.4;max-height:96px;background:var(--input);color:var(--fg);outline:none}',
    'textarea:focus{border-color:var(--accent)}',
    'textarea:disabled{opacity:.6}',
    '.send{border:0;border-radius:10px;padding:0 16px;background:var(--accent);color:#fff;font-size:14px;font-weight:600;cursor:pointer;flex:none}',
    '.send:disabled{opacity:.45;cursor:default}',
    '.foot{padding:0 12px 8px;font-size:10px;color:var(--muted);text-align:center;background:var(--bg);flex:none}',
    '.brand{padding:0 12px 10px;font-size:10px;color:var(--muted);text-align:center;background:var(--bg);flex:none}',
    '.brand a{color:var(--muted);text-decoration:none;font-weight:600}',
    '.brand a:hover{color:var(--accent);text-decoration:underline}',
    '.pick{display:none;flex-direction:column;gap:10px;padding:18px 16px;background:var(--bg)}',
    '.pick.show{display:flex}',
    '.pick p{margin:0 0 2px;font-size:13px;color:var(--fg);text-align:center}',
    '.pick button{display:flex;align-items:center;justify-content:center;gap:8px;border:1px solid var(--border);background:var(--input);color:var(--fg);border-radius:12px;padding:13px 16px;font-size:14px;font-weight:600;cursor:pointer}',
    '.pick button:hover{border-color:var(--accent);color:var(--accent)}',
    '.pick svg{width:17px;height:17px}',
    '.details{display:none;flex-direction:column;gap:8px;padding:12px;margin:0 12px 8px;background:var(--input);border:1px solid var(--accent);border-radius:12px}',
    '.details.show{display:flex}',
    '.details p{margin:0;font-size:11px;color:var(--muted)}',
    '.details input{width:100%;padding:9px 10px;font-size:14px;border:1px solid var(--border);border-radius:8px;background:var(--bg);color:var(--fg)}',
    '.details input:focus{outline:none;border-color:var(--accent)}',
    '.details .d-row{display:flex;gap:8px}',
    '.details button{flex:1;border:0;border-radius:8px;padding:9px;font-size:13px;font-weight:600;cursor:pointer}',
    '.details .d-send{background:var(--accent);color:#fff}',
    '.details .d-skip{background:transparent;color:var(--muted)}',
    '.restart{align-self:center;margin-top:4px;border:1px solid var(--accent);background:transparent;color:var(--accent);border-radius:999px;padding:7px 16px;font-size:13px;font-weight:600;cursor:pointer}',
    '.restart:hover{background:var(--accent);color:#fff}',
    '.mic{border:1px solid var(--border);background:var(--input);color:var(--fg);border-radius:10px;width:42px;flex:none;cursor:pointer;display:none;align-items:center;justify-content:center}',
    '.mic.show{display:flex}',
    '.mic:disabled{opacity:.4;cursor:default}',
    '.mic.live{background:var(--accent);border-color:var(--accent);color:#fff}',
    '.mic svg{width:18px;height:18px}',
    '.vstate{padding:6px 12px;font-size:11px;color:var(--muted);text-align:center;background:var(--bg);flex:none;display:none}',
    '.vstate.show{display:block}',
    '.vstate b{color:var(--accent)}',
    ':host{--accent:#4f46e5;--bg:#fff;--fg:#111827;--bubble:#f3f4f6;--border:#e5e7eb;--muted:#6b7280;--input:#fff}',
    '@media(prefers-color-scheme:dark){:host{--bg:#111827;--fg:#f9fafb;--bubble:#1f2937;--border:#374151;--muted:#9ca3af;--input:#1f2937}}'
  ].join('');

  var style = document.createElement('style');
  style.textContent = CSS;
  root.appendChild(style);

  var wrap = document.createElement('div');
  wrap.innerHTML =
    '<div class="panel" role="dialog" aria-label="Support chat">' +
      '<div class="hdr"><div><h3 data-t>Chat with us</h3><p>Automated assistant</p></div>' +
      '<div class="sp"></div><button class="x" aria-label="Close chat">&times;</button></div>' +
      '<div class="msgs" role="log" aria-live="polite"></div>' +
      '<div class="vstate"></div>' +
      '<div class="pick">' +
        '<p>How would you like to talk to us?</p>' +
        '<button class="pick-voice">' +
          '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
          '<path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/>' +
          '<path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/></svg>' +
          'Talk' +
        '</button>' +
        '<button class="pick-chat">' +
          '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
          '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>' +
          'Type' +
        '</button>' +
      '</div>' +
      '<div class="details">' +
        '<p class="d-note"></p>' +
        '<input class="d-email" type="email" inputmode="email" autocomplete="email" placeholder="Email address" aria-label="Email address">' +
        '<input class="d-phone" type="tel" inputmode="tel" autocomplete="tel" placeholder="Phone number" aria-label="Phone number">' +
        '<div class="d-row">' +
          '<button class="d-skip" type="button">Say it instead</button>' +
          '<button class="d-send" type="button">Send</button>' +
        '</div>' +
      '</div>' +
      '<div class="row">' +
        '<textarea rows="1" placeholder="Type your message…" aria-label="Your message"></textarea>' +
        '<button class="mic" aria-label="Talk instead of typing" title="Talk instead">' +
          '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
          '<path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/>' +
          '<path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/></svg>' +
        '</button>' +
        '<button class="send">Send</button>' +
      '</div>' +
      '<div class="foot">AI-generated responses may be inaccurate.</div>' +
      '<div class="brand">Powered by <a href="https://soundinked.com" target="_blank" rel="noopener noreferrer">SoundInked</a></div>' +
    '</div>' +
    '<button class="launcher" aria-label="Open support chat">' +
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
      '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>' +
      '<span>Chat with us</span></button>';
  root.appendChild(wrap);

  var panel = root.querySelector('.panel');
  var launcher = root.querySelector('.launcher');
  var msgs = root.querySelector('.msgs');
  var input = root.querySelector('textarea');
  var sendBtn = root.querySelector('.send');
  var closeBtn = root.querySelector('.x');
  var micBtn = root.querySelector('.mic');
  var vstate = root.querySelector('.vstate');
  var pick = root.querySelector('.pick');
  var composer = root.querySelector('.row');
  var detailsBox = root.querySelector('.details');

  /** Apply appearance. Called twice: once immediately from data-* so the
   *  launcher is already branded on first paint, then again when the session
   *  returns, filling in only what the tag did not specify. */
  function applyTheme(theme) {
    var accent = cfg.accent || safeColor(theme.accent);
    if (accent) root.host.style.setProperty('--accent', accent);

    var position = cfg.position || theme.position;
    if (position) applyPosition(position);

    var title = cfg.title || theme.title;
    if (title) {
      root.querySelector('[data-t]').textContent = title;
      launcher.querySelector('span').textContent = title;
    }
    if (cfg.placeholder) input.setAttribute('placeholder', cfg.placeholder);
  }

  applyTheme({});  // data-* only, before the network round trip

  document.body ? document.body.appendChild(host)
                : document.addEventListener('DOMContentLoaded', function () { document.body.appendChild(host); });

  // ── Rendering ───────────────────────────────────────────────────────────
  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  /** Escape FIRST, then apply the tiny bit of formatting the chat channel is
   *  allowed to produce. Order matters: doing it the other way round would let
   *  a reply inject markup into the customer's page. */
  function format(text) {
    return esc(text).replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  }

  function addMsg(text, who) {
    var el = document.createElement('div');
    el.className = 'm ' + who;
    if (who === 'a') el.innerHTML = format(text);
    else el.textContent = text;
    msgs.appendChild(el);
    msgs.scrollTop = msgs.scrollHeight;
    return el;
  }

  function typing(on) {
    var existing = root.querySelector('.dots');
    if (!on) { if (existing) existing.remove(); return; }
    if (existing) return;
    var d = document.createElement('div');
    d.className = 'dots';
    d.innerHTML = '<i></i><i></i><i></i>';
    msgs.appendChild(d);
    msgs.scrollTop = msgs.scrollHeight;
  }

  function post(path, body) {
    return fetch(API + '/api/widget/' + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
      // No credentials: these endpoints are deliberately cookie-free, which is
      // what makes the wildcard CORS on them safe.
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) {
          var d = data && data.detail;
          var err = new Error((d && d.message) || 'Something went wrong.');
          // Carried so the caller can distinguish "your session ended" (offer a
          // restart) from a genuine failure (just report it).
          err.code = (d && d.code) || '';
          throw err;
        }
        return data;
      });
    });
  }

  // ── Idle wind-down ──────────────────────────────────────────────────────
  // Timers run only while the panel is OPEN. Someone who minimised the widget
  // may still be reading the page, and closing their conversation out from
  // under them would mean paying for a fresh one when they came back. A
  // genuinely abandoned session is the server sweep's job.

  function clearIdle() {
    if (state.idleTimer) { clearTimeout(state.idleTimer); state.idleTimer = null; }
  }

  function scheduleIdle() {
    clearIdle();
    if (state.closed || !state.token || !state.open) return;
    state.idleTimer = setTimeout(onIdle, cfg.idleSeconds * 1000);
  }

  function onIdle() {
    if (state.closed || !state.token) return;
    if (state.nudges < NUDGE_LIMIT) {
      addMsg(NUDGES[state.nudges] || NUDGES[NUDGES.length - 1], 'a');
      state.nudges++;
      scheduleIdle();
      return;
    }
    addMsg(CLOSING_MESSAGE, 'a');
    endConversation();
  }

  /** Finalise the conversation: tell the server, lock the input, offer a
   *  fresh start. The nudges and this message are canned, so none of it costs
   *  a credit or an LLM call. */
  function endConversation() {
    clearIdle();
    if (state.voiceOn) stopVoice('');
    farewell();
    input.disabled = true;
    sendBtn.disabled = true;
    offerRestart();
  }

  function offerRestart() {
    if (root.querySelector('.restart')) return;
    var btn = document.createElement('button');
    btn.className = 'restart';
    btn.textContent = 'Start a new chat';
    btn.addEventListener('click', restart);
    msgs.appendChild(btn);
    msgs.scrollTop = msgs.scrollHeight;
  }

  function restart() {
    if (state.voiceOn) stopVoice('');
    msgs.innerHTML = '';
    state.token = null;
    state.closed = false;
    state.nudges = 0;
    input.disabled = false;
    sendBtn.disabled = false;
    start();
    input.focus();
  }

  // ── Flow ────────────────────────────────────────────────────────────────
  function open() {
    panel.classList.add('open');
    launcher.style.display = 'none';
    state.open = true;
    if (!state.started) { state.started = true; start(); }
    scheduleIdle();
    setTimeout(function () { input.focus(); }, 50);
  }

  function close() {
    panel.classList.remove('open');
    launcher.style.display = '';
    state.open = false;
    clearIdle();  // minimised, not abandoned
  }

  /** Can this browser actually do voice, whatever the owner configured? */
  function voicePossible() {
    return state.voiceAvailable && !!navigator.mediaDevices && !!window.AudioWorklet;
  }

  // ── Typed contact details, during a spoken call ─────────────────────────
  // Speech-to-text is excellent at conversation and bad at exact strings. A
  // real booking was made against "Raymark.foliorina@gmail.com" — plausible
  // enough that the calendar accepted it, close enough that nobody noticed,
  // and wrong enough that the confirmation reached no one. A phone number
  // mis-heard by one digit fails the same way, silently.
  //
  // So when the assistant needs contact details mid-call, ask for them in
  // WRITING. The conversation carries on either way: this is an offer, not a
  // gate, and ignoring it leaves the call exactly as it was.
  function showDetailsForm(fields, note) {
    if (detailsBox.classList.contains('show')) return;   // never stack
    var wantEmail = fields.indexOf('email') !== -1;
    var wantPhone = fields.indexOf('phone') !== -1;
    detailsBox.querySelector('.d-email').style.display = wantEmail ? '' : 'none';
    detailsBox.querySelector('.d-phone').style.display = wantPhone ? '' : 'none';
    detailsBox.querySelector('.d-note').textContent = note || '';
    detailsBox.classList.add('show');
    setTimeout(function () {
      var first = detailsBox.querySelector(wantEmail ? '.d-email' : '.d-phone');
      if (first) first.focus();
    }, 50);
  }

  function hideDetailsForm() {
    detailsBox.classList.remove('show');
    detailsBox.querySelector('.d-email').value = '';
    detailsBox.querySelector('.d-phone').value = '';
  }

  function submitDetails() {
    var email = detailsBox.querySelector('.d-email').value.trim();
    var phone = detailsBox.querySelector('.d-phone').value.trim();
    if (!email && !phone) return;
    // Catch the obvious typo here rather than letting a booking be made
    // against an address that can never receive anything.
    if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
      detailsBox.querySelector('.d-note').textContent =
        'That email address does not look complete.';
      return;
    }
    if (state.ws && state.ws.readyState === 1) {
      state.ws.send(JSON.stringify({ type: 'contact_details', email: email, phone: phone }));
    }
    hideDetailsForm();
  }

  function showComposer(show) {
    composer.style.display = show ? '' : 'none';
  }

  /** Put the widget into the shape the owner asked for.
   *
   * `both` is the only mode that asks the visitor anything, and it asks ONCE —
   * a chooser that reappears mid-conversation reads as the widget forgetting
   * where it was.
   */
  function applyMode() {
    // Reflect the resolved state onto the host element. The widget's own
    // variables live in a closure, so without this there is no way — from a
    // test, or from a support session on a customer's site — to tell "the
    // owner chose type-only" from "voice was unavailable" from "the mode never
    // arrived". Diagnosing that from the outside cost an afternoon.
    reflectState();
    if (state.mode === 'both' && voicePossible()) {
      pick.classList.add('show');
      showComposer(false);
      return;
    }
    // Voice-only, but this browser cannot do it: a blocked or missing
    // microphone must not leave someone with no way to reach the business, so
    // typing comes back and we say why rather than silently changing the deal.
    if (state.mode === 'voice' && !voicePossible()) {
      chooseChannel('chat');
      setVoiceState('Voice is not supported on this device — chat with us here instead.');
      return;
    }
    chooseChannel(state.mode === 'voice' ? 'voice' : 'chat');
  }

  /** Lock the session to one channel. */
  function reflectState() {
    try {
      host.setAttribute('data-mode', state.mode);
      host.setAttribute('data-channel', state.channel);
      host.setAttribute('data-voice', state.voiceAvailable ? 'available' : 'no');
    } catch (e) { /* never let a debug aid break the widget */ }
  }

  function chooseChannel(channel) {
    state.channel = channel;
    reflectState();
    pick.classList.remove('show');
    if (channel === 'voice') {
      showComposer(true);
      micBtn.classList.add('show');
      input.style.display = 'none';
      sendBtn.style.display = 'none';
      startVoice();
    } else {
      showComposer(true);
      input.style.display = '';
      sendBtn.style.display = '';
      micBtn.classList.remove('show');
      setTimeout(function () { input.focus(); }, 50);
    }
  }

  function start() {
    post('session', { public_key: PUBLIC_KEY }).then(function (data) {
      state.token = data.token;
      applyTheme(data.theme || {});
      state.voiceAvailable = !!data.voice_available;
      state.mode = data.mode === 'voice' || data.mode === 'both' ? data.mode : 'chat';
      applyMode();
      if (data.stores_conversations) {
        root.querySelector('.foot').textContent =
          'AI-generated responses may be inaccurate. This conversation is recorded.';
      }
      addMsg(cfg.greeting || data.greeting || 'Hi! How can I help?', 'a');
      scheduleIdle();
    }).catch(function (err) {
      addMsg(err.message || 'The assistant is unavailable right now.', 'e');
      input.disabled = true;
      sendBtn.disabled = true;
    });
  }

  function send() {
    var text = (input.value || '').trim();
    if (!text || state.sending || !state.token) return;

    addMsg(text, 'u');
    state.nudges = 0;   // they're clearly still here
    clearIdle();
    input.value = '';
    input.style.height = 'auto';
    state.sending = true;
    input.disabled = true;
    sendBtn.disabled = true;
    typing(true);

    post('chat', { token: state.token, message: text }).then(function (data) {
      typing(false);
      addMsg(data.reply, 'a');
      // The assistant decided the conversation is finished (visitor said
      // goodbye, or asked to close). Show the farewell, then close for real —
      // the server has already ended the session, so leaving the composer live
      // would just 401 on the next message. Also stops the idle timer, which
      // used to ask "Are you still there?" straight after a goodbye.
      if (data.ended) {
        state.closed = true;
        clearIdle();
        input.disabled = true;
        sendBtn.disabled = true;
        stopVoice();
        offerRestart();
      }
    }).catch(function (err) {
      typing(false);
      addMsg(err.message || 'Sorry — something went wrong.', 'e');
      // The session died server-side (expired, or swept). Nothing the visitor
      // types will work until they get a new one, so say so with a button
      // rather than letting them retype into a dead conversation.
      if (err.code === 'session_expired' || err.code === 'invalid_token') {
        state.closed = true;
        clearIdle();
        input.disabled = true;
        sendBtn.disabled = true;
        offerRestart();
      }
    }).then(function () {
      if (state.closed) { state.sending = false; return; }
      state.sending = false;
      input.disabled = false;
      sendBtn.disabled = false;
      if (state.open) input.focus();
      scheduleIdle();
    });
  }

  // ── Voice ───────────────────────────────────────────────────────────────
  // Strictly an ADDITION to text chat, never a replacement. Voice needs a
  // scarce AssemblyAI streaming session and paid TTS; text needs neither. So
  // every voice failure — no permission, at capacity, owner out of credits —
  // silently leaves the visitor with a working chat box rather than an error.

  /** Run a teardown step that may legitimately fail (already closed, already
   *  stopped). Logged at debug rather than swallowed: on a customer's site
   *  that is the difference between a mystery and a one-line explanation. */
  function safely(fn) {
    try { fn(); } catch (err) { console.debug('[SoundInked] cleanup step skipped:', err); }
  }

  function setVoiceState(text, live) {
    vstate.innerHTML = text ? text : '';
    vstate.classList.toggle('show', !!text);
    micBtn.classList.toggle('live', !!live);
    msgs.scrollTop = msgs.scrollHeight;
  }

  function showMicButton() {
    if (!state.voiceAvailable) return;
    micBtn.classList.add('show');
  }

  /** Why the microphone would not start, in words that suggest the right fix.
   *
   * The browser distinguishes these and we used to flatten all of them to
   * "Microphone blocked", which is wrong for most of them and actively
   * misleading for the commonest: someone with NO microphone was sent hunting
   * through permission settings for a permission that does not exist.
   */
  function micErrorMessage(err) {
    var name = (err && err.name) || '';
    if (name === 'NotFoundError' || name === 'DevicesNotFoundError' ||
        name === 'OverconstrainedError') {
      return 'No microphone detected — chat with us here instead.';
    }
    if (name === 'NotAllowedError' || name === 'PermissionDeniedError' ||
        name === 'SecurityError') {
      return 'Microphone access was blocked — chat with us here instead, ' +
             'or allow the microphone and reopen this chat.';
    }
    if (name === 'NotReadableError' || name === 'TrackStartError') {
      // Almost always another app holding the device.
      return 'Your microphone is in use by another app — chat with us here instead.';
    }
    return 'Voice is not available right now — chat with us here instead.';
  }

  async function startVoice() {
    // Guard SYNCHRONOUSLY. Checking state.voiceOn alone is not enough: it is
    // only set after getUserMedia and the socket, so a second click during the
    // permission prompt sails past it and starts a whole second session —
    // second microphone, second socket, second stream of replies. Reported as
    // the voice overlapping itself, and it also burns one of the owner's
    // streaming slots for nothing.
    if (state.voiceOn || state.voiceStarting || !state.token) return;
    state.voiceStarting = true;
    try {
      await beginVoice();
    } finally {
      state.voiceStarting = false;
    }
  }

  async function beginVoice() {
    setVoiceState('Starting…');

    // Ask for the mic FIRST. Opening a socket we then can't feed would burn a
    // streaming slot and the owner's capacity for nothing.
    try {
      state.micStream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }
      });
    } catch (err) {
      // On a voice-only widget the text box is hidden, so "type instead" would
      // be pointing at nothing — bring it back before saying it. A microphone
      // that will not start must never leave someone with no way to reach the
      // business.
      chooseChannel('chat');
      setVoiceState(micErrorMessage(err));
      micBtn.classList.remove('show');   // it will not work; stop offering it
      console.warn('[SoundInked] mic unavailable:', err && err.name, err);
      return;
    }

    var proto = API.indexOf('https') === 0 ? 'wss' : 'ws';
    var wsUrl = proto + '://' + API.replace(/^https?:\/\//, '') +
                '/ws/widget-voice?token=' + encodeURIComponent(state.token);

    var ws;
    try {
      ws = new WebSocket(wsUrl);
    } catch (err) {
      console.warn('[SoundInked] could not open the voice socket:', err);
      stopVoice('Voice is unavailable — keep typing.');
      return;
    }
    state.ws = ws;
    ws.binaryType = 'arraybuffer';

    // safely() keeps a malformed frame from throwing inside the socket handler,
    // where an unhandled error would kill the conversation silently.
    ws.onmessage = function (event) {
      if (typeof event.data !== 'string') return;   // binary frames aren't ours
      safely(function () { handleVoiceMessage(JSON.parse(event.data)); });
    };

    function handleVoiceMessage(data) {
      if (!data || !data.type) return;
      if (data.type === 'ready') {
        setVoiceState('<b>Listening…</b> speak now', true);
      } else if (data.type === 'turn_state') {
        var mine = data.state === 'user_turn';
        state.agentSpeaking = !mine;
        // The mic is muted server-side for the whole agent turn, so say so —
        // otherwise people talk over it and wonder why nothing happened.
        // Once voice has degraded there is no audio coming, so "Speaking…"
        // would be a lie that has someone waiting for a sound that never
        // arrives; it is a pause for thought, and it should say so.
        setVoiceState(
          mine ? '<b>Listening…</b> speak now'
               : (state.voiceDegraded ? 'Typing a reply…' : 'Speaking…'),
          true
        );
      } else if (data.type === 'partial_user') {
        setVoiceState('<b>' + esc(data.text || '') + '</b>', true);
      } else if (data.type === 'transcript_user') {
        addMsg(data.text, 'u');
        state.nudges = 0;
      } else if (data.type === 'agent_reply' || data.type === 'agent_filler') {
        addMsg(data.text, 'a');
      } else if (data.type === 'agent_audio') {
        playAudio(data.audio_b64);
      } else if (data.type === 'session_ending') {
        // The server is winding a silent session down. Say why, so the close
        // reads as intended rather than as a dropped connection.
        state.finishing = true;
        setVoiceState('Voice ended — no one was speaking. Tap the mic to talk again.', false);
      } else if (data.type === 'request_details') {
        showDetailsForm(data.fields || ['email'], data.message || '');
      } else if (data.type === 'voice_degraded') {
        // Speech synthesis broke, but the conversation has NOT. The reply text
        // is still arriving and the mic still works, so the session deliberately
        // stays open — closing it would throw away a working chat and lose the
        // history. Said once: repeating it every turn would be its own noise.
        if (!state.voiceDegraded) {
          state.voiceDegraded = true;
          addMsg(data.message ||
            "My voice isn't working right now, so I'll reply in text from here. " +
            'You can keep speaking or type — I can still hear you.', 'a');
        }
        setVoiceState('<b>Listening…</b> speak now · replies in text', true);
      } else if (data.type === 'voice_unavailable') {
        stopVoice(data.reason === 'busy'
          ? 'Voice is busy right now — keep typing.'
          : 'Voice is unavailable — keep typing.');
      } else if (data.type === 'error') {
        addMsg(data.message || 'Something went wrong.', 'e');
      }
    }

    ws.onerror = function () { if (!state.finishing) stopVoice('Voice stopped — keep typing.'); };
    ws.onclose = function () {
      if (!state.voiceOn) return;
      // Preserve an explanation the server already gave (idle close).
      var note = state.finishing ? '' : 'Voice ended.';
      stopVoice(note);
    };

    ws.onopen = async function () {
      try {
        var Ctx = window.AudioContext || window.webkitAudioContext;
        state.audioCtx = new Ctx();
        var blobUrl = URL.createObjectURL(
          new Blob([PCM_WORKLET], { type: 'application/javascript' })
        );
        await state.audioCtx.audioWorklet.addModule(blobUrl);
        URL.revokeObjectURL(blobUrl);

        var source = state.audioCtx.createMediaStreamSource(state.micStream);
        var node = new AudioWorkletNode(state.audioCtx, 'pcm-processor', {
          processorOptions: { inputRate: state.audioCtx.sampleRate }
        });
        node.port.onmessage = function (e) {
          if (ws.readyState === 1 && !state.agentSpeaking) ws.send(e.data);
        };
        source.connect(node);
        state.worklet = node;
        state.voiceOn = true;
        micBtn.setAttribute('aria-label', 'Stop talking');
        clearIdle();     // the idle nudges are for a silent TEXT chat
      } catch (err) {
        console.warn('[SoundInked] audio setup failed:', err);
        stopVoice('Voice could not start — keep typing.');
      }
    };
  }

  // A reply arrives as SEVERAL clips now — the first sentence, then the rest —
  // so the caller hears something in under a second instead of waiting for the
  // whole answer to be synthesized and transferred. They must play strictly in
  // order: firing each one on arrival plays them on top of each other, which is
  // worse than the silence it was meant to fix.
  var audioQueue = [];
  var audioPlaying = false;

  function playAudio(b64) {
    if (!b64) return;
    audioQueue.push(b64);
    if (!audioPlaying) playNextAudio();
  }

  function playNextAudio() {
    var b64 = audioQueue.shift();
    if (!b64) { audioPlaying = false; return; }
    audioPlaying = true;
    try {
      var bin = atob(b64);
      var bytes = new Uint8Array(bin.length);
      for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      var url = URL.createObjectURL(new Blob([bytes], { type: 'audio/wav' }));
      var audio = new Audio(url);
      // ONCE per clip, whichever of these fires. All three are wired so a bad
      // clip cannot strand the rest of the sentence — but without the latch,
      // two of them firing (a rejected play() that also raises onerror) runs
      // the drain twice, two clips start together, and the caller hears the
      // assistant talking over itself. Reported as "double voice".
      var advanced = false;
      var next = function () {
        if (advanced) return;
        advanced = true;
        URL.revokeObjectURL(url);   // or a long call leaks every clip it played
        playNextAudio();
      };
      audio.onended = next;
      audio.onerror = next;
      audio.play().catch(function () {
        // Autoplay blocked; the text is shown anyway. Keep draining so a later
        // clip is not left waiting on a click that will not come.
        next();
      });
    } catch (e) {
      console.warn('[SoundInked] playback failed:', e);
      playNextAudio();
    }
  }

  function clearAudioQueue() {
    audioQueue.length = 0;
    audioPlaying = false;
  }

  /** Graceful stop: stop LISTENING, but let the assistant answer what it
   *  already heard.
   *
   *  AssemblyAI only finalises a turn after a pause, so tearing the socket down
   *  the instant the mic is switched off threw away the last thing said — from
   *  the visitor's side the assistant simply ignored them. The server drains
   *  the pending turn (drain_final_turn) and we keep the socket open until the
   *  reply lands, bounded so a stuck turn cannot hold the mic hostage. */
  function finishVoice() {
    if (!state.voiceOn) return;
    state.finishing = true;

    // Stop capturing immediately — the light must go out when they click it.
    safely(function () { if (state.worklet) state.worklet.disconnect(); });
    safely(function () { if (state.micStream) state.micStream.getTracks().forEach(function (t) { t.stop(); }); });
    state.worklet = state.micStream = null;
    micBtn.classList.remove('live');
    setVoiceState('Finishing…', false);

    safely(function () {
      if (state.ws && state.ws.readyState === 1) state.ws.send(JSON.stringify({ type: 'stop' }));
    });

    // The server closes once the turn is delivered; this is the backstop.
    state.finishTimer = setTimeout(function () { stopVoice(''); }, 20000);
  }

  function stopVoice(message) {
    clearAudioQueue();
    hideDetailsForm();
    state.voiceStarting = false;
    if (state.finishTimer) { clearTimeout(state.finishTimer); state.finishTimer = null; }
    state.finishing = false;
    state.voiceOn = false;
    state.agentSpeaking = false;
    // Cleared so a fresh session starts optimistic: TTS may well be working
    // again by the time they tap the mic, and a stale flag would leave the new
    // call permanently labelled "replies in text".
    state.voiceDegraded = false;
    micBtn.setAttribute('aria-label', 'Talk instead of typing');
    safely(function () { if (state.ws && state.ws.readyState === 1) state.ws.send(JSON.stringify({ type: 'stop' })); });
    safely(function () { if (state.ws) state.ws.close(); });
    safely(function () { if (state.worklet) state.worklet.disconnect(); });
    safely(function () { if (state.micStream) state.micStream.getTracks().forEach(function (t) { t.stop(); }); });
    safely(function () { if (state.audioCtx) state.audioCtx.close(); });
    state.ws = state.worklet = state.micStream = state.audioCtx = null;
    // A voice-only widget hides the text box while the call is up. When the
    // call ends — hung up, dropped, out of capacity — leaving it hidden would
    // strand the visitor with nothing to click and nothing to type, so give
    // typing back rather than ending the conversation on their behalf.
    if (state.channel === 'voice' && !state.closed) {
      input.style.display = '';
      sendBtn.style.display = '';
    }
    setVoiceState(message || '', false);
    scheduleIdle();
  }

  // ── Events ──────────────────────────────────────────────────────────────
  micBtn.addEventListener('click', function () {
    if (state.voiceOn) finishVoice();
    else startVoice();
  });

  launcher.addEventListener('click', open);
  root.querySelector('.pick-voice').addEventListener('click', function () {
    chooseChannel('voice');
  });
  root.querySelector('.pick-chat').addEventListener('click', function () {
    chooseChannel('chat');
  });
  detailsBox.querySelector('.d-send').addEventListener('click', submitDetails);
  detailsBox.querySelector('.d-skip').addEventListener('click', hideDetailsForm);
  detailsBox.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); submitDetails(); }
  });
  closeBtn.addEventListener('click', close);
  sendBtn.addEventListener('click', send);

  input.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
  });
  input.addEventListener('input', function () {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 96) + 'px';
  });
  root.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && state.open) close();
  });

  // Tell the server the conversation is over so an opted-in transcript is saved
  // promptly. Best-effort only — most visitors just close the tab, which is why
  // the server also sweeps idle sessions rather than trusting this.
  function farewell() {
    if (!state.token || state.closed) return;
    state.closed = true;
    // Release the streaming slot immediately rather than waiting for the
    // socket to time out — it is a scarce shared resource.
    safely(function () { if (state.ws) state.ws.close(); });
    var url = API + '/api/widget/close';
    var body = JSON.stringify({ token: state.token });

    // text/plain is CORS-SAFELISTED, so this goes out as a simple request with
    // no preflight. With application/json the browser must preflight first, and
    // a preflight started while the page is unloading is routinely abandoned —
    // in production the close call never arrived at all, not even as an OPTIONS.
    // The server parses the body itself rather than relying on Content-Type.
    var blob = new Blob([body], { type: 'text/plain;charset=UTF-8' });
    var sent = false;
    try {
      sent = !!(navigator.sendBeacon && navigator.sendBeacon(url, blob));
    } catch (beaconErr) {
      console.debug('[SoundInked] sendBeacon refused:', beaconErr);
    }
    if (sent) return;

    // sendBeacon refuses when its queue is full, and is missing on older
    // browsers. keepalive lets this outlive the page too.
    try {
      fetch(url, {
        method: 'POST',
        body: body,
        headers: { 'Content-Type': 'text/plain;charset=UTF-8' },
        keepalive: true
      });
    } catch (fetchErr) {
      // Nothing left to try. The server-side sweep closes abandoned sessions,
      // so the conversation is still finalised — just later.
      console.debug('[SoundInked] close fetch failed:', fetchErr);
    }
  }
  window.addEventListener('pagehide', farewell);
  window.addEventListener('beforeunload', farewell);

  // data-open="true": start expanded. Useful when testing, and for pages whose
  // whole purpose is the assistant. Off by default — opening uninvited on a
  // real business's homepage is obnoxious.
  if (cfg.autoOpen) {
    if (document.body) open();
    else document.addEventListener('DOMContentLoaded', open);
  }
})();
