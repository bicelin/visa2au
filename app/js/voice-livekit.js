/* Visa2AU voice widget — LiveKit lane (default), WebRTC.
   Loaded lazily by window.__loadVoice() because /api/voice-status names this
   file as the lane's adapter. Contract: __v2auVoiceStart/Stop, #voice-fab,
   #v2au-voice-panel, navigate_website as a client tool.

   Interface (v2, corporate theme): navy #1A2744 panel, cobalt #1E6BBB actions,
   gold #F0A000 highlights, burnt ochre #C1622B for mute/hang-up. Header with
   live status + call timer, live chat transcript (bubbles, in-place partial
   updates), animated waveform, thinking indicator, mute + hang-up controls.

   WebRTC (LiveKit) does real acoustic echo cancellation in the browser, so —
   unlike /js/voice.js and /js/voice-el.js — there is NO hand-rolled
   half-duplex mic gate here: the caller can genuinely talk over the agent.

   Speaking states come from the SDK's ParticipantEvent.IsSpeakingChanged
   (per participant, args: (speaking:boolean)) — the room-level
   "SpeakingChanged" event does not exist in livekit-client 2.x, which is why
   a naive room-level listener never fires. "Thinking" is derived: the user
   stopped speaking and the agent has not started yet (15 s window).

   Transport: token from /api/voice-livekit-token (minted server-side with the
   LiveKit API secret). The agent worker joins the same room and runs the
   V2AU secretary.
*/
(function () {
  'use strict';
  var VENDOR = '/js/vendor/livekit-client.umd.js';
  var room = null, active = false, connecting = false, sdk = null, audioEl = null;
  var els = {}, CALL_LANG = 'en', TOKEN_ENDPOINT = '/api/voice-livekit-token';

  /* ---------------- corporate theme ---------------- */
  var CSS = [
    '#v2au-voice-panel{position:fixed;bottom:88px;left:20px;z-index:60;width:min(340px,calc(100vw - 32px));',
    'background:#1A2744;color:#E8F0FA;border:1px solid rgba(240,160,0,.30);border-radius:16px;',
    'box-shadow:0 16px 48px rgba(6,12,28,.55);font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;overflow:hidden}',
    '.v2au-hd{display:flex;align-items:center;gap:10px;padding:12px 12px 10px 14px;background:linear-gradient(180deg,#243352 0%,#1A2744 100%);border-bottom:1px solid rgba(240,160,0,.30)}',
    '.v2au-av{width:34px;height:34px;border-radius:50%;flex:none;background:radial-gradient(circle at 30% 28%,#F0A000 0%,#C1622B 90%);display:flex;align-items:center;justify-content:center;box-shadow:0 0 0 2px rgba(240,160,0,.35)}',
    '.v2au-av svg{width:17px;height:17px;fill:#1A2744}',
    '.v2au-hd-mid{flex:1;min-width:0}',
    '.v2au-title{font-size:13px;font-weight:700;letter-spacing:.02em;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '.v2au-status{display:flex;align-items:center;gap:6px;font-size:11px;color:#9fb2d1;margin-top:1px}',
    '.v2au-dot{width:8px;height:8px;border-radius:50%;background:#5b6b7f;flex:none;transition:background .15s,box-shadow .15s}',
    '.st-connecting .v2au-dot{background:#E8F0FA;animation:v2au-pulse 1.1s ease-in-out infinite}',
    '.st-listening .v2au-dot{background:#1E6BBB;box-shadow:0 0 0 3px rgba(30,107,187,.22)}',
    '.st-you .v2au-dot{background:#4ade80;box-shadow:0 0 0 3px rgba(74,222,128,.22)}',
    '.st-agent .v2au-dot{background:#F0A000;box-shadow:0 0 0 3px rgba(240,160,0,.25)}',
    '.st-thinking .v2au-dot{background:#C1622B;animation:v2au-pulse 1.1s ease-in-out infinite}',
    '.st-muted .v2au-dot{background:#8a93a6}',
    '.st-ended .v2au-dot{background:#5b6b7f}',
    '@keyframes v2au-pulse{0%,100%{opacity:1}50%{opacity:.35}}',
    '#v2au-voice-timer{font-size:12px;font-weight:600;font-variant-numeric:tabular-nums;color:#F0A000;min-width:34px;text-align:right}',
    '.v2au-x{background:none;border:none;color:#9fb2d1;font-size:15px;cursor:pointer;padding:2px 6px;line-height:1;border-radius:6px}',
    '.v2au-x:hover{color:#fff;background:rgba(255,255,255,.10)}',
    '.v2au-chat{padding:10px 14px 8px;max-height:212px;min-height:64px;overflow-y:auto;display:flex;flex-direction:column;gap:6px;scroll-behavior:smooth}',
    '.v2au-hint{font-size:10.5px;color:#8fa2c4;opacity:.85;margin:0 2px 2px;font-style:italic}',
    '.v2au-bub{max-width:86%;padding:7px 11px;border-radius:12px;font-size:12.5px;line-height:1.45;animation:v2au-in .18s ease-out;word-wrap:break-word}',
    '.v2au-bub.agent{align-self:flex-start;background:#243352;border-bottom-left-radius:4px}',
    '.v2au-bub.user{align-self:flex-end;background:#1E6BBB;border-bottom-right-radius:4px;color:#fff}',
    '.v2au-bub-l{display:block;font-size:9.5px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;opacity:.65;margin-bottom:2px}',
    '@keyframes v2au-in{from{opacity:0;transform:translateY(3px)}to{opacity:1;transform:none}}',
    '.v2au-typing{display:none;align-self:flex-start;gap:4px;padding:8px 12px;background:#243352;border-radius:12px;border-bottom-left-radius:4px}',
    '.st-thinking .v2au-typing{display:flex}',
    '.v2au-typing i{width:5px;height:5px;border-radius:50%;background:#F0A000;animation:v2au-typ 1s ease-in-out infinite}',
    '.v2au-typing i:nth-child(2){animation-delay:.18s}',
    '.v2au-typing i:nth-child(3){animation-delay:.36s}',
    '@keyframes v2au-typ{0%,100%{transform:translateY(0);opacity:.5}50%{transform:translateY(-3px);opacity:1}}',
    '.v2au-ctl{display:flex;align-items:center;justify-content:center;gap:16px;padding:10px 14px 14px;border-top:1px solid rgba(255,255,255,.08)}',
    '.v2au-btn{width:46px;height:46px;border-radius:50%;border:1.5px solid rgba(255,255,255,.25);background:#243352;color:#E8F0FA;cursor:pointer;display:flex;align-items:center;justify-content:center;transition:transform .12s,background .15s,border-color .15s,opacity .15s;flex:none}',
    '.v2au-btn:hover{transform:scale(1.06);border-color:rgba(240,160,0,.55)}',
    '.v2au-btn svg{width:20px;height:20px;fill:currentColor}',
    '.v2au-btn .v2au-slash{display:none;stroke:currentColor;stroke-width:2.4;fill:none}',
    '.v2au-btn.muted{background:#E8F0FA;border-color:#E8F0FA;color:#C1622B}',
    '.v2au-btn.muted .v2au-slash{display:block}',
    '.v2au-btn:disabled{opacity:.35;cursor:default;transform:none}',
    '.v2au-hang{width:52px;height:52px;background:#C1622B;border-color:#C1622B;color:#fff}',
    '.v2au-hang:hover{background:#A9521F;border-color:#A9521F}',
    '.v2au-wave{display:flex;align-items:flex-end;gap:2.5px;height:15px;width:26px;flex:none;color:#3a4a6b}',
    '.v2au-wave i{width:3px;border-radius:2px;background:currentColor;height:4px;transition:color .2s}',
    '.st-you .v2au-wave{color:#4ade80}',
    '.st-agent .v2au-wave{color:#F0A000}',
    '.st-you .v2au-wave i,.st-agent .v2au-wave i{animation:v2au-wave .9s ease-in-out infinite}',
    '.v2au-wave i:nth-child(2){animation-delay:.14s}.v2au-wave i:nth-child(3){animation-delay:.28s}.v2au-wave i:nth-child(4){animation-delay:.42s}.v2au-wave i:nth-child(5){animation-delay:.56s}',
    '@keyframes v2au-wave{0%,100%{height:4px}50%{height:15px}}',
    '.v2au-end{display:none;padding:10px 14px 12px;background:rgba(240,160,0,.10);border-top:1px solid rgba(240,160,0,.28)}',
    '.st-ended .v2au-end{display:block}',
    '.v2au-end p{font-size:12px;color:#E8F0FA;margin:0 0 8px}',
    '.v2au-end-btn{font-size:12px;font-weight:600;padding:7px 18px;border-radius:8px;border:1px solid #F0A000;background:transparent;color:#F0A000;cursor:pointer}',
    '.v2au-end-btn:hover{background:rgba(240,160,0,.14)}',
    '@media(max-width:480px){#v2au-voice-panel{left:12px;right:12px;width:auto;bottom:80px}.v2au-chat{max-height:170px}}'
  ].join('\n');

  var MIC_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 15a3 3 0 0 0 3-3V6a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3z"/><path d="M18 11a6 6 0 0 1-12 0H4a8 8 0 0 0 7 7.94V21h2v-2.06A8 8 0 0 0 20 12h-2z"/><line class="v2au-slash" x1="4" y1="3" x2="20" y2="21"/></svg>';
  var HANG_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 9c-1.6 0-3.15.25-4.6.72v3.1c0 .4-.23.74-.56.9-.98.49-1.87 1.12-2.66 1.85-.18.18-.43.28-.7.28-.28 0-.53-.11-.71-.29L.29 13.08c-.18-.17-.29-.42-.29-.7 0-.28.11-.53.29-.71C3.34 8.78 7.46 7 12 7s8.66 1.78 11.71 4.67c.18.18.29.43.29.71 0 .28-.11.53-.29.7l-2.48 2.48c-.18.18-.43.29-.71.29-.27 0-.52-.1-.7-.28-.79-.74-1.68-1.36-2.66-1.85-.33-.16-.56-.5-.56-.9v-3.1C15.15 9.25 13.6 9 12 9z"/></svg>';
  var AV_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 14a3 3 0 0 0 3-3V6a3 3 0 1 0-6 0v5a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z"/></svg>';

  function ui() {
    if (els.panel) return;
    var st = document.getElementById('v2au-voice-style');
    if (!st) {
      st = document.createElement('style');
      st.id = 'v2au-voice-style';
      st.textContent = CSS;
      document.head.appendChild(st);
    }
    var p = document.createElement('div');
    p.id = 'v2au-voice-panel';
    p.className = 'st-idle';
    p.setAttribute('role', 'dialog');
    p.setAttribute('aria-label', 'Visa2AU voice assistant');
    p.innerHTML =
      '<div class="v2au-hd">' +
      '<div class="v2au-av" aria-hidden="true">' + AV_SVG + '</div>' +
      '<div class="v2au-hd-mid">' +
      '<div class="v2au-title">Visa2AU Voice</div>' +
      '<div class="v2au-status" aria-live="polite"><span class="v2au-dot" aria-hidden="true"></span><span id="v2au-voice-state">Idle</span></div>' +
      '</div>' +
      '<span id="v2au-voice-timer" aria-hidden="true">0:00</span>' +
      '<button id="v2au-voice-x" class="v2au-x" aria-label="Close voice panel">✕</button></div>' +
      '<div class="v2au-chat" id="v2au-voice-chat">' +
      '<div class="v2au-hint">Keep browsing — the call stays open. You can talk over the assistant.</div>' +
      '<div class="v2au-typing" aria-hidden="true"><i></i><i></i><i></i></div>' +
      '</div>' +
      '<div class="v2au-ctl">' +
      '<button id="v2au-voice-mute" class="v2au-btn" aria-label="Mute microphone" aria-pressed="false" title="Mute">' + MIC_SVG + '</button>' +
      '<button id="v2au-voice-hang" class="v2au-btn v2au-hang" aria-label="Hang up" title="Hang up">' + HANG_SVG + '</button>' +
      '<div class="v2au-wave" id="v2au-wave" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></div></div>' +
      '<div class="v2au-end" id="v2au-voice-end"><p id="v2au-voice-end-txt"></p><button id="v2au-voice-endclose" class="v2au-end-btn">Close</button></div>';
    document.body.appendChild(p);
    els.panel = p;
    els.chat = document.getElementById('v2au-voice-chat');
    els.state = document.getElementById('v2au-voice-state');
    els.timer = document.getElementById('v2au-voice-timer');
    els.end = document.getElementById('v2au-voice-end');
    els.endTxt = document.getElementById('v2au-voice-end-txt');
    els.mute = document.getElementById('v2au-voice-mute');
    els.hang = document.getElementById('v2au-voice-hang');
    document.getElementById('v2au-voice-x').addEventListener('click', dismiss);
    els.mute.addEventListener('click', toggleMute);
    els.hang.addEventListener('click', stop);
    document.getElementById('v2au-voice-endclose').addEventListener('click', dismiss);
    audioEl = document.createElement('audio');
    audioEl.autoplay = true; audioEl.playsInline = true;
    audioEl.setAttribute('aria-hidden', 'true');
    document.body.appendChild(audioEl);
  }

  /* ---------------- status state machine ----------------
     States: idle | connecting | listening | you | agent | thinking | muted | ended.
     "thinking" = the user stopped speaking and the agent has not started yet
     (a 15 s window; the honest approximation of a speech-to-speech model
     reasoning — the platform does not expose a thinking signal). */
  var st = 'idle', agentTalking = false, localTalking = false, userSpoke = false,
      lastLocalStopAt = 0, muted = false;
  var ST_TXT = {
    idle: 'Idle', connecting: 'Connecting…', listening: 'Listening',
    you: 'You are speaking', agent: 'Assistant is speaking',
    thinking: 'Thinking…', muted: 'Muted — mic off', ended: 'Call ended'
  };
  function applySt(s) {
    if (!els.panel) return;
    els.panel.className = 'st-' + s;
    if (els.state) els.state.textContent = ST_TXT[s] || s;
    if (els.mute) {
      els.mute.classList.toggle('muted', muted);
      els.mute.setAttribute('aria-pressed', muted ? 'true' : 'false');
    }
    if (els.hang) els.hang.disabled = !active;
    if (!els.mute.disabled && (!active && s !== 'ended')) els.mute.disabled = !active;
    else if (els.mute) els.mute.disabled = !active;
  }
  function refresh() {
    if (!active) st = connecting ? 'connecting' : 'ended';
    else if (muted) st = 'muted';
    else if (localTalking) st = 'you';
    else if (agentTalking) st = 'agent';
    else if (userSpoke && Date.now() - lastLocalStopAt < 15000) st = 'thinking';
    else st = 'listening';
    applySt(st);
  }

  /* ---------------- call timer ---------------- */
  var startedAt = 0, timerId = null;
  function fmt(sec) {
    sec = Math.max(0, Math.floor(sec));
    var m = Math.floor(sec / 60), s = sec % 60;
    return m + ':' + (s < 10 ? '0' : '') + s;
  }
  function tick() {
    if (!els.timer) return;
    if (startedAt) els.timer.textContent = fmt((Date.now() - startedAt) / 1000);
    refresh(); // lets "thinking" expire on its own
  }
  function startTimer() {
    startedAt = Date.now(); tick();
    if (timerId) clearInterval(timerId);
    timerId = setInterval(tick, 1000);
  }
  function stopTimer() { if (timerId) { clearInterval(timerId); timerId = null; } }

  /* ---------------- live chat ----------------
     Transcriptions arrive in partials (the same sentence re-reported as it
     grows). While the same speaker keeps talking, update the last bubble in
     place; a bubble that is no longer the last child (the other speaker has
     since replied) is closed and a new one is opened. */
  var lastBub = {};
  function chat(who, text) {
    if (!els.chat) return;
    var box = els.chat;
    var el = lastBub[who];
    var fresh = !el || el.parentNode !== box || el.nextSibling !== null;
    if (fresh) {
      el = document.createElement('div');
      el.className = 'v2au-bub ' + who;
      var l = document.createElement('span');
      l.className = 'v2au-bub-l';
      l.textContent = who === 'agent' ? 'Assistant' : 'You';
      el.appendChild(l);
      el.appendChild(document.createElement('span'));
      box.appendChild(el);
    }
    lastBub[who] = el;
    lastBub[who === 'agent' ? 'user' : 'agent'] = null;
    el.lastChild.textContent = text;
    box.scrollTop = box.scrollHeight;
  }

  /* ---------------- speaking detection ---------------- */
  function bindSpk(p, isLocal) {
    try {
      p.on(sdk.ParticipantEvent.IsSpeakingChanged, function (sp) {
        if (isLocal) {
          localTalking = !!sp;
          if (sp) userSpoke = true;
          else lastLocalStopAt = Date.now();
        } else {
          var any = false;
          try {
            room.remoteParticipants.forEach(function (rp) { if (rp.isSpeaking) any = true; });
          } catch (e) {}
          agentTalking = any;
        }
        refresh();
      });
    } catch (e) {}
  }

  /* ---------------- language ---------------- */
  function lang() {
    var l = (document.documentElement.lang || 'en').toLowerCase();
    return l.indexOf('ru') === 0 ? 'ru' : l.indexOf('fr') === 0 ? 'fr' : 'en';
  }

  function loadSdk() {
    if (sdk) return Promise.resolve(sdk);
    return new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = VENDOR;
      s.onload = function () {
        sdk = window.LivekitClient || window.LiveKitClient || null;
        sdk ? resolve(sdk) : reject(new Error('LivekitClient global missing'));
      };
      s.onerror = function () { reject(new Error('vendor load failed')); };
      document.body.appendChild(s);
    });
  }

  // ---- Turnstile gate -------------------------------------------------
  // /api/voice-livekit-token fails closed, so every join needs a fresh
  // Turnstile token. Loaded lazily: only the contact page ships the
  // Turnstile script tag, and this widget runs on every page.
  //
  // Turnstile no longer accepts size:"invisible" — it throws "Invalid value
  // for parameter size, expected compact, flexible, or normal" inside its
  // own promise, so neither callback fires and the promise never settles
  // (the widget would sit on "Connecting…" forever). A valid size plus
  // appearance:"interaction-only" is the supported invisible-equivalent,
  // and the timeout guarantees a widget that cannot render on this host
  // never strands the caller.
  var TS_SITEKEY = '0x4AAAAAAD7N29OX-I7FesJ5';
  function turnstileToken() {
    return new Promise(function (resolve, reject) {
      var settled = false;
      function done(v) { if (!settled) { settled = true; resolve(v); } }
      function fail(e) { if (!settled) { settled = true; reject(e); } }
      var timer = setTimeout(function () { fail(new Error('turnstile timeout')); }, 8000);
      function render() {
        var box = document.createElement('div');
        box.style.display = 'none';
        document.body.appendChild(box);
        try {
          window.turnstile.render(box, {
            sitekey: TS_SITEKEY,
            size: 'flexible',
            appearance: 'interaction-only',
            callback: function (t) { clearTimeout(timer); done(t); },
            'error-callback': function () { clearTimeout(timer); fail(new Error('turnstile')); }
          });
        } catch (e) { clearTimeout(timer); fail(e); }
      }
      if (window.turnstile) return render();
      var s = document.createElement('script');
      s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
      s.async = true; s.defer = true;
      s.onload = render;
      s.onerror = function () { clearTimeout(timer); fail(new Error('turnstile load failed')); };
      document.head.appendChild(s);
    });
  }

  async function getSession(l) {
    // A Turnstile widget that cannot render on this hostname must not strand
    // the caller: fall back to a mint with no token and let the server
    // decide. The server only accepts a tokenless mint while
    // TURNSTILE_OPTIONAL=true, so this cannot bypass a live gate.
    var cf = '';
    try { cf = await turnstileToken(); } catch (e) { cf = ''; }
    var r = await fetch(TOKEN_ENDPOINT + '?lang=' + encodeURIComponent(l) +
      (cf ? '&cf_token=' + encodeURIComponent(cf) : ''));
    if (!r.ok) throw new Error('auth');
    var d = await r.json();
    if (!d.url || !d.token) throw new Error('auth');
    return d;
  }

  /* ---------------- soft navigation (call survives browsing) ---------------- */
  function isInternalPage(a) {
    var href = a.getAttribute('href') || '';
    if (!href || href[0] === '#') return false;
    if (/^(mailto:|tel:|javascript:|data:)/i.test(href)) return false;
    if (a.target === '_blank' || a.hasAttribute('download')) return false;
    try {
      var u = new URL(href, location.href);
      if (u.origin !== location.origin) return false;
      if (u.pathname.indexOf('/api/') === 0 || u.pathname.indexOf('/.well-known') === 0) return false;
      if (/\.(json|xml|txt|md|png|jpe?g|svg|webp|avif|pdf|zip|css|js)$/i.test(u.pathname)) return false;
      return true;
    } catch (e) { return false; }
  }

  function tell(path) {
    // data-channel note so the worker knows what the caller is looking at
    try {
      if (room && sdk && room.localParticipant) {
        room.localParticipant.publishData(
          new TextEncoder().encode(JSON.stringify({ type: 'contextual_update', text: 'User is now viewing ' + path })),
          { reliable: true });
      }
    } catch (e) {}
  }

  function softGo(url) {
    chat('agent', 'Opening page…');
    fetch(url, { headers: { 'X-V2AU-Soft': '1' } })
      .then(function (r) { if (!r.ok) throw new Error('http'); return r.text(); })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, 'text/html');
        var nm = doc.querySelector('main'), om = document.querySelector('main');
        if (nm && om) {
          om.innerHTML = nm.innerHTML;
          om.querySelectorAll('.reveal').forEach(function (el) { el.classList.add('is-visible'); });
          om.scrollIntoView({ block: 'start' });
        }
        document.title = doc.title || document.title;
        window.scrollTo(0, 0);
        chat('agent', 'Opened: ' + ((doc.title || url).split('|')[0].trim()));
        tell(url);
      })
      .catch(function () { location.href = url; /* honest fallback: full nav drops the call */ });
  }

  document.addEventListener('click', function (e) {
    if (!active) return;
    var a = e.target && e.target.closest ? e.target.closest('a') : null;
    if (!a || !isInternalPage(a)) return;
    e.preventDefault();
    var u = new URL(a.getAttribute('href'), location.href);
    softGo(u.pathname + u.hash);
    history.pushState({ v2auSoft: 1 }, '', u.pathname + u.hash);
  }, true);

  window.addEventListener('popstate', function () { if (active) softGo(location.pathname); });

  /* ---------------- data-channel client tools + transcripts ---------------- */
  function onData(payload, participant, kind, topic) {
    var txt;
    try { txt = new TextDecoder().decode(payload); } catch (e) { return; }
    var msg;
    try { msg = JSON.parse(txt); } catch (e) { return; }
    if (!msg) return;
    if (msg.type === 'navigate_website' || msg.type === 'client_tool_call') {
      var p = (msg.path || (msg.parameters || {}).path || '/');
      var u;
      try { u = new URL(p, location.origin); } catch (e) { u = null; }
      if (!u || u.origin !== location.origin) return;
      softGo(u.pathname + (u.hash || ''));
      history.pushState({ v2auSoft: 1 }, '', u.pathname + u.hash);
    } else if (msg.type === 'agent_response' && msg.text) {
      chat('agent', String(msg.text).slice(0, 300));
    } else if (msg.type === 'user_transcript' && msg.text) {
      chat('user', String(msg.text).slice(0, 300));
    }
  }

  /* ---------------- call lifecycle ---------------- */
  async function start() {
    if (active || connecting) return;
    connecting = true;
    st = 'connecting';
    ui();
    applySt('connecting');
    lastBub = {};
    lastBub.agent = null; lastBub.user = null;
    try {
      var LK = await loadSdk();
      var s = await getSession(lang());
      var phase = 'connect';
      CALL_LANG = s.lang || lang();

      room = new LK.Room({ adaptiveStream: false, dynacast: false, audioCaptureDefaults: {
        echoCancellation: true, noiseSuppression: true, autoGainControl: true } });

      room.on(LK.RoomEvent.TrackSubscribed, function (track) {
        if (track.kind === LK.Track.Kind.Audio) track.attach(audioEl);
      });
      room.on(LK.RoomEvent.TrackUnsubscribed, function (track) {
        try { track.detach(audioEl); } catch (e) {}
      });
      room.on(LK.RoomEvent.DataReceived, onData);
      if (LK.RoomEvent.TranscriptionReceived) {
        room.on(LK.RoomEvent.TranscriptionReceived, function (segs, participant) {
          try {
            (segs || []).forEach(function (sg) {
              if (sg && sg.text) chat(participant && participant.isLocal ? 'user' : 'agent', sg.text.slice(0, 300));
            });
          } catch (e) {}
        });
      }
      room.on(LK.RoomEvent.Disconnected, function () { stop(); });
      room.on(LK.RoomEvent.ParticipantConnected, function (p) { bindSpk(p, false); });
      room.on(LK.RoomEvent.ConnectionStateChanged, function (cs) {
        if (typeof cs === 'string' && cs.toLowerCase() === 'reconnecting') refresh();
      });
      // Real-path latency diagnostic (logged, not shown): the only honest way
      // to measure the guest->region RTT. A plain TCP probe to the signalling
      // host does NOT represent the media path (region routing is at join).
      if (LK.RoomEvent.ConnectionQualityChanged) {
        room.on(LK.RoomEvent.ConnectionQualityChanged, function () {});
      }
      var statTicks = 0;
      var statTimer = setInterval(async function () {
        if (!room || !active || statTicks++ > 6) { clearInterval(statTimer); return; }
        try {
          var stats = await room.getStats();
          var rtt = null;
          (stats || []).forEach(function (s) {
            (s.candidatePairs || []).forEach(function (p) {
              if (typeof p.currentRoundTripTime === 'number' && (rtt === null || p.currentRoundTripTime < rtt))
                rtt = p.currentRoundTripTime;
            });
          });
          if (rtt !== null) window.__v2auVoiceRttMs = Math.round(rtt * 1000);
        } catch (e) { clearInterval(statTimer); }
      }, 3000);

      await room.connect(s.url, s.token);
      // WebRTC: the agent and the caller can both talk — no mic gating.
      phase = 'mic';
      await room.localParticipant.setMicrophoneEnabled(true);
      phase = 'ready';
      bindSpk(room.localParticipant, true);
      room.remoteParticipants.forEach(function (p) { bindSpk(p, false); });
      active = true; connecting = false;
      startTimer();
      refresh();
      chat('agent', 'You are connected. What would you like to know?');
    } catch (e) {
      connecting = false;
      var detail = (e && (e.message || e.name)) || 'unknown';
      // Show the real failure (phase + message) so a caller on an unfamiliar
      // network can tell us exactly what broke, instead of a generic string.
      var txt = e && e.message === 'auth'
        ? 'Not available right now'
        : 'Could not start (' + (phase || 'start') + '): ' + detail;
      window.__v2auVoiceStartError = txt;
      try { console.error('[v2au-voice] start failed at', phase, e); } catch (_) {}
      if (els.state) els.state.textContent = txt.slice(0, 80);
      if (els.chat) { try { chat('agent', txt.slice(0, 120)); } catch (_) {} }
      stop();
    }
  }

  function stop() {
    var was = active;
    active = false; connecting = false;
    try { if (room) { room.disconnect(); } } catch (e) {}
    room = null;
    try { if (audioEl) { audioEl.pause(); audioEl.srcObject = null; } } catch (e) {}
    stopTimer();
    agentTalking = false; localTalking = false;
    if (was) {
      var dur = fmt(startedAt ? (Date.now() - startedAt) / 1000 : 0);
      if (els.end) {
        if (els.endTxt) els.endTxt.textContent = 'Call ended after ' + dur + '. A transcript is being sent to the team.';
      }
    }
    st = 'ended';
    applySt('ended');
  }

  function toggleMute() {
    if (!active || !room) return;
    muted = !muted;
    try {
      room.localParticipant.setMicrophoneEnabled(!muted).then(refresh, refresh);
    } catch (e) { refresh(); }
  }

  // Close the panel for good: end the call (if still live) and remove the
  // panel, restoring the launcher so the widget can be reopened.
  function dismiss() {
    stop();
    try { if (els.panel && els.panel.parentNode) els.panel.parentNode.removeChild(els.panel); } catch (e) {}
    els = {}; lastBub = {};
    muted = false; userSpoke = false;
    try {
      if (!document.getElementById('voice-fab')) {
        var fab = document.createElement('button');
        fab.id = 'voice-fab';
        fab.setAttribute('aria-label', 'Talk to our voice assistant');
        fab.innerHTML = '<svg viewBox="0 0 24 24" width="24" height="24" fill="#F0A000" aria-hidden="true"><path d="M12 14a3 3 0 0 0 3-3V6a3 3 0 1 0-6 0v5a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z"/></svg>';
        fab.style.cssText = 'position:fixed;bottom:20px;left:20px;z-index:60;width:54px;height:54px;border-radius:50%;cursor:pointer;border:2px solid #F0A000;background:#1A2744;box-shadow:0 8px 24px rgba(6,12,28,.5);display:flex;align-items:center;justify-content:center;transition:transform .15s';
        fab.addEventListener('mouseenter', function () { fab.style.transform = 'scale(1.07)'; });
        fab.addEventListener('mouseleave', function () { fab.style.transform = 'none'; });
        fab.addEventListener('click', function () { window.__v2auVoiceStart(); });
        document.body.appendChild(fab);
      }
    } catch (e) {}
  }

  window.__v2auVoiceStart = start;
  window.__v2auVoiceStop = stop;
})();
