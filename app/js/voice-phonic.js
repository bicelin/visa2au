/* Visa2AU voice assistant — Phonic lane (option 0).
   Speech-to-speech: the browser is a WebSocket client of

     wss://api.phonic.ai/v1/sts/ws?session_token=…

   with the session token minted by /api/voice-phonic-token, so PHONIC_API_KEY
   never reaches the browser (a Phonic credential can use every project in scope).

   Contract (same as every lane): window.__v2auVoiceStart/Stop, #voice-fab,
   #voice-cta, #v2au-voice-panel, and a navigate_website client tool that
   soft-navigates without dropping the call.

   PROTOCOL — verified against a live agent 2026-12-02 (scripts/phonic-ws-probe.mjs):
     client -> config{agent,project,input_format,output_format,welcome_message,
                     generate_welcome_message,is_welcome_message_interruptible}
     server -> ready_to_start_conversation, conversation_created,
               audio_chunk{audio,text}, input_text{text},
               assistant_started_speaking, assistant_finished_speaking,
               interrupted_response, tool_call{tool_call_id,tool_name,parameters},
               assistant_ended_conversation, error, warning
     client -> audio_chunk{audio} (base64 pcm16, at most 40 ms per chunk),
               tool_call_output{tool_call_id,output}

   TWO RULES THAT BREAK THE CALL IF IGNORED:
   1. AUDIO MUST NEVER STOP. A silent socket is closed 4506 once
      websocket_timeout_sec (60 s) passes, so a 20 ms ticker always sends a
      frame — real mic audio when the gate is open, zero-filled PCM when it is
      not. Mute is silence, never a pause.
   2. Send `config` on open and start the microphone only after
      ready_to_start_conversation: audio that arrives before the configuration
      is accepted is not processed.

   north-star: one agent serves en/ru/fr (languages + multilingual_mode:auto),
   so the status payload repeats the same agent name per locale, and the opener
   is a page-localized welcome_message (generate_welcome_message:false) instead
   of the agent's default-language one.
*/
(function () {
  'use strict';
  var IN_RATE = 16000;    // config.input_format  pcm_16000
  var OUT_RATE = 24000;   // config.output_format pcm_24000
  var FRAME = 320;        // samples per 20 ms frame at 16 kHz
  var TICK = 20;          // ms per frame — 40 ms is the server's hard maximum

  var ws = null, active = false, connecting = false, stopping = false, muted = false;
  var ctx = null, micPromise = null, mediaStream = null, sp = null;
  var nextPlayTime = 0, playing = [], speaking = false, speechEndAt = 0;
  var ticker = null, turnText = '', lastAudioAt = 0;
  /* Counters a phone screenshot can reach: "it doesn't hear me" becomes
     "no capture" vs "the gate never opened" at a glance. */
  var stats = window.__v2auVoiceStats = { frames: 0, micFrames: 0, spFired: 0, ctxState: '', speaking: false, muted: false, closeCode: 0, lastEvent: '' };
  /* Capture arrives in ~4096-sample blocks (~1365 samples at 16 kHz), while the
     ticker may send only 320 per 20 ms. Keeping one "latest frame" threw away
     76% of every block and repeated the rest, which is unintelligible speech.
     Queue every sample and hand the ticker exactly 320 at a time. */
  var micBuf = new Int16Array(IN_RATE * 2), micLen = 0;
  var PH_AGENT = '', PH_PROJECT = 'main', CALL_LANG = 'en';
  var els = {}, TOKEN_ENDPOINT = '/api/voice-phonic-token', STATUS = null;

  var $ = function (id) { return document.getElementById(id); };

  /* Panel strings are localized by the page's own lang: one file serves
     en/ru/fr, so hard-coded English would leak onto the Russian page. */
  var I18N = {
    en: {
      title: 'Visa2AU voice assistant', close: 'End voice call',
      connecting: 'Connecting…',
      connected: 'Connected — start speaking. Keep browsing; the call stays open.',
      listening: 'Listening…', mute: 'Mute microphone', unmute: 'Microphone on',
      endCall: 'End call', retry: 'Try again', stays: 'The call stays alive while you browse the site.',
      assistant: 'Assistant', micBlocked: 'Microphone blocked — allow mic access and try again.',
      micMissing: 'No microphone found on this device.',
      insecure: 'A secure (https) page is needed for the microphone.',
      fail: 'Could not start the voice assistant.',
      netErr: 'Connection problem — please try again.',
      opening: 'Opening…', opened: 'Now showing ', pageFail: 'That page is not available right now.',
      ended: 'Call ended. Thank you for calling Visa2AU.',
      welcome: 'Hello, this is the Visa2AU assistant. How can I help with your visa question?',
      timeout: 'The call timed out because no audio arrived. Please start again.',
      busy: 'The assistant is busy right now — please try again in a moment.',
      expired: 'This session expired. Please start the call again.',
      cfg: 'The assistant configuration was rejected. Please try again later.',
      drop: 'The connection dropped. Please start the call again.'
    },
    ru: {
      title: 'Голосовой помощник Visa2AU', close: 'Завершить звонок',
      connecting: 'Подключение…',
      connected: 'Подключено — говорите. Можно листать сайт, звонок остаётся.',
      listening: 'Слушаю…', mute: 'Выключить микрофон', unmute: 'Включить микрофон',
      endCall: 'Завершить', retry: 'Попробовать снова', stays: 'Звонок остаётся активным, пока вы просматриваете сайт.',
      assistant: 'Помощник', micBlocked: 'Микрофон заблокирован — разрешите доступ в браузере и попробуйте снова.',
      micMissing: 'На этом устройстве не найден микрофон.',
      insecure: 'Для микрофона нужна защищённая страница (https).',
      fail: 'Не удалось запустить голосового помощника.',
      netErr: 'Проблема с соединением — попробуйте ещё раз.',
      opening: 'Открываю…', opened: 'Открыта страница ', pageFail: 'Эта страница сейчас недоступна.',
      ended: 'Звонок завершён. Спасибо, что позвонили в Visa2AU.',
      welcome: 'Здравствуйте, это помощник Visa2AU. Чем помочь с визовым вопросом?',
      timeout: 'Звонок прерван: не поступал звук. Начните заново.',
      busy: 'Помощник сейчас занят — попробуйте через минуту.',
      expired: 'Сессия истекла. Начните звонок заново.',
      cfg: 'Конфигурация помощника отклонена. Попробуйте позже.',
      drop: 'Соединение прервалось. Начните звонок заново.'
    },
    fr: {
      title: 'Assistant vocal Visa2AU', close: 'Terminer l’appel',
      connecting: 'Connexion…',
      connected: 'Connecté — parlez. Continuez à naviguer, l’appel reste ouvert.',
      listening: 'J’écoute…', mute: 'Couper le micro', unmute: 'Activer le micro',
      endCall: 'Terminer', retry: 'Réessayer', stays: 'L’appel reste actif pendant votre navigation.',
      assistant: 'Assistant', micBlocked: 'Micro bloqué — autorisez le micro dans le navigateur et réessayez.',
      micMissing: 'Aucun microphone trouvé sur cet appareil.',
      insecure: 'Une page sécurisée (https) est nécessaire pour le micro.',
      fail: 'Impossible de démarrer l’assistant vocal.',
      netErr: 'Problème de connexion — veuillez réessayer.',
      opening: 'Ouverture…', opened: 'Page affichée : ', pageFail: 'Cette page est indisponible pour le moment.',
      ended: 'Appel terminé. Merci d’avoir appelé Visa2AU.',
      welcome: 'Bonjour, ici l’assistant Visa2AU. Comment puis-je aider avec votre question de visa ?',
      timeout: 'L’appel a expiré faute d’audio. Veuillez recommencer.',
      busy: 'L’assistant est occupé — réessayez dans un instant.',
      expired: 'Cette session a expiré. Recommencez l’appel.',
      cfg: 'La configuration de l’assistant a été refusée. Réessayez plus tard.',
      drop: 'La connexion a été interrompue. Recommencez l’appel.'
    }
  };
  function T() { return I18N[CALL_LANG] || I18N.en; }
  function lang() {
    var l = (document.documentElement.lang || 'en').toLowerCase();
    return l.indexOf('ru') === 0 ? 'ru' : l.indexOf('fr') === 0 ? 'fr' : 'en';
  }

  /* ---------------- panel ---------------- */
  function injectCss() {
    if ($('v2au-voice-css')) return;
    var st = document.createElement('style');
    st.id = 'v2au-voice-css';
    st.textContent = [
      '#v2au-voice-panel{position:fixed;bottom:88px;left:20px;z-index:60;width:min(300px,calc(100vw - 40px));',
      'background:var(--v2au-voice-bg,#0f1a2e);color:#e8e6df;border:1px solid rgba(255,255,255,.15);',
      'border-radius:18px;padding:14px 16px;box-shadow:0 16px 44px rgba(0,0,0,.5);font-family:system-ui,sans-serif}',
      '#v2au-voice-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}',
      '#v2au-voice-orb{width:44px;height:44px;border-radius:50%;margin:6px auto 10px;background:#1e6bb8;opacity:.55}',
      '#v2au-voice-orb.is-listening{background:#1e6bb8;opacity:1}',
      '#v2au-voice-orb.is-speaking{background:#f0a000;opacity:1;animation:v2auPulse 1.1s ease-in-out infinite}',
      '@keyframes v2auPulse{0%,100%{transform:scale(1)}50%{transform:scale(1.12)}}',
      '#v2au-voice-controls{display:flex;gap:10px;justify-content:center;margin-top:10px}',
      '#v2au-voice-controls button{width:42px;height:42px;border-radius:50%;border:1px solid rgba(255,255,255,.22);',
      'background:rgba(255,255,255,.07);color:#e8e6df;display:flex;align-items:center;justify-content:center;cursor:pointer;padding:0}',
      '#v2au-voice-controls button:hover{background:rgba(255,255,255,.15)}',
      '#v2au-voice-mute[aria-pressed="true"]{background:rgba(255,255,255,.28)}',
      '#v2au-voice-end{background:#c8321f;border-color:#c8321f}',
      '#v2au-voice-end:hover{background:#e03a24}',
      '#v2au-voice-msg{font-size:13px;min-height:18px;margin:0}',
      '#v2au-voice-log{width:100%;font-size:12px;max-height:120px;overflow-y:auto;opacity:.72;margin-top:2px;text-align:left}',
      '@media (prefers-reduced-motion:reduce){#v2au-voice-orb.is-speaking{animation:none}}'
    ].join('');
    document.head.appendChild(st);
  }
  var MIC_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><path d="M12 19v3"/></svg>';
  var MIC_OFF_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M9 6a3 3 0 0 1 6 0v5"/><path d="M5 10v2a7 7 0 0 0 11 5.2"/><path d="M19 10v2a7 7 0 0 1-.9 3.4"/><path d="M12 19v3"/><path d="M3 3l18 18"/></svg>';
  var HANG_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M23 16.9l-3.3-3.3a2 2 0 0 0-2.8 0l-1.6 1.6a16 16 0 0 1-7.5-7.5l1.6-1.6a2 2 0 0 0 0-2.8L6.1 0 3.3 2.8C1.7 4.4 2.6 8 5.4 11.6A31 31 0 0 0 12.4 18.6c3.6 2.8 7.2 3.7 8.8 2.1z" transform="rotate(135 12 12)"/></svg>';

  function ui() {
    if (els.panel) return;
    injectCss();
    var t = T();
    var p = document.createElement('div');
    p.id = 'v2au-voice-panel';
    p.setAttribute('role', 'dialog');
    p.setAttribute('aria-label', t.title);
    p.innerHTML =
      '<div id="v2au-voice-head"><strong style="font-size:13px;font-weight:600">' + t.title + '</strong>' +
      '<button id="v2au-voice-close" aria-label="' + t.close + '" style="background:none;border:none;font-size:16px;cursor:pointer;color:inherit;opacity:.7">✕</button></div>' +
      '<div id="v2au-voice-orb" role="img" aria-label="' + t.assistant + '"></div>' +
      '<p id="v2au-voice-msg">' + t.connecting + '</p>' +
      '<div id="v2au-voice-controls">' +
      '<button id="v2au-voice-mute" aria-pressed="false" aria-label="' + t.mute + '" title="' + t.mute + '">' + MIC_SVG + '</button>' +
      '<button id="v2au-voice-end" aria-label="' + t.endCall + '" title="' + t.endCall + '">' + HANG_SVG + '</button>' +
      '</div>' +
      '<p style="font-size:10px;opacity:.5;margin:2px 0 0">' + t.stays + '</p>' +
      '<button id="v2au-voice-retry" hidden style="margin-top:6px;padding:6px 12px;border-radius:8px;border:1px solid currentColor;background:transparent;color:inherit;font-size:12px;cursor:pointer">' + t.retry + '</button>' +
      '<div id="v2au-voice-log"></div>';
    document.body.appendChild(p);
    els.panel = p;
    els.msg = $('v2au-voice-msg'); els.log = $('v2au-voice-log');
    els.retry = $('v2au-voice-retry'); els.orb = $('v2au-voice-orb');
    els.mute = $('v2au-voice-mute');
    // A user-initiated close must close the PANEL too: leaving it on screen read
    // as "the window will not close".
    $('v2au-voice-close').addEventListener('click', function () { stop(null, true); });
    $('v2au-voice-end').addEventListener('click', function () { stop(null, true); });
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

  function orbState(s) { if (els.orb) els.orb.className = s || ''; }

  function say(t, log) {
    if (!els.msg) ui();
    els.msg.textContent = t;
    if (log && els.log) {
      var d = document.createElement('div');
      d.textContent = t;
      els.log.appendChild(d);
      els.log.scrollTop = els.log.scrollHeight;
    }
  }

  function b64(buf) {
    var bytes = new Uint8Array(buf), bin = '', chunk = 0x8000;
    for (var i = 0; i < bytes.length; i += chunk)
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    return btoa(bin);
  }

  /* ---------------- token ---------------- */
  function getToken(l) {
    return fetch(TOKEN_ENDPOINT + '?lang=' + encodeURIComponent(l))
      .then(function (r) { if (!r.ok) throw new Error('auth'); return r.json(); })
      .then(function (d) {
        if (!d.url) throw new Error('auth');
        PH_AGENT = d.agent || PH_AGENT;
        PH_PROJECT = d.project || PH_PROJECT;
        return d.url;
      });
  }

  /* ---------------- soft navigation (the call survives browsing) ------------ */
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

  /* Resolve to {ok, path, title} — never navigate the document away, because a
     full page load would kill the call. A 404 or a missing <main> goes back to
     the agent so it can offer a different page instead. */
  function softGo(url) {
    say(T().opening, false);
    return fetch(url, { headers: { 'X-V2AU-Soft': '1' } })
      .then(function (r) { if (!r.ok) throw new Error('http ' + r.status); return r.text(); })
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
        tellAgent('User is now viewing ' + p);
      } else {
        say(T().pageFail, false);
      }
    });
  }, true);

  window.addEventListener('popstate', function () { if (active) softGo(location.pathname); });

  /* The cheapest way to tell the agent where the caller is. */
  function tellAgent(text) {
    if (ws && ws.readyState === 1) ws.send(JSON.stringify({ type: 'add_system_message', text: text }));
  }

  /* ---------------- audio ---------------- */
  /* Capture at the device's native rate and resample to 16 kHz in JS: asking an
     AudioContext for {sampleRate:16000} throws on some devices and kills the
     call before any audio is sent. */
  function downsample(buf, fromRate, toRate) {
    if (fromRate === toRate) return buf;
    var ratio = fromRate / toRate, outLen = Math.round(buf.length / ratio), out = new Float32Array(outLen);
    for (var i = 0; i < outLen; i++) {
      var pos = i * ratio, i0 = Math.floor(pos), i1 = Math.min(i0 + 1, buf.length - 1);
      out[i] = buf[i0] + (buf[i1] - buf[i0]) * (pos - i0);
    }
    return out;
  }

  function toPcm16(float32) {
    var pcm = new Int16Array(float32.length);
    for (var i = 0; i < float32.length; i++) {
      var s = Math.max(-1, Math.min(1, float32[i]));
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
    }
    return pcm;
  }

  function pushPcm(pcm) {
    if (!pcm || !pcm.length) return;
    if (micLen + pcm.length > micBuf.length) {
      var grown = new Int16Array(Math.max(micBuf.length * 2, micLen + pcm.length));
      grown.set(micBuf.subarray(0, micLen));
      micBuf = grown;
    }
    micBuf.set(pcm, micLen);
    micLen += pcm.length;
    // Cap at 2 s: if the ticker ever stalls, drop the oldest rather than grow.
    if (micLen > IN_RATE * 2) {
      var drop = micLen - IN_RATE * 2;
      micBuf.copyWithin(0, drop, micLen);
      micLen -= drop;
    }
  }

  function takeFrame() {
    if (micLen < FRAME) return null;
    var f = new Int16Array(FRAME);
    f.set(micBuf.subarray(0, FRAME));
    micBuf.copyWithin(0, FRAME, micLen);
    micLen -= FRAME;
    return f;
  }

  /* The graph is wired only after ready_to_start_conversation, but the stream is
     requested in the click: iOS refuses getUserMedia outside a user gesture. */
  function attachMic() {
    if (!micPromise) return;
    micPromise.then(function (stream) {
      mediaStream = stream;
      if (!ctx) return;
      if (!ctx.createScriptProcessor) { stop(T().fail); return; }
      try { if (ctx.state === 'suspended') ctx.resume(); } catch (e) {}
      stats.ctxState = ctx.state;
      var src = ctx.createMediaStreamSource(stream);
      sp = ctx.createScriptProcessor(1024, 1, 1);
      sp.onaudioprocess = function (e) {
        stats.spFired++;
        stats.ctxState = ctx ? ctx.state : 'gone';
        if (!active) return;
        // Always capture, so the queue has audio even while the gate is closed.
        pushPcm(toPcm16(downsample(e.inputBuffer.getChannelData(0), ctx.sampleRate, IN_RATE)));
      };
      /* Pull the processor through a REAL destination node: a chain whose output
         is silent (gain 0) may never be processed, and then onaudioprocess never
         fires — the caller's audio is never captured and the agent hears nothing.
         A MediaStreamAudioDestination never reaches the speakers, so there is no
         echo either. */
      /* Pull the processor TWO ways. A node whose output goes only to a silent
         branch may never be processed, and then onaudioprocess never fires and
         nothing is captured. One branch is a real MediaStream destination (never
         reaches the speakers), the other a gain of 0 into the output device —
         neither is audible, so there is no echo. */
      src.connect(sp);
      try { sp.connect(ctx.createMediaStreamDestination()); } catch (e) {}
      var g = ctx.createGain();
      g.gain.value = 0;
      g.connect(ctx.destination);
      sp.connect(g);

    }).catch(function (err) {
      var t = T(), name = (err && err.name) || '', msg;
      if (err && err.message === 'insecure') msg = t.insecure;
      else if (name === 'NotAllowedError' || name === 'SecurityError') msg = t.micBlocked;
      else if (name === 'NotFoundError' || name === 'OverconstrainedError') msg = t.micMissing;
      else msg = t.micBlocked;
      stop(msg);
    });
  }

  function pcmFloat(b64data) {
    var bin, bytes, i;
    try { bin = atob(b64data); } catch (e) { return null; }
    bytes = new Uint8Array(bin.length);
    for (i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    var pcm = new Int16Array(bytes.buffer), f = new Float32Array(pcm.length);
    for (i = 0; i < pcm.length; i++) f[i] = pcm[i] / 0x8000;
    return f;
  }

  function playPcm(b64data) {
    if (!ctx) return;
    var f = pcmFloat(b64data);
    if (!f || !f.length) return;
    if (ctx.state === 'suspended') { try { ctx.resume(); } catch (e) {} }
    var buf = ctx.createBuffer(1, f.length, OUT_RATE);
    buf.getChannelData(0).set(f);
    var now = ctx.currentTime;
    if (nextPlayTime < now + 0.02) nextPlayTime = now + 0.02;
    var node = ctx.createBufferSource();
    node.buffer = buf;
    node.connect(ctx.destination);
    node.start(nextPlayTime);
    nextPlayTime += buf.duration;
    playing.push(node);
    orbState('is-speaking');
    node.onended = function () {
      playing = playing.filter(function (x) { return x !== node; });
      if (playing.length === 0) { speechEndAt = Date.now(); orbState(active ? 'is-listening' : ''); }
    };
  }

  function clearPlayback() {
    playing.forEach(function (n) { try { n.stop(); } catch (e) {} });
    playing = []; nextPlayTime = 0; speechEndAt = Date.now();
    orbState(active ? 'is-listening' : '');
  }

  /* Half-duplex gate: WebAudio playback gives no echo reference, so the agent
     would hear itself through our microphone and interrupt itself.
     Judge it on the PLAYBACK TIMELINE, not only on start/finish events: the
     server does not always emit assistant_finished_speaking, and a latched
     `speaking` flag made every frame silence for the rest of the call — which
     reads exactly as "the mic is not picking up". */
  function speakingNow() {
    if (playing.length === 0) { speaking = false; return false; }
    if (!ctx) { speaking = false; return false; }
    if (ctx.currentTime <= nextPlayTime + 0.15) return true;
    // The audio timeline is already in the past: nothing is audible any more.
    speaking = false;
    return false;
  }

  function gateOpen() {
    if (muted) return false;
    if (speakingNow()) return false;
    return (Date.now() - speechEndAt) > 350;
  }

  /* RULE 1: audio must never stop, or the server closes 4506 after 60 s. Every
     tick sends a frame — mic audio when the gate is open, silence when it is not
     (mute and the assistant's own turn are silence, never a pause). */
  function startTicker() {
    if (ticker) return;
    var silence = b64(new Int16Array(FRAME).buffer);
    ticker = setInterval(function () {
      if (!ws || ws.readyState !== 1 || !active) return;
      var frame = gateOpen() ? takeFrame() : null;
      var audio = frame ? b64(frame.buffer) : silence;
      stats.frames++;
      if (frame) stats.micFrames++;
      stats.speaking = speaking; stats.muted = muted; stats.ctxState = ctx ? ctx.state : 'gone';
      ws.send(JSON.stringify({ type: 'audio_chunk', audio: audio }));
    }, TICK);
  }

  function stopTicker() {
    if (ticker) { clearInterval(ticker); ticker = null; }
  }

  /* ---------------- client tool ---------------- */
  function handleToolCall(tc) {
    var id = tc && tc.tool_call_id;
    function reply(output, isError) {
      if (!id || !ws || ws.readyState !== 1) return;
      var out = isError
        ? { ok: false, error: String(output) }
        : { ok: true, path: String(output) };
      ws.send(JSON.stringify({ type: 'tool_call_output', tool_call_id: id, output: out }));
    }
    if (!tc || tc.tool_name !== 'navigate_website') {
      reply('unknown tool: ' + (tc && tc.tool_name), true);
      return;
    }
    var p = (tc.parameters || {}).path || '/';
    var u;
    try { u = new URL(p, location.origin); } catch (e) { u = null; }
    if (!u || u.origin !== location.origin) { reply('rejected: off-site path', true); return; }
    var target = u.pathname + (u.hash || '');
    softGo(target).then(function (res) {
      if (!res.ok) {
        // Keep the call alive and let the agent pick another page.
        reply('could not open ' + target + ' (' + res.error + ') — offer the caller a different page', true);
        return;
      }
      history.pushState({ v2auSoft: 1 }, '', target);
      say(T().opened + res.title, true);
      tellAgent('User is now viewing ' + target);
      reply(target, false);
    });
  }

  /* ---------------- lifecycle ---------------- */
  function start() {
    if (active || connecting) return;
    connecting = true;
    CALL_LANG = lang();                  // before ui(), so the panel is localized
    ui();
    if (els.retry) els.retry.hidden = true;

    /* ONE AudioContext, created and resumed synchronously in the click: iOS will
       not start a context created after an await, and an unlocked context is
       silent in both directions. Share it for mic and playback. */
    try {
      ctx = new (window.AudioContext || window.webkitAudioContext)();
      if (ctx.state === 'suspended') ctx.resume();
      var unlock = ctx.createBuffer(1, 1, 22050), u1 = ctx.createBufferSource();
      u1.buffer = unlock; u1.connect(ctx.destination); u1.start(0);
    } catch (e) {
      connecting = false;
      stop(T().fail);
      return;
    }

    micPromise = null;
    if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
      // Requested in the gesture and held until the config is accepted.
      micPromise = navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }
      });
      micPromise.catch(function () {});     // the rejection is read in attachMic
    }

    say(T().connecting);
    getToken(CALL_LANG).then(function (url) {
      ws = new WebSocket(url);
      ws.onopen = function () {
        ws.send(JSON.stringify({
          type: 'config',
          agent: PH_AGENT,
          project: PH_PROJECT,
          input_format: 'pcm_' + IN_RATE,
          output_format: 'pcm_' + OUT_RATE,
          generate_welcome_message: false,   // the opener must match the page locale
          welcome_message: T().welcome,
          is_welcome_message_interruptible: true
        }));
      };
      ws.onmessage = function (m) {
        var ev;
        try { ev = JSON.parse(m.data); } catch (e) { return; }
        var t = ev.type;
        stats.lastEvent = t;
        if (t === 'audio_chunk' && ev.audio) lastAudioAt = Date.now();
        if (t === 'ready_to_start_conversation') {
          active = true; connecting = false;
          orbState('is-listening');
          say(T().connected);
          attachMic();
          startTicker();          // RULE 1: frames flow from here on, silence included
        } else if (t === 'conversation_created') {
          if (els.log) { var d = document.createElement('div'); d.textContent = '· call started'; els.log.appendChild(d); }
        } else if (t === 'audio_chunk') {
          if (ev.audio) playPcm(ev.audio);
          if (ev.text) turnText += ev.text;
        } else if (t === 'assistant_started_speaking') {
          speaking = true; stats.speaking = true;
        } else if (t === 'assistant_finished_speaking') {
          speaking = false; speechEndAt = Date.now();
          var said = (turnText || '').trim();
          if (said) say('🗣 ' + said.slice(0, 140), true);
          turnText = '';
          orbState(active ? 'is-listening' : '');
        } else if (t === 'interrupted_response') {
          speaking = false; turnText = '';
          clearPlayback();
        } else if (t === 'input_text') {
          if (ev.text) say('🧑 ' + String(ev.text).slice(0, 140), true);
        } else if (t === 'tool_call') {
          handleToolCall(ev);
        } else if (t === 'assistant_ended_conversation') {
          // The server does not close the socket: play out, then close politely.
          var left = Math.max(0, nextPlayTime - (ctx ? ctx.currentTime : 0));
          say(T().ended, true);
          setTimeout(function () { stop(null, true); }, Math.min(9000, Math.round(left * 1000) + 800));
        } else if (t === 'error') {
          var msg = ((ev.error || {}).message) || ev.message || 'unknown';
          say('Error: ' + msg, true);
          if (ev.fatal) stop(null);
        } else if (t === 'warning') {
          var w = ((ev.warning || {}).message) || ev.message || '';
          if (w) say('⚠ ' + String(w).slice(0, 120), true);
        }
      };
      ws.onclose = function (e) {
        if (stopping) { stopping = false; return; }
        var code = (e && e.code) || 0, t = T(), msg;
        stats.closeCode = code;
        if (code === 4505) msg = t.ended;                                        // normal cap
        else if (code === 4506) msg = t.timeout;                                  // no input
        else if (code === 4800) msg = t.expired;                                  // session gone
        else if (code === 4004 || code === 4010 || code === 4429) msg = t.busy;    // capacity
        else if (code >= 4100 && code <= 4323) msg = t.cfg;                        // config rejected
        else if (code === 1006 || code === 1012 || code === 1001) msg = t.drop;    // abnormal
        else msg = t.netErr;
        // The code goes in the visible line: a phone screenshot is the only report.
        say(msg + ' (ws ' + code + ')', true);
        stop(msg);
      };
      ws.onerror = function () { if (!stopping) say(T().netErr, true); };
    }).catch(function () {
      connecting = false;
      stop(T().fail);
    });
  }

  function stop(msg, closePanel) {
    var was = active || connecting;
    active = false; connecting = false; stopping = !!ws;
    stopTicker();
    try { if (sp) sp.disconnect(); } catch (e) {}
    try { if (mediaStream) mediaStream.getTracks().forEach(function (t) { t.stop(); }); } catch (e) {}
    try { if (ctx) ctx.close(); } catch (e) {}
    ctx = null; sp = null; mediaStream = null; micPromise = null; micLen = 0;
    clearPlayback();
    speaking = false; turnText = '';
    try { if (ws) ws.close(1000); } catch (e) {}
    ws = null;
    if (closePanel) {
      if (els.panel) { try { els.panel.remove(); } catch (e) {} }
      els = {};
      return;
    }
    if (msg) say(msg, true);
    else if (was && els.msg) say(T().ended, true);
    if (els.retry && msg) els.retry.hidden = false;
  }

  window.__v2auVoiceStart = start;
  window.__v2auVoiceStop = function () { stop(null, true); };
})();
