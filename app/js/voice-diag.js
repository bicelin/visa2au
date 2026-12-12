// V2AU voice diagnostic — external file (CSP: inline scripts are blocked site-wide)
(function () {
  'use strict';
  var results = [];
  var out = null, reportEl = null, btn = null;

  function row(name, cls, detail) {
    results.push({ test: name, status: cls, detail: String(detail).slice(0, 300) });
    var d = document.createElement('div');
    d.className = 'row ' + cls;
    var n = document.createElement('div');
    n.className = 'name';
    n.textContent = name + ' — ' + cls.toUpperCase();
    var p = document.createElement('pre');
    p.textContent = String(detail);
    d.appendChild(n); d.appendChild(p);
    out.appendChild(d);
  }

  function run() {
    btn.disabled = true;
    btn.textContent = 'Running…';
    results = [];
    out.innerHTML = '';
    reportEl.textContent = '';
    var t0 = Date.now();

    // 1. Secure context + MediaDevices
    try {
      var hasMD = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
      row('Secure context + MediaDevices', hasMD ? 'ok' : 'bad',
        'isSecureContext=' + isSecureContext + ' mediaDevices=' + (typeof navigator.mediaDevices) + ' getUserMedia=' + hasMD);
    } catch (e) { row('Secure context + MediaDevices', 'bad', e.message); }

    // 2. Microphone permission (the real getUserMedia call)
    var micStream = null;
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
      .then(function (s) {
        micStream = s;
        var tr = s.getAudioTracks();
        row('Microphone access', 'ok', 'granted; ' + tr.length + ' track(s)');
      })
      .catch(function (e) { row('Microphone access', 'bad', (e.name || 'Error') + ': ' + e.message); })
      .then(function () {
        if (micStream) micStream.getTracks().forEach(function (t) { t.stop(); });
      })
      .then(step3);
  }

  var tok = null;
  function step3() {
    // 3. Token mint (no Turnstile)
    fetch('/api/voice-livekit-token?lang=en', { method: 'GET' })
      .then(function (t) { return t.json().then(function (j) { return { status: t.status, j: j }; }); })
      .then(function (r) {
        tok = r.j;
        row('Token mint HTTP ' + r.status, (r.status === 200 && r.j && r.j.token) ? 'ok' : 'bad',
          'url=' + (r.j && r.j.url) + ' token=' + (r.j && r.j.token ? 'present' : (r.j && r.j.error || 'MISSING')));
        step4();
      })
      .catch(function (e) { row('Token mint', 'bad', e.message); step4(); });
  }

  function step4() {
    // 4. Signaling WSS 443/tcp — report the REAL result
    var wst = Date.now();
    var opened = false;
    var wsErr = '';
    var ws = null;
    try { ws = new WebSocket((tok && tok.url) || 'wss://voice.visa2.au'); } catch (e) { wsErr = e.message; }
    var wsDone = new Promise(function (res) {
      if (!ws) { res(); return; }
      ws.onopen = function () { opened = true; try { ws.close(); } catch (_) {} res(); };
      ws.onerror = function () { wsErr = wsErr || 'WebSocket error event'; res(); };
      setTimeout(function () { if (!opened) res(); }, 8000);
    });
    wsDone.then(function () {
      row('Signaling WSS 443/tcp (' + (Date.now() - wst) + 'ms)', opened ? 'ok' : 'bad',
        opened ? 'WebSocket to voice.visa2.au opened' : 'could not open: ' + (wsErr || 'timed out'));
      step5();
    });
  }

  function step5() {
    // 5. STUN over UDP 7882 (server's media/STUN port)
    var done5 = false;
    function finish5(cls, msg) { if (done5) return; done5 = true; row('STUN over UDP 7882', cls, msg); step6(); }
    try {
      var pc = new RTCPeerConnection({ iceServers: [{ urls: 'stun:voice.visa2.au:7882' }] });
      var sawCandidate = false;
      pc.onicecandidate = function (e) { if (e.candidate) sawCandidate = true; };
      pc.onicegatheringstatechange = function () {
        if (pc.iceGatheringState === 'complete') {
          if (sawCandidate) finish5('ok', 'ICE gathering completed — outbound UDP to 7882 works');
          else finish5('warn', 'gathering finished with zero candidates — STUN/UDP egress blocked');
        }
      };
      setTimeout(function () {
        if (!done5) finish5(sawCandidate ? 'ok' : 'warn',
          sawCandidate ? 'candidates gathered (STUN not reported complete within 8s, UDP likely OK)' : 'no candidates after 8s — outbound UDP 7882 blocked on this network');
        try { pc.close(); } catch (_) {}
      }, 8000);
      pc.createOffer().then(function (o) { pc.setLocalDescription(o); })
        .catch(function (e) { finish5('bad', 'createOffer failed: ' + e.message); });
    } catch (e) { finish5('bad', 'RTCPeerConnection unavailable: ' + e.message); }
  }

  function step6() {
    // 6. Full WebRTC connection using the REAL vendored LiveKit SDK (same code path as the panel)
    var done6 = false;
    function finish6(cls, msg) { if (done6) return; done6 = true; row('Full LiveKit connect (SDK)', cls, msg); }
    if (!tok || !tok.token) { finish6('bad', 'skipped — no token from step 3'); }
    else {
      var s = document.createElement('script');
      s.src = '/js/vendor/livekit-client.umd.js';
      s.onload = function () {
        var LK = window.LivekitClient || window.LiveKitClient || null;
        if (!LK) { finish6('bad', 'LivekitClient global missing after load'); return; }
        var room = null;
        var t6 = setTimeout(function () {
          finish6('bad', 'connect did not finish in 20s — network path to server is broken on this device');
          try { if (room) room.disconnect(); } catch (_) {}
        }, 20000);
        try {
          room = new LK.Room({ adaptiveStream: false, dynacast: false });
          room.on(LK.RoomEvent.Connected, function () {
            if (done6) return;
            clearTimeout(t6);
            finish6('ok', 'connected to LiveKit' + (room.engine && room.engine.roomName ? ' (room ' + room.engine.roomName + ')' : '') + ' — media path works');
            setTimeout(function () { try { room.disconnect(); } catch (_) {} }, 1000);
          });
          room.on(LK.RoomEvent.Disconnected, function (reason) {
            if (!done6) { clearTimeout(t6); finish6('bad', 'disconnected: ' + reason); }
          });
          room.connect(tok.url, tok.token, {});
        } catch (e) {
          clearTimeout(t6);
          finish6('bad', e.message || String(e));
        }
      };
      s.onerror = function () { finish6('bad', 'could not load livekit-client.umd.js'); };
      document.head.appendChild(s);
    }

    // final report
    setTimeout(function () {
      var ms = Date.now() - t0;
      reportEl.textContent = 'V2AU-VOICE-DIAG\n' + new Date().toISOString() + '\nua: ' + navigator.userAgent +
        '\nplatform: ' + navigator.platform + '\nnettype: ' + (navigator.connection ? (navigator.connection.effectiveType + ' down=' + Math.round(navigator.connection.downlink * 10) / 10 + 'Mbps') : 'n/a') +
        '\ntotal_ms: ' + ms + '\n' + JSON.stringify(results, null, 1);
      btn.disabled = false;
      btn.textContent = 'Run again';
    }, 24000);
  }

  document.addEventListener('DOMContentLoaded', function () {
    btn = document.getElementById('go');
    out = document.getElementById('out');
    reportEl = document.getElementById('report');
    btn.addEventListener('click', run);
  });
})();
