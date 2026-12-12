/* Visa2AU voice widget — Phonic speech-to-speech lane (phonic) over the raw
   WebSocket API. Loaded lazily by window.__loadVoice() (the page loader reads
   /api/voice-status and selects the adapter), so switching lanes never edits a
   page.

   Deliberately dependency-free, like /js/voice.js (Cartesia) and /js/voice-el.js
   (ElevenLabs): the site's CSP is 'self'-first and the SDKs cannot be vendored
   for a static site.

   ENDPOINT (verified against docs.phonic.ai, 2026-11-25):
     wss://api.phonic.ai/v1/sts/ws?session_token=<session token>
   The session token is minted by /api/voice-phonic-token; PHONIC_API_KEY never
   reaches the browser (a Phonic key can use every project in its scope).

   CLIENT -> SERVER   {type:"config", agent, project, input_format,
                       output_format, welcome_message,
                       generate_welcome_message}
                      {type:"audio_chunk", audio:"<base64 pcm16>"}
                         — at most 40 ms of audio per chunk (server rejects
                           longer); we send fixed 20 ms frames.
                      {type:"tool_call_output", tool_call_id, output}
                      {type:"mute"} / {type:"unmute"}
   SERVER -> CLIENT   ready_to_start_conversation, conversation_created,
                      input_text{text}, audio_chunk{audio,text},
                      user_started_speaking, user_finished_speaking,
                      assistant_started_speaking, assistant_finished_speaking,
                      interrupted_response, tool_call{tool_call_id,tool_name,
                      parameters}, assistant_ended_conversation,
                      error{error:{message}|message}, warning

   Two behaviours that are load-bearing, not stylistic:
   * AUDIO MUST KEEP FLOWING. A silent WebSocket is closed with 4506 after
     websocket_timeout_sec (60 s), so we always push a 20 ms frame — real mic
     audio when the gate is open, zero-filled PCM otherwise.
   * THE MIC IS HALF-DUPLEX. WebAudio playback has no echo reference for the
     browser's capture path, so an always-open mic lets the agent hear itself and
     interrupt itself. While it speaks (and for 350 ms after) we send silence. */
(function () {
  'use strict';
  var IN_RATE = 16000;    // input_format  pcm_16000
  var OUT_RATE = 24000;   // output_format pcm_24000
  var FRAME = 320;        // 20 ms at 16 kHz — under the 40 ms server cap
  var ws = null, active = false, connecting = false, stopping = false, muted = false;
  // ONE AudioContext, created synchronously inside the click gesture: iOS
  // Safari will not start a context created after an await, so a mic or a
  // player built in a later tick stays suspended (silent call, no error).
  var ctx = null, micNode = null, mediaStream = null;
  // Diagnostics a support report can quote: frames sent to Phonic, and frames
  // that actually carried microphone audio (0 = the mic never produced audio).
  var stats = { frames: 0, micFrames: 0 };
  window.__v2auVoiceStats = stats;
  var outCtx = null, nextPlayTime = 0, playing = [], speechEndAt = 0;
  var ticker = null, queue = [], ready = false, turn = '';
  var els = {}, CALL_LANG = 'en';
  var AGENT = null, PROJECT = 'main', TOKEN_ENDPOINT = '/api/voice-phonic-token';
  // Shown in the panel header: a screenshot then identifies which build a
  // report came from, instead of guessing against the asset cache.
  var BUILD = 'v7';
  var connRetries = 0;

  /* UI strings follow the PAGE language, so a Russian or French visitor sees a
     localized panel even though one adapter file serves every locale. */
  var I18N = {
    en: {
      title: 'Visa2AU voice assistant', close: 'End voice call', connecting: 'Connecting…',
      connected: 'Connected — start speaking. Keep browsing; the call stays open.',
      micBlocked: 'Microphone blocked — allow mic access in your browser and try again.',
      micMissing: 'No microphone found — connect one, or call us on +61 2 9136 2462.',
      insecure: 'The microphone needs an https connection.', retry: 'Try again',
      mute: 'Mute microphone', unmute: 'Unmute microphone', endCall: 'End call',
      listening: 'Listening…', speaking: 'Speaking…', assistant: 'Visa2AU assistant',
      fail: 'Could not start the voice assistant.', opening: 'Opening page…', opened: 'Opened: ',
      pageFail: 'That page could not be opened.', ended: 'Call ended. Thank you for calling Visa2AU.',
      netErr: 'Connection problem — please try again.',
      stays: 'The call stays alive while you browse the site.',
      more: 'How this assistant works'
    },
    ru: {
      title: 'Голосовой помощник Visa2AU', close: 'Завершить звонок', connecting: 'Подключение…',
      connected: 'Соединение установлено — говорите. Можно листать сайт, звонок не прервётся.',
      micBlocked: 'Микрофон заблокирован — разрешите доступ в браузере и попробуйте снова.',
      micMissing: 'Микрофон не найден — подключите его или позвоните нам: +61 2 9136 2462.',
      insecure: 'Для микрофона нужно соединение https.', retry: 'Попробовать снова',
      mute: 'Выключить микрофон', unmute: 'Включить микрофон', endCall: 'Завершить звонок',
      listening: 'Слушаю…', speaking: 'Говорю…', assistant: 'Ассистент Visa2AU',
      fail: 'Не удалось запустить голосового помощника.', opening: 'Открываю страницу…', opened: 'Открыто: ',
      pageFail: 'Эту страницу открыть не удалось.', ended: 'Звонок завершён. Спасибо, что обратились в Visa2AU.',
      netErr: 'Проблема с соединением — попробуйте ещё раз.',
      stays: 'Звонок остаётся активным, пока вы просматриваете сайт.',
      more: 'Как работает помощник'
    },
    fr: {
      title: 'Assistant vocal Visa2AU', close: 'Terminer l’appel', connecting: 'Connexion…',
      connected: 'Connecté — parlez. Vous pouvez naviguer sur le site, l’appel continue.',
      micBlocked: 'Micro bloqué — autorisez l’accès dans votre navigateur puis réessayez.',
      micMissing: 'Aucun microphone détecté — connectez-en un ou appelez le +61 2 9136 2462.',
      insecure: 'Le microphone nécessite une connexion https.', retry: 'Réessayer',
      mute: 'Couper le micro', unmute: 'Activer le micro', endCall: 'Terminer l’appel',
      listening: 'J’écoute…', speaking: 'Je parle…', assistant: 'Assistant Visa2AU',
      fail: 'Impossible de démarrer l’assistant vocal.', opening: 'Ouverture de la page…', opened: 'Ouvert : ',
      pageFail: 'Cette page n’a pas pu être ouverte.', ended: 'Appel terminé. Merci d’avoir contacté Visa2AU.',
      netErr: 'Problème de connexion — veuillez réessayer.',
      stays: 'L’appel reste actif pendant que vous naviguez sur le site.',
      more: 'Comment fonctionne l’assistant'
    }
  };
  function T() { return I18N[CALL_LANG] || I18N.en; }

  function $(id) { return document.getElementById(id); }

  /* ---------------- panel: orb + mute + hang up ---------------- */
  function injectCss() {
    if (document.getElementById('v2au-voice-css')) return;
    var st = document.createElement('style');
    st.id = 'v2au-voice-css';
    st.textContent = [
      '#v2au-voice-panel{display:flex;flex-direction:column;align-items:center;gap:10px;text-align:center}',
      '#v2au-voice-head{display:flex;align-items:center;justify-content:space-between;width:100%;margin-bottom:2px}',
      '#v2au-voice-orb{width:64px;height:64px;border-radius:50%;position:relative;margin:4px 0 2px;',
      'background:radial-gradient(circle at 32% 28%,#8fdcff,#2f7bd8 46%,#143c6d 74%,#0a1b33);',
      'box-shadow:0 0 0 1px rgba(255,255,255,.16),0 10px 26px rgba(0,0,0,.45);transition:box-shadow .2s ease}',
      '#v2au-voice-orb:after{content:"";position:absolute;inset:-9px;border-radius:50%;',
      'border:1px solid rgba(120,200,255,.4);opacity:0}',
      '#v2au-voice-orb.is-listening{box-shadow:0 0 0 2px rgba(120,255,190,.45),0 10px 26px rgba(0,0,0,.45)}',
      '#v2au-voice-orb.is-speaking{animation:v2au-pulse 1.15s ease-in-out infinite}',
      '#v2au-voice-orb.is-speaking:after{opacity:1;animation:v2au-ring 1.15s ease-out infinite}',
      '@keyframes v2au-pulse{0%,100%{transform:scale(1)}50%{transform:scale(1.09)}}',
      '@keyframes v2au-ring{0%{transform:scale(.9);opacity:.55}100%{transform:scale(1.4);opacity:0}}',
      '#v2au-voice-controls{display:flex;gap:12px;align-items:center;justify-content:center;margin-top:2px}',
      '#v2au-voice-controls button{width:42px;height:42px;border-radius:50%;border:1px solid rgba(255,255,255,.22);',
      'background:rgba(255,255,255,.07);color:#e8e6df;display:flex;align-items:center;justify-content:center;cursor:pointer;padding:0}',
      '#v2au-voice-controls button:hover{background:rgba(255,255,255,.15)}',
      '#v2au-voice-mute[aria-pressed="true"]{background:rgba(255,255,255,.28)}',
      '#v2au-voice-end{background:#c8321f;border-color:#c8321f}',
      '#v2au-voice-end:hover{background:#e03a24}',
      '#v2au-voice-msg{font-size:13px;min-height:18px;margin:0}',
      '#v2au-voice-more{font-size:11px;color:#8fdcff;text-decoration:underline;margin:2px 0 0}',
      '#v2au-voice-log{width:100%;font-size:12px;max-height:120px;overflow-y:auto;opacity:.72;margin-top:2px;text-align:left}',
      '@media (prefers-reduced-motion:reduce){#v2au-voice-orb.is-speaking,#v2au-voice-orb.is-speaking:after{animation:none}}'
    ].join('');
    document.head.appendChild(st);
  }

  var MIC_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><path d="M12 19v3"/></svg>';
  var MIC_OFF_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M9 6a3 3 0 0 1 6 0v5"/><path d="M5 10v2a7 7 0 0 0 11 5.2"/><path d="M19 10v2a7 7 0 0 1-.9 3.4"/><path d="M12 19v3"/><path d="M3 3l18 18"/></svg>';
  var HANG_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M23 16.9l-3.3-3.3a2 2 0 0 0-2.8 0l-1.6 1.6a16 16 0 0 1-7.5-7.5l1.6-1.6a2 2 0 0 0 0-2.8L6.1 0 3.3 2.8C1.7 4.4 2.6 8 5.4 11.6A31 31 0 0 0 12.4 18.6c3.6 2.8 7.2 3.7 8.8 2.1z" transform="rotate(135 12 12)"/></svg>';

  /* Root-relative target of the "how it works" page for the CURRENT language,
     so a visitor on /ru/ stays in Russian. */
  function morePath() {
    return CALL_LANG === 'ru' ? '/ru/voice-assistant'
      : CALL_LANG === 'fr' ? '/fr/voice-assistant' : '/voice-assistant';
  }

  function ui() {
    if (els.panel) return;
    injectCss();
    var t = T();
    var p = document.createElement('div');
    p.id = 'v2au-voice-panel';
    p.setAttribute('role', 'dialog');
    p.setAttribute('aria-label', t.title);
    p.innerHTML =
      '<div id="v2au-voice-head"><strong style="font-size:13px;font-weight:600">' + t.title +
      ' <span id="v2au-voice-build" style="font-size:10px;opacity:.45;font-weight:400">' + BUILD + '</span></strong>' +
      '<button id="v2au-voice-close" aria-label="' + t.close + '" style="background:none;border:none;font-size:16px;cursor:pointer;color:inherit;opacity:.7">✕</button></div>' +
      '<div id="v2au-voice-orb" role="img" aria-label="' + t.assistant + '"></div>' +
      '<p id="v2au-voice-msg">' + t.connecting + '</p>' +
      '<div id="v2au-voice-controls">' +
      '<button id="v2au-voice-mute" aria-pressed="false" aria-label="' + t.mute + '" title="' + t.mute + '">' + MIC_SVG + '</button>' +
      '<button id="v2au-voice-end" aria-label="' + t.endCall + '" title="' + t.endCall + '">' + HANG_SVG + '</button>' +
      '</div>' +
      '<a id="v2au-voice-more" href="' + morePath() + '" target="_blank" rel="noopener">' + t.more + '</a>' +
      '<p style="font-size:10px;opacity:.5;margin:2px 0 0">' + t.stays + '</p>' +
      '<button id="v2au-voice-retry" hidden style="margin-top:6px;padding:6px 12px;border-radius:8px;border:1px solid currentColor;background:transparent;color:inherit;font-size:12px;cursor:pointer">' + t.retry + '</button>' +
      '<div id="v2au-voice-log"></div>';
    Object.assign(p.style, {
      position: 'fixed', bottom: '88px', left: '20px', zIndex: '60', width: 'min(300px, calc(100vw - 40px))',
      background: 'var(--v2au-voice-bg, #0f1a2e)', color: '#e8e6df', border: '1px solid rgba(255,255,255,.15)',
      borderRadius: '18px', padding: '14px 16px', boxShadow: '0 16px 44px rgba(0,0,0,.5)',
      fontFamily: 'system-ui, sans-serif'
    });
    document.body.appendChild(p);
    els.panel = p;
    els.msg = $('v2au-voice-msg'); els.log = $('v2au-voice-log');
    els.retry = $('v2au-voice-retry'); els.orb = $('v2au-voice-orb');
    els.mute = $('v2au-voice-mute');
    $('v2au-voice-close').addEventListener('click', function () { stop(); });
    $('v2au-voice-end').addEventListener('click', function () { stop(); });
    els.mute.addEventListener('click', toggleMute);
    if (els.retry) els.retry.addEventListener('click', function () { els.retry.hidden = true; start(); });
  }

  function toggleMute() {
    muted = !muted;
    var t = T();
    if (els.mute) {
      els.mute.setAttribute('aria-pressed', muted ? 'true' : 'false');
      els.mute.setAttribute('aria-label', muted ? t.unmute : t.mute);
      els.mute.setAttribute('title', muted ? t.unmute : t.mute);
      els.mute.innerHTML = muted ? MIC_OFF_SVG : MIC_SVG;
    }
    if (active) say(muted ? t.unmute : t.listening, false);
  }

  function orbState(s) {
    if (!els.orb) return;
    els.orb.className = s || '';
  }

  function say(t, log) {
    if (!els.msg) ui();
    els.msg.textContent = t;
    if (log) {
      var d = document.createElement('div'); d.textContent = t; els.log.appendChild(d);
      els.log.scrollTop = els.log.scrollHeight;
    }
  }

  function lang() {
    var l = (document.documentElement.lang || 'en').toLowerCase();
    return l.indexOf('ru') === 0 ? 'ru' : l.indexOf('fr') === 0 ? 'fr' : 'en';
  }

  function b64(buf) {
    var bytes = new Uint8Array(buf), bin = '', chunk = 0x8000;
    for (var i = 0; i < bytes.length; i += chunk)
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    return btoa(bin);
  }

  async function getStatus() {
    if (AGENT) return AGENT;
    var r = await fetch('/api/voice-status');
    var d = await r.json();
    if (d.tokenEndpoint) TOKEN_ENDPOINT = d.tokenEndpoint;
    AGENT = (d.agents || {})[CALL_LANG] || (d.agents || {}).en || null;
    return AGENT;
  }

  // ---- Turnstile gate ---------------------------------------------------
  // /api/voice-phonic-token fails closed, so every mint needs a fresh Turnstile
  // token. Loaded lazily: only pages that ship the script define it.
  var TS_SITEKEY = '0x4AAAAAAD7N29OX-I7FesJ5';
  // Turnstile no longer accepts size:"invisible" — it throws
  // "Invalid value for parameter size, expected compact, flexible, or normal".
  // That throw happens inside Turnstile's own promise, so neither the success
  // nor the error callback fires: the promise never settles and the widget
  // sits on "Connecting…" forever. A valid size plus
  // appearance:"interaction-only" (the supported invisible-equivalent) and a
  // timeout mean a widget that cannot render on this host can never hang the
  // caller.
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

  async function getToken(l) {
    // A Turnstile widget that cannot render on this hostname (its domain list
    // does not include it) must not strand the caller: fall back to a mint with
    // no token and let the server decide. The server only accepts a tokenless
    // mint while TURNSTILE_OPTIONAL=true, so this cannot bypass a live gate.
    var cf = "";
    try { cf = await turnstileToken(); } catch (e) { cf = ""; }
    var r = await fetch(TOKEN_ENDPOINT + '?lang=' + encodeURIComponent(l) +
      (cf ? '&cf_token=' + encodeURIComponent(cf) : ''));
    if (!r.ok) throw new Error('auth');
    var d = await r.json();
    if (!d.token) throw new Error('auth');
    if (d.agent) AGENT = d.agent;
    if (d.project) PROJECT = d.project;
    return d.token;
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

  /* Resolve to {ok, path, title} — never navigates the document away, because a
     full page load would kill the call. A 404 or a missing <main> is reported
     back to the agent so it can offer a different page instead of dumping the
     caller on an error page mid-call. */
  function softGo(url) {
    say(T().opening, false);
    return fetch(url, { headers: { 'X-V2AU-Soft': '1' } })
      .then(function (r) {
        if (!r.ok) throw new Error('http ' + r.status);
        return r.text();
      })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, 'text/html');
        var nm = doc.querySelector('main'), om = document.querySelector('main');
        if (!nm || !om) throw new Error('no main');
        om.innerHTML = nm.innerHTML;
        om.querySelectorAll('.reveal').forEach(function (el) { el.classList.add('is-visible'); });
        om.scrollIntoView({ block: 'start' });
        document.title = doc.title || document.title;
        window.scrollTo(0, 0);
        return { ok: true, path: url, title: ((doc.title || url).split('|')[0]).trim() };
      })
      .catch(function (e) { return { ok: false, path: url, error: String((e && e.message) || e) }; });
  }

  document.addEventListener('click', function (e) {
    if (!active) return;
    var a = e.target && e.target.closest ? e.target.closest('a') : null;
    if (!a || !isInternalPage(a)) return;
    e.preventDefault();
    var u = new URL(a.getAttribute('href'), location.href);
    var p = u.pathname + u.hash;
    softGo(p).then(function (res) {
      if (res.ok) {
        history.pushState({ v2auSoft: 1 }, '', p);
        say(T().opened + res.title, true);
        // Keep the agent oriented: it is told which page the caller is viewing.
        send({ type: 'add_system_message', system_message: 'User is now viewing ' + p });
      } else {
        say(T().pageFail, false);
      }
    });
  }, true);

  window.addEventListener('popstate', function () { if (active) softGo(location.pathname); });

  /* ---------------- audio in ---------------- */
  /* Capture at the device's native rate and resample to 16 kHz in JS. Asking
     AudioContext for ({sampleRate:16000}) throws on some browsers/devices, which
     kills the call before a single frame is sent. */
  function downsample(buf, fromRate, toRate) {
    if (fromRate === toRate) return buf;
    var ratio = fromRate / toRate, outLen = Math.round(buf.length / ratio);
    var out = new Float32Array(outLen);
    for (var i = 0; i < outLen; i++) {
      var pos = i * ratio, i0 = Math.floor(pos), i1 = Math.min(i0 + 1, buf.length - 1);
      out[i] = buf[i0] + (buf[i1] - buf[i0]) * (pos - i0);
    }
    return out;
  }

  function send(obj) {
    if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj));
  }

  var SILENT = b64(new Int16Array(FRAME).buffer);

  // Only a mute silences the input. Phonic does its own turn detection and
  // interruption, and the browser's echoCancellation is the right tool for
  // self-hearing; gating here silenced callers for entire calls whenever a
  // playback node's `ended` was late.
  function gated() {
    return muted;
  }

  /* One 20 ms frame every 20 ms, always. Real audio when the gate is open,
     zero-filled PCM when it is closed — a silent socket is closed (4506). */
  function startTicker() {
    if (ticker) return;
    ticker = setInterval(function () {
      if (!active) return;
      if (gated()) {
        queue.length = 0;
        send({ type: 'audio_chunk', audio: SILENT });
        return;
      }
      if (queue.length < FRAME) {
        send({ type: 'audio_chunk', audio: SILENT });
        return;
      }
      stats.frames += 1;
      var frame = queue.splice(0, FRAME);
      var pcm = new Int16Array(FRAME);
      for (var i = 0; i < FRAME; i++) pcm[i] = frame[i];
      send({ type: 'audio_chunk', audio: b64(pcm.buffer) });
    }, 20);
  }

  function pushPcm(f, rate) {
    if (!active || !f || !f.length) return;
    stats.micFrames += 1;
    var d = downsample(f, rate, IN_RATE);
    for (var i = 0; i < d.length; i++) {
      var s = Math.max(-1, Math.min(1, d[i]));
      queue.push(s < 0 ? s * 0x8000 : s * 0x7fff);
    }
    // Never let a stalled consumer grow the buffer without bound.
    if (queue.length > IN_RATE * 2) queue.splice(0, queue.length - IN_RATE);
  }

  var micNodes = [];
  async function startMic(pending) {
    if (!ctx) throw new Error('no audio context');
    mediaStream = pending ? await pending : await askMic();
    if (!mediaStream) throw new Error(micDenied || 'mic');
    if (mediaStream.getAudioTracks().length === 0) throw new Error('NotFoundError');
    var src = ctx.createMediaStreamSource(mediaStream);
    var node = null;
    if (ctx.audioWorklet && ctx.audioWorklet.addModule) {
      try {
        await ctx.audioWorklet.addModule('/js/voice-mic-worklet.js?v=1');
        node = new AudioWorkletNode(ctx, 'v2au-mic', {
          numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1, channelCountMode: 'explicit'
        });
        node.port.onmessage = function (e) { pushPcm(e.data, ctx.sampleRate); };
      } catch (e) { node = null; }
    }
    if (!node) {
      node = ctx.createScriptProcessor(1024, 1, 1);
      node.onaudioprocess = function (e) { pushPcm(e.inputBuffer.getChannelData(0), ctx.sampleRate); };
    }
    var sink = ctx.createGain();
    sink.gain.value = 0;
    sink.connect(ctx.destination);
    src.connect(node);
    node.connect(sink);
    micNode = node;
    // WebKit garbage-collects unreferenced audio nodes, which kills capture
    // silently mid-call: hold every node for the life of the call.
    micNodes = [src, node, sink];
  }

  /* ---------------- audio out ---------------- */
  /* Ask for the microphone INSIDE the click gesture. iOS Safari will not show
     the permission prompt outside one, so a request made after the token/WS
     awaits is rejected — output plays, input stays silent, and it looks like
     "the module cannot see the mic". */
  var micDenied = null;
  function askMic() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      micDenied = 'insecure';
      return Promise.resolve(null);
    }
    var p = navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }
    });
    p.catch(function (e) { micDenied = (e && e.name) || 'error'; });
    return p;
  }

  var flushTimer = null;

  /* A context may be born suspended (iOS, autoplay policy, a synthetic click).
     Any later tap is a real gesture, so use it to resume and drain the buffer. */
  document.addEventListener('pointerdown', function () {
    if (!active || !ctx) return;
    try { if (ctx.state === 'suspended') ctx.resume(); } catch (e) {}
    pump(false);
  }, true);

  function ensureOut() {
    if (!outCtx) outCtx = ctx || new (window.AudioContext || window.webkitAudioContext)();
    if (outCtx.state === 'suspended') outCtx.resume();
    return outCtx;
  }

  /* 250 ms of jitter buffer before the first sample is scheduled. Without it
     the opening second of the assistant's greeting is clipped: the first
     AudioBufferSourceNode starts against a context that is still warming up
     (and on iOS the output device takes a moment), so the head of the turn is
     simply lost while the transcript looks complete. */
  var READY_SECS = 0.25;
  var pending = [], pendingSecs = 0;

  function pump(flush) {
    var c = ensureOut();
    if (c.state !== 'running') { try { c.resume(); } catch (e) {} return; }
    if (!flush && pendingSecs < READY_SECS) return;
    while (pending.length) {
      var f = pending.shift();
      pendingSecs -= f.length / OUT_RATE;
      var buf = c.createBuffer(1, f.length, OUT_RATE);
      buf.getChannelData(0).set(f);
      var now = c.currentTime;
      if (nextPlayTime < now + 0.05) nextPlayTime = now + 0.05;
      var node = c.createBufferSource();
      node.buffer = buf;
      node.connect(c.destination);
      node.start(nextPlayTime);
      nextPlayTime += buf.duration;
      playing.push(node);
      (function (n) {
        n.onended = function () {
          playing = playing.filter(function (x) { return x !== n; });
          if (playing.length === 0 && pending.length === 0) {
            speechEndAt = Date.now();
            orbState(active ? 'is-listening' : '');
          }
        };
      })(node);
    }
    orbState('is-speaking');
  }

  function playPcm(b64data) {
    var bin = atob(b64data), bytes = new Uint8Array(bin.length), i;
    for (i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    var pcm = new Int16Array(bytes.buffer);
    var f = new Float32Array(pcm.length);
    for (i = 0; i < pcm.length; i++) f[i] = pcm[i] / 0x8000;
    pending.push(f);
    pendingSecs += f.length / OUT_RATE;
    pump(false);
    // Short turns never reach READY_SECS: flush whatever is left shortly after.
    if (flushTimer) clearTimeout(flushTimer);
    flushTimer = setTimeout(function () { pump(true); }, 200);
  }

  function clearPlayback() {
    pending = []; pendingSecs = 0;
    if (flushTimer) { clearTimeout(flushTimer); flushTimer = null; }
    playing.forEach(function (n) { try { n.stop(); } catch (e) {} });
    playing = []; nextPlayTime = 0; speechEndAt = Date.now();
    orbState(active ? 'is-listening' : '');
  }

  /* ---------------- client tools ---------------- */
  /* Phonic sends `tool_call` over THIS socket for a `custom_websocket` tool and
     waits for `tool_call_output`. Failure must never drop the call. */
  function handleToolCall(tc) {
    var id = tc && tc.tool_call_id;
    function done(output) {
      if (id) send({ type: 'tool_call_output', tool_call_id: id, output: output });
    }
    if (!tc || tc.tool_name !== 'navigate_website') {
      done({ ok: false, error: 'unknown tool' });
      return;
    }
    var p = (tc.parameters || {}).path || '/';
    var u;
    try { u = new URL(p, location.origin); } catch (e) { u = null; }
    if (!u || u.origin !== location.origin) {
      done({ ok: false, error: 'rejected: off-site path' });
      return;
    }
    var target = u.pathname + (u.hash || '');
    softGo(target).then(function (res) {
      if (!res.ok) {
        done({ ok: false, path: target, error: 'could not open (' + res.error + ')' });
        return;
      }
      history.pushState({ v2auSoft: 1 }, '', target);
      say(T().opened + res.title, true);
      send({ type: 'add_system_message', system_message: 'User is now viewing ' + target });
      done({ ok: true, path: target, title: res.title });
    });
  }

  /* ---------------- call lifecycle ---------------- */
  async function start() {
    if (active || connecting) return;
    connecting = true;
    // Unlock audio inside the click gesture, before any await. iOS ties
    // AudioContext creation and resume() to a user gesture; a context made
    // after an await is born suspended and the call is silent both ways.
    if (!ctx) {
      try { ctx = new (window.AudioContext || window.webkitAudioContext)(); }
      catch (e) { ctx = null; }
    }
    if (ctx) {
      try { if (ctx.state === 'suspended') ctx.resume(); } catch (e) {}
      try {
        var unlock = ctx.createBufferSource();
        unlock.buffer = ctx.createBuffer(1, 1, ctx.sampleRate);
        unlock.connect(ctx.destination);
        unlock.start(0);
      } catch (e) {}
    }
    // Ask for the mic NOW, while the tap still counts as a gesture; the stream
    // is held and only wired into the graph once the socket is ready.
    var micPending = askMic();
    CALL_LANG = lang();          // before ui(), so the panel is localized on first paint
    ui();
    if (els.retry) els.retry.hidden = true;
    queue = []; ready = false; turn = '';
    try {
      var agent = await getStatus();
      if (!agent) throw new Error('no agent configured');
      say(T().connecting);
      var token = await getToken(CALL_LANG);
      ws = new WebSocket('wss://api.phonic.ai/v1/sts/ws?session_token=' + encodeURIComponent(token));
      ws.onopen = function () {
        var t = T();
        var cfg = {
          type: 'config',
          agent: agent,
          project: PROJECT,
          input_format: 'pcm_16000',
          output_format: 'pcm_24000',
          // The agent generates its own opener, which would speak the agent's
          // default language. A page-localized opener keeps EN/RU/FR pages
          // honest from the first word.
          generate_welcome_message: false,
          welcome_message: CALL_LANG === 'ru'
            ? 'Здравствуйте! Я ассистент Visa2AU. Чем могу помочь?'
            : CALL_LANG === 'fr'
              ? "Bonjour ! Je suis l'assistant Visa2AU. Comment puis-je vous aider ?"
              : "Hi there! I'm the Visa2AU assistant. What can I do for you?",
          is_welcome_message_interruptible: true
        };
        send(cfg);
      };
      ws.onmessage = function (m) {
        var ev;
        try { ev = JSON.parse(m.data); } catch (e) { return; }
        switch (ev.type) {
          case 'ready_to_start_conversation':
            connecting = false; active = true; ready = true; connRetries = 0;
            orbState('is-listening');
            say(T().connected);
            startTicker();
            // One self-heal: some browsers hand back a stream whose track is
            // "live" but never delivers a buffer (a stale device after a
            // permission change). If no frame arrives in 3 s, wire it again.
            setTimeout(function () {
              if (!active || stats.micFrames > 0 || !mediaStream) return;
              startMic(Promise.resolve(mediaStream)).catch(function () {});
            }, 3000);
            startMic(micPending).catch(function (err) {
              // Surface WHY it failed and keep the panel retryable — a swallowed
              // error leaves the widget dead with a normal-looking "Call ended".
              var t = T(), name = (err && err.name) || '', msg;
              var why = (err && err.message) || name;
              if (why === 'insecure') msg = t.insecure;
              else if (name === 'NotAllowedError' || name === 'SecurityError' || why === 'NotAllowedError') msg = t.micBlocked;
              else if (name === 'NotFoundError' || name === 'OverconstrainedError' || why === 'NotFoundError') msg = t.micMissing;
              else msg = t.micBlocked;
              stop(msg + (why ? ' [' + why + ']' : ''));
            });
            break;
          case 'conversation_created':
            say(T().connected, true);
            break;
          case 'audio_chunk': {
            if (ev.audio) playPcm(ev.audio);
            if (ev.text) turn += ev.text;
            break;
          }
          case 'assistant_started_speaking':
            turn = '';
            orbState('is-speaking');
            break;
          case 'assistant_finished_speaking':
            if (turn.trim()) say('🗣 ' + turn.trim().slice(0, 140), true);
            pump(true);
            if (playing.length === 0) {
              speechEndAt = Date.now();
              orbState(active ? 'is-listening' : '');
            }
            break;
          case 'user_started_speaking':
            clearPlayback();          // real barge-in
            break;
          case 'input_text':
            if (ev.text && ev.text.trim()) say('🧑 ' + ev.text.trim().slice(0, 140), true);
            break;
          case 'interrupted_response':
            clearPlayback();
            break;
          case 'tool_call':
            handleToolCall(ev);
            break;
          case 'assistant_ended_conversation':
            // Phonic keeps the socket open for the remaining audio; close it
            // from our side once that has played.
            setTimeout(function () { if (ws && ws.readyState === 1) ws.close(1000); stop(T().ended); }, 1500);
            break;
          case 'error': {
            var m2 = (ev.error && ev.error.message) || ev.message || 'error';
            say(T().netErr + ' (' + String(m2).slice(0, 80) + ')', true);
            stop(T().netErr);
            break;
          }
          case 'warning':
            say(String(ev.message || 'warning').slice(0, 120), true);
            break;
          default:
            break;
        }
      };
      ws.onclose = function (e) {
        if (stopping) { stopping = false; return; }
        var code = e && e.code;
        // 4500 = no input for too long, 4505 = max conversation duration.
        // Show the close code: a mobile "Connection problem" report is only
        // actionable when the code is visible (1006 = network, 4506 = silence,
        // 4429 = rate limit, 4010 = concurrency).
        var msg = code === 4505 ? T().ended : code === 4500 ? T().ended : T().netErr + ' (ws ' + code + ')';
        say(msg, true);
        stop(code === 4505 || code === 4500 ? T().ended : T().netErr + ' (ws ' + code + ')');
      };
      // A mobile handshake can fail transiently (radio wake-up, DNS, a proxy
      // mid-handshake). Retry twice with backoff before telling the caller.
      ws.onerror = function () {
        if (stopping) return;
        var st = ws ? ws.readyState : -1;
        if (!active && !ready && connRetries < 2) {
          connRetries += 1;
          say(T().connecting + ' (' + BUILD + ' retry ' + connRetries + ')', true);
          try { if (ws) { ws.onclose = null; ws.close(); } } catch (e) {}
          ws = null;
          connecting = false;
          setTimeout(function () { if (!active) start(); }, 800 * connRetries);
          return;
        }
        say(T().netErr + ' (ws error, state ' + st + ', ' + BUILD + ')', true);
      };
    } catch (e) {
      connecting = false;
      stop(T().fail);
    }
  }

  function stop(msg) {
    var was = active || connecting;
    stopping = true;
    active = false; connecting = false; ready = false;
    if (ticker) { clearInterval(ticker); ticker = null; }
    queue = [];
    try { micNodes.forEach(function (n) { n.disconnect(); }); } catch (e) {}
    micNodes = [];
    try { if (mediaStream) mediaStream.getTracks().forEach(function (t) { t.stop(); }); } catch (e) {}
    try { if (ctx) ctx.close(); } catch (e) {}
    ctx = micNode = mediaStream = null;
    outCtx = null;
    clearPlayback();
    try { if (ws) { ws.onclose = null; ws.close(1000); } } catch (e) {}
    ws = null;
    stopping = false;
    if (msg) { say(msg, true); if (els.retry) els.retry.hidden = false; }
    else if (was) say(T().ended);
  }

  window.__v2auVoiceStart = start;
  window.__v2auVoiceStop = stop;
})();