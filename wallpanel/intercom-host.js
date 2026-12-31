/* Only the authenticated top-level document owns the visible microphone button,
   trusted press/release, recording and upload. The sandbox may only arm or cancel. */
var voice = (function () {
  'use strict';
  var frame = document.getElementById('panel');
  var cfg = JSON.parse(frame.getAttribute('data-intercom'));
  var port, online, button, icon, caption, armed, active, granted = false;
  var mime = 'audio/webm;codecs=opus', limit = 1048576;
  var shape = '<path d="M12 19v3M19 10v2a7 7 0 0 1-14 0v-2"/><rect x="9" y="2" width="6" height="13" rx="3"/>';
  var cross = '<path d="M6 6l12 12M6 18L18 6"/>';
  function emit(phase, data) {
    if (!port) return;
    data = data || {};
    data.phase = phase;
    port.postMessage(data);
  }
  function announce() {
    emit('rooms', {rooms:cfg.rooms, multi:cfg.multi !== false, delay:cfg.delay || 2});
  }
  function configure(next) {
    var keys = Object.keys(cfg.rooms);
    if (cfg.epoch === next.epoch && (cfg.multi !== false) === next.multi &&
        (cfg.delay || 2) === next.delay && keys.length === Object.keys(next.rooms).length &&
        keys.every(function (k) {
          return cfg.rooms[k] === next.rooms[k] && cfg.labels[k] === next.labels[k];
        })) return;
    cancel();
    cfg = next;
    announce();
  }
  function stop(stream) {
    if (stream) stream.getTracks().forEach(function (track) {
      track.onended = track.onmute = null;
      track.stop();
    });
  }
  function hide() {
    frame.style.pointerEvents = '';
    if (button) button.remove();
    button = caption = icon = armed = null;
  }
  function finish(phase, data) {
    var a = active;
    active = null;
    hide();
    if (a) {
      clearTimeout(a.timer);
      if (a.rec) {
        a.rec.onstart = a.rec.onerror = a.rec.onstop = a.rec.ondataavailable = null;
        try { if (a.rec.state !== 'inactive') a.rec.stop(); } catch (ignore) {}
      }
      stop(a.stream);
      if (a.xhr) a.xhr.abort();
      a.parts = a.stream = a.rec = a.xhr = null;
    }
    if (phase) emit(phase, data);
  }
  function cancel(escape) {
    if (armed || active) finish('cancel', {clear:true, escape:escape === true});
  }
  function fail(message) { finish('error', {message:message}); }
  function permitted() {
    return online && !document.hidden && document.hasFocus() && navigator.onLine !== false;
  }
  function upload(a) {
    if (active !== a) return;
    var late = Date.now() - a.deadline;
    if (!permitted() || late < 0 || late > 300 || performance.now() > a.due + 300) return cancel();
    var id = '', req = a.xhr = new XMLHttpRequest();
    try {
      crypto.getRandomValues(new Uint8Array(16)).forEach(function (v) {
        id += ('0' + v.toString(16)).slice(-2);
      });
      req.open('POST', 'intercom');
      req.timeout = 100000;
      req.setRequestHeader('Content-Type', mime);
      req.setRequestHeader('X-Wallpanel-View', frame.getAttribute('data-proof'));
      req.setRequestHeader('X-Intercom-Id', id);
      req.setRequestHeader('X-Intercom-Epoch', cfg.epoch);
      req.setRequestHeader('X-Intercom-Rooms', a.keys.join(','));
      req.onloadend = function () {
        if (active !== a) return;
        var results = {}, response;
        try { if (req.status === 200) response = JSON.parse(req.responseText).results; } catch (ignore) {}
        a.keys.forEach(function (k) {
          var v = response && response[k];
          results[k] = typeof v === 'string' && /^(handed|unavailable|failed|unclear|busy)$/.test(v) ?
            v : req.status >= 400 && req.status < 500 ? 'failed' : 'unclear';
        });
        a.xhr = null;
        finish('result', {results:results});
      };
      emit('sending');
      req.send(new Blob(a.parts, {type:mime}));
      a.parts = null;
    } catch (e) { fail('Übertragung unklar'); }
  }
  function stopped(a) {
    if (active !== a) return;
    stop(a.stream);
    a.stream = null;
    if (!a.released || !a.size || !permitted() || Date.now() - a.released > 1500)
      return fail('Aufnahme verworfen');
    clearTimeout(a.timer);
    var delay = a.group ? (cfg.delay || 2) * 1000 : 0;
    a.deadline = Date.now() + delay;
    a.due = performance.now() + delay;
    if (!delay) return upload(a);
    emit('grace', {seconds:delay / 1000});
    a.timer = setTimeout(function () { upload(a); }, delay);
  }
  function outside(e, box) {
    var x = (e.clientX - box.left) / box.width - 0.5;
    var y = (e.clientY - box.top) / box.height - 0.5;
    return x*x + y*y > 0.25;
  }
  function release(e, id) {
    var a = active;
    if (!e.isTrusted || !a || a.id !== id || a.released) return;
    e.preventDefault();
    a.id = null;
    if (a.permission) return;
    if (!a.started || !permitted() || (a.box && outside(e,a.box))) return finish('cancel');
    var duration = performance.now() - a.started;
    if (duration < 350) return fail('Mindestens 0,35 Sekunden sprechen');
    if (duration >= 20000 || Date.now() - a.wall >= 20000) return fail('Zeit abgelaufen');
    a.released = Date.now();
    clearTimeout(a.timer);
    hide();
    try {
      a.timer = setTimeout(function () { if (active === a) fail('Aufnahme verworfen'); }, 1500);
      a.rec.stop();
      stop(a.stream);
      a.stream = null;
    } catch (err) { fail('Aufnahmefehler'); }
  }
  function display(a) {
    emit('recording', {outside:a.outside, seconds:a.seconds});
  }
  function tick(a) {
    if (active !== a || a.released) return;
    var elapsed = performance.now() - a.started;
    if (!permitted() || elapsed >= 20000 || Date.now() - a.wall >= 20000)
      return fail('Aufnahme verworfen');
    a.seconds = Math.floor(elapsed / 1000);
    display(a);
    a.timer = setTimeout(function () { tick(a); }, (a.seconds + 1) * 1000 - elapsed);
  }
  // Permission dialogs can take focus and cancel the original pointer.
  // Never retain audio or turn this gesture into a recording on return.
  function permissionReady() {
    if (!active || !active.permission || !active.approved) return;
    if (!online || document.hidden || navigator.onLine === false) return cancel();
    if (!document.hasFocus()) return;
    granted = true;
    finish('ready');
  }
  function record(a, stream) {
    if (active !== a) return stop(stream);
    if (a.permission) {
      stop(stream);
      a.approved = true;
      return permissionReady();
    }
    a.stream = stream;
    if (!permitted()) return cancel();
    if (a.id === null) return finish('cancel');
    var track = stream.getAudioTracks()[0];
    if (!track || track.muted || track.readyState !== 'live') return fail('Mikrofon nicht bereit');
    track.onended = track.onmute = function () {
      if (active === a && !a.released) {
        granted = false;
        fail('Mikrofon getrennt');
      }
    };
    var rec = a.rec = new MediaRecorder(stream, {mimeType:mime, audioBitsPerSecond:48000});
    rec.onerror = function () { if (active === a) fail('Aufnahmefehler'); };
    rec.onstop = function () { stopped(a); };
    rec.ondataavailable = function (e) {
      if (active !== a || !e.data.size) return;
      a.size += e.data.size;
      if (a.size > limit) return fail('Aufnahme zu groß');
      a.parts.push(e.data);
    };
    rec.onstart = function () {
      if (active !== a || a.released) return;
      clearTimeout(a.timer);
      a.started = performance.now();
      a.wall = Date.now();
      button.style.boxShadow = 'inset 0 2px 6px #57300b,0 0 0 5px #f7c37444';
      tick(a);
    };
    rec.start();
  }
  function press(e, id) {
    if (!e.isTrusted || active || !armed || !permitted() || e.target !== button) return;
    e.preventDefault();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia ||
        !window.MediaRecorder || !MediaRecorder.isTypeSupported || !MediaRecorder.isTypeSupported(mime))
      return fail('Mikrofon oder WebM nicht verfügbar');
    var a = active = {id:id, keys:armed.keys, group:armed.group, permission:!granted,
      outside:false, seconds:0, parts:[], size:0};
    emit('permission');
    a.timer = setTimeout(function () { if (active === a) fail('Mikrofon nicht bereit'); }, 15000);
    function denied() {
      if (active !== a) return;
      granted = false;
      fail('Mikrofon in Fully und Android erlauben');
    }
    try {
      if (typeof id === 'number') {
        a.box = button.getBoundingClientRect();
        // Chromium can route a fast drag into the out-of-process frame before
        // pending capture takes effect. Ignore additional touches until release.
        frame.style.pointerEvents = 'none';
        button.focus();
        button.setPointerCapture(id);
      }
      navigator.mediaDevices.getUserMedia({audio:true}).then(function (stream) {
        record(a, stream);
      }).catch(denied);
    } catch (err) { denied(); }
  }
  function arm(msg) {
    if (active) return;
    hide();
    var keys = msg.keys, r = msg.rect;
    if (!permitted() || !Array.isArray(keys) || !keys.length || keys.length > 7 ||
        keys.some(function (k,i) {
          return typeof k !== 'string' || keys.indexOf(k) !== i ||
            !Object.prototype.hasOwnProperty.call(cfg.rooms,k);
        }) || !Array.isArray(r) || r.length !== 4 ||
        r.some(function (x) { return typeof x !== 'number' || !isFinite(x) || x < 0; }) ||
        r[2] < 44 || r[2] > 220 || Math.abs(r[2]-r[3]) > 2 ||
        r[0]+r[2] > innerWidth || r[1]+r[3] > innerHeight) return;
    if (keys.length > 1 && cfg.multi === false) {
      return emit('error', {clear:true, message:'Mehrfachdurchsagen gesperrt. Bitte nur einen Raum wählen.'});
    }
    armed = {keys:keys, group:keys.length > 1};
    button = document.createElement('button');
    button.id = 'wpMic';
    var labels = keys.map(function (k) { return cfg.labels[k]; });
    button.setAttribute('aria-label', 'Zum Sprechen halten · ' + labels.join(', '));
    button.style.cssText = 'touch-action:none;user-select:none;-webkit-user-select:none;' +
      '-webkit-tap-highlight-color:transparent;outline-color:#ffdea2;border-radius:50%;box-sizing:border-box;padding:0;' +
      'background:linear-gradient(158deg,#fff1bc,#efc47e 43%,#c99751 82%,#9b6b34);' +
      'color:#33200e;border:1.5px solid #ffdfa3;left:' + r[0] + 'px;top:' + r[1] +
      'px;width:' + r[2] + 'px;height:' + r[3] + 'px';
    button.innerHTML = '<svg style="position:absolute;left:28%;top:28%;width:44%;height:44%;pointer-events:none" ' +
      'viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"></svg>' +
      '<span style="position:absolute;bottom:13%;left:10%;width:80%;pointer-events:none"></span>';
    icon = button.firstChild;
    icon.innerHTML = shape;
    caption = button.lastChild;
    caption.style.font = 'bold ' + Math.round(r[2]/9) + 'px Arial,sans-serif';
    caption.textContent = labels.length === 1 ? labels[0] : labels.length + ' Räume';
    button.oncontextmenu = function (e) { e.preventDefault(); };
    button.onpointerdown = function (e) { if (e.isPrimary && !e.button) press(e,e.pointerId); };
    button.onpointermove = function (e) {
      var a = active;
      if (!a || a.id !== e.pointerId || !e.isTrusted) return;
      var out = outside(e,a.box);
      if (out === a.outside) return;
      a.outside = out;
      icon.innerHTML = out ? cross : shape;
      if (a.started) display(a);
    };
    button.onpointerup = function (e) { release(e,e.pointerId); };
    button.onpointercancel = button.onlostpointercapture = function (e) {
      if (!active || active.id !== e.pointerId) return;
      if (active.permission) active.id = null;
      else finish('cancel');
    };
    button.onkeydown = function (e) {
      if (!e.repeat && (e.key === ' ' || e.key === 'Enter')) press(e,e.key);
    };
    button.onkeyup = function (e) { release(e,e.key); };
    document.body.appendChild(button);
  }
  function bind(e) {
    if (port || e.source !== frame.contentWindow || e.origin !== 'null' ||
        e.data !== 'voice:' + frame.getAttribute('data-frame') || e.ports.length !== 1) return;
    port = e.ports[0];
    window.removeEventListener('message', bind);
    port.onmessage = function (event) {
      var m = event.data;
      if (!m) return;
      if (m.op === 'arm') arm(m);
      else if (m.op === 'cancel') finish();
    };
    announce();
  }
  window.addEventListener('message', bind);
  window.addEventListener('keydown', function (e) { if (e.key === 'Escape') cancel(true); });
  window.addEventListener('focus', permissionReady);
  window.addEventListener('blur', function () {
    if (!document.hasFocus() && !(active && active.permission && !document.hidden)) cancel();
  });
  window.addEventListener('offline', cancel);
  document.addEventListener('visibilitychange', function () { if (document.hidden) cancel(); });
  return function (data) {
    if (data && data.t === 'intercom') return configure(data);
    if (!data || /^\{"t":"status"/.test(data)) {
      online = false;
      cancel();
    } else if (/^\{"t":"init"/.test(data)) online = true;
  };
}());
