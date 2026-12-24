(function () {
  'use strict';
  var frame = document.getElementById('panel'), port, socket, timer, stopped, online, check, paused;
  var delay = 1000, proof = frame.getAttribute('data-proof');
  var url = location.protocol==='https:' ? 'wss://' : 'ws://';
  url += location.host + location.pathname + 'ws';
  if (window!==window.top||!('sandbox' in frame)||!window.MessageChannel) return;
  var alarm = typeof createAlarmHost==='function'&&createAlarmHost(function (data) {
    if (online&&socket&&socket.readyState===1) socket.send(JSON.stringify(data));
  });

  function action(event) {
    var raw = event.data, m, k;
    if (!online||!socket||socket.readyState!==1||typeof raw!=='string'||raw.length > 2048) return;
    try { m = JSON.parse(raw); } catch (e) { return; }
    if (!m||typeof m.id!=='string'||!/^[a-zA-Z][a-zA-Z0-9_-]{0,62}$/.test(m.id)) return;
    if (alarm&&(m.t==='alarm_prepare'||m.t==='alarm_cancel')) return alarm.request(m);
    if(m.t==='dismiss'){
      if(typeof m.item==='string'&&/^[a-f0-9]{32}$/.test(m.item))
        socket.send(JSON.stringify({t:m.t,id:m.id,item:m.item}));
      return;
    }
    if (m.t==='hold') {
      if (/^h[a-f0-9]{32}$/.test(m.id)&&new Blob([raw]).size < 4096)
        socket.send(raw);
      return;
    }
    if (m.t==='history') {
      if (typeof m.seq==='number'&&m.seq > 0&&m.seq <= 2147483647&&m.seq % 1===0)
        socket.send(JSON.stringify({t:'history', id:m.id, seq:m.seq}));
      return;
    }
    if (m.t==='media') {
      if (typeof m.seq!=='number'||m.seq < 1||m.seq > 2147483647||m.seq % 1 ||
          typeof m.op!=='string'||!/^(play|pause|next|previous|volume|seek|mute|group|start|browse|search)$/.test(m.op)) return;
      if (m.op==='search'&&(typeof m.value!=='string'||!m.value.trim()||m.value.length > 128)) return;
      for (k in m) if (k!=='t'&&k!=='id'&&k!=='op'&&k!=='seq'&&k!=='value') return;
      socket.send(raw);
      return;
    }
    if (m.t!=='action') return;
    for (k in m) if (k!=='t'&&k!=='id'&&k!=='p') return;
    if (m.p!==undefined) {
      if (!m.p||typeof m.p!=='object'||Array.isArray(m.p)) return;
      for (k in m.p) if (k==='option' ? typeof m.p[k]!=='string'||m.p[k].length>128 :
        typeof m.p[k]!=='number'||!isFinite(m.p[k])) return;
    }
    socket.send(raw);
  }

  function closed(code) {
    if (window.voice) voice();
    if (alarm) alarm.reset();
    socket = null;
    online = false;
    port.postMessage(code);
    if (code===4401||code===4403||code===4410) {
      stopped = true;
      document.getElementById('refresh').hidden = false;
      return;
    }
    if (code===1006&&delay > 1000&&!check) {
      check = new XMLHttpRequest();
      check.open('GET', 'check');
      check.setRequestHeader('X-Wallpanel-View', proof);
      check.timeout = 5000;
      check.onloadend = function () {
        var reason = {401:4401, 403:4403, 404:4403, 409:4410}[this.status];
        check = null;
        if (paused) return;
        if (reason) closed(reason);
        else retry();
      };
      check.send();
    } else retry();
  }
  function retry() {
    timer = setTimeout(connect, delay + Math.random() * 500);
    delay = Math.min(delay * 2, 60000);
  }
  function connect() {
    if (paused||check||!port||stopped||socket) return;
    clearTimeout(timer);
    try { socket = new WebSocket(url, proof); } catch (e) { return closed(1006); }
    socket.onmessage = function (e) {
      if (window.voice) voice(e.data);
      if (!online) { online = true; delay = 1000; }
      if (alarm ? alarm.consume(e.data) : e.data.indexOf('alarm_prompt')!==-1) return;
      port.postMessage(e.data);
    };
    socket.onclose = function (e) { closed(e.code); };
  }
  function pause() {
    if (window.voice) voice();
    if (alarm) alarm.reset();
    paused = true;
    clearTimeout(timer);
    if (check) check.abort();
    online = false;
    if (socket) {
      socket.onclose = socket.onmessage = null;
      socket.close();
      socket = null;
    }
  }
  window.addEventListener('message', function (e) {
    if (e.source!==frame.contentWindow||e.origin!=='null' ||
        e.data!==frame.getAttribute('data-frame')||e.ports.length!==1) return;
    if (port) return;
    port = e.ports[0];
    port.onmessage = action;
    connect();
  });
  document.getElementById('refresh').onclick = function () { location.reload(); };
  window.addEventListener('online', connect);
  window.addEventListener('pageshow', function () { paused = false; connect(); });
  window.addEventListener('pagehide', pause);
  var loaded = false;
  frame.onload = function () {
    if (loaded) {
      pause();
      stopped = true;
      document.getElementById('refresh').hidden = false;
    }
    loaded = true;
  };
  frame.src = frame.getAttribute('data-frame');
}());
