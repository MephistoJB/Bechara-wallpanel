(function () {
  'use strict';
  var frame = document.getElementById('panel'), port, ws, timer, stopped, online, check, paused;
  var delay=1000, proof=frame.getAttribute('data-proof'), path=frame.getAttribute('data-frame');
  var refresh=document.getElementById('refresh');
  var url=(location.protocol==='https:'?'wss://':'ws://')+location.host+location.pathname+'ws'+(window.voice?'?voice=1':'');
  if (window!==window.top||!('sandbox' in frame)||!window.MessageChannel) return;
  var alarm = typeof createAlarmHost==='function'&&createAlarmHost(function (data) {
    if (online&&ws&&ws.readyState===1) ws.send(JSON.stringify(data));
  });

  function action(e) {
    var raw=e.data, m, k;
    if (!online||!ws||ws.readyState!==1||typeof raw!=='string'||raw.length > 2048) return;
    try { m = JSON.parse(raw); } catch (e) { return; }
    if (!m||typeof m.id!=='string'||!/^[a-zA-Z][a-zA-Z0-9_-]{0,62}$/.test(m.id)) return;
    if (alarm&&(m.t==='alarm_prepare'||m.t==='alarm_cancel')) return alarm.request(m);
    if(m.t==='dismiss'){
      if(typeof m.item==='string'&&/^[a-f0-9]{32}$/.test(m.item))
        ws.send(JSON.stringify({t:m.t,id:m.id,item:m.item}));
      return;
    }
    if (m.t==='hold') {
      if (/^h[a-f0-9]{32}$/.test(m.id)&&new Blob([raw]).size < 4096)
        ws.send(raw);
      return;
    }
    if (m.t==='history') {
      if (typeof m.seq==='number'&&m.seq > 0&&m.seq <= 2147483647&&m.seq % 1===0)
        ws.send(JSON.stringify({t:'history', id:m.id, seq:m.seq}));
      return;
    }
    if (m.t==='media') {
      if (typeof m.seq!=='number'||m.seq < 1||m.seq > 2147483647||m.seq % 1 ||
          typeof m.op!=='string'||!/^(play|pause|next|previous|volume|seek|mute|group|start|browse|search)$/.test(m.op)) return;
      if (m.op==='search'&&(typeof m.value!=='string'||!m.value.trim()||m.value.length > 128)) return;
      for (k in m) if (k!=='t'&&k!=='id'&&k!=='op'&&k!=='seq'&&k!=='value') return;
      ws.send(raw);
      return;
    }
    if (m.t!=='action') return;
    for (k in m) if (k!=='t'&&k!=='id'&&k!=='p') return;
    if (m.p!==undefined) {
      if (!m.p||typeof m.p!=='object'||Array.isArray(m.p)) return;
      for (k in m.p) if (k==='option' ? typeof m.p[k]!=='string'||m.p[k].length>128 :
        typeof m.p[k]!=='number'||!isFinite(m.p[k])) return;
    }
    ws.send(raw);
  }

  function reset() {
    if (window.voice) voice();
    if (alarm) alarm.reset();
  }
  function stop() {
    stopped=true;
    refresh.hidden=false;
  }
  function closed(code) {
    reset();
    ws = null;
    online = false;
    port.postMessage(code);
    if (code===4401||code===4403||code===4410) {
      return stop();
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
    if (paused||check||!port||stopped||ws) return;
    clearTimeout(timer);
    try { ws = new WebSocket(url, proof); } catch (e) { return closed(1006); }
    ws.onmessage = function (e) {
      if (e.data.indexOf('"intercom"')!==-1) {
        var m=JSON.parse(e.data);
        if (m.t==='intercom') return window.voice&&voice(m);
      }
      if (window.voice) voice(e.data);
      if (!online) { online = true; delay = 1000; }
      if (alarm ? alarm.consume(e.data) : e.data.indexOf('alarm_prompt')!==-1) return;
      port.postMessage(e.data);
    };
    ws.onclose = function (e) { closed(e.code); };
  }
  function pause() {
    reset();
    paused = true;
    clearTimeout(timer);
    if (check) check.abort();
    online = false;
    if (ws) {
      ws.onclose = ws.onmessage = null;
      ws.close();
      ws = null;
    }
  }
  window.addEventListener('message', function (e) {
    if (e.source!==frame.contentWindow||e.origin!=='null' ||
        e.data!==path||e.ports.length!==1) return;
    if (port) return;
    port = e.ports[0];
    port.onmessage = action;
    connect();
  });
  refresh.onclick = function () { location.reload(); };
  window.addEventListener('online', connect);
  window.addEventListener('pageshow', function () { paused = false; connect(); });
  window.addEventListener('pagehide', pause);
  var loaded = false;
  frame.onload = function () {
    if (loaded) {
      pause();
      stop();
    }
    loaded = true;
  };
  frame.src = path;
}());
