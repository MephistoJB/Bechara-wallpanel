/* Wallpanel v1. ES5, no polling or command replay. */
(function (window) {
  'use strict';
  if (window.Wallpanel) return;
  var listeners = Object.create(null), values = Object.create(null);
  var media = [], histories = [], statuses = [], acks = [], status = 'connecting', socket;
  var framed = window.parent && window.parent !== window;
  var delay = 1000, retry, stopped = false;
  var alarms = [], grants = Object.create(null), seq = 0;
  var url = window.location.href.split(/[?#]/)[0].replace(/^http/, 'ws').replace(/[^/]*$/, 'ws');

  function notify(list, value) {
    if (!list) return;
    for (var i = 0, n = list.length; i < n; i++) {
      try { list[i](value); } catch (e) { /* isolate dashboard callbacks */ }
    }
  }

  function changeStatus(value) {
    if (value === status) return;
    status = value;
    if (status !== 'online') grants = Object.create(null);
    notify(statuses, value);
  }

  function receive(event) {
    var msg;
    try { msg = JSON.parse(event.data); } catch (e) { return; }
    if (!msg) return;
    if ((msg.t === 'alarm' || msg.t === 'alarm_result') && status === 'online') {
      if (msg.t === 'alarm') grants[msg.id] = msg;
      return notify(alarms, msg);
    }
    if (msg.t === 'media' && status === 'online') return notify(media, msg);
    if (msg.t === 'history' && status === 'online') return notify(histories, msg);
    if (msg.t === 'ack') return notify(acks, msg);
    if (msg.t === 'status' && !msg.online) return changeStatus('offline');
    if (msg.t !== 'init' && (msg.t !== 'state' || status !== 'online')) return;
    if (!msg.s || typeof msg.s !== 'object') return;
    var alias;
    if (msg.t === 'init') {
      grants = Object.create(null);
      for (alias in values) {
        if (!Object.prototype.hasOwnProperty.call(msg.s, alias)) notify(listeners[alias], null);
      }
      values = Object.create(null);
    }
    for (alias in msg.s) {
      values[alias] = msg.s[alias];
      notify(listeners[alias], values[alias]);
    }
    if (msg.t === 'init') {
      delay = 1000;
      changeStatus('online');
    }
  }

  function closed(event) {
    socket = null;
    var end = {4401:'expired', 4403:'revoked', 4410:'published'}[event.code];
    if (end) stopped = true;
    changeStatus(end || 'offline');
    if (stopped) return;
    retry = setTimeout(connect, delay + Math.random() * 500);
    delay = Math.min(delay * 2, 60000);
  }

  function bridge() {
    var channel = new MessageChannel();
    var port = channel.port1;
    socket = {readyState:1, send:function (data) { port.postMessage(data); },
      close:function () { port.close(); }};
    port.onmessage = function (event) {
      if (typeof event.data === 'string') return receive(event);
      changeStatus({4401:'expired',4403:'revoked',4410:'published'}[event.data] || 'offline');
    };
    window.parent.postMessage(window.location.pathname, window.location.protocol + '//' + window.location.host, [channel.port2]);
  }

  function connect() {
    if (stopped || socket) return;
    if (framed) return bridge();
    clearTimeout(retry);
    try { socket = new WebSocket(url); } catch (e) { return closed({}); }
    socket.onmessage = receive;
    socket.onclose = closed;
  }

  window.Wallpanel = {
    subscribe: function (alias, fn) {
      (listeners[alias] || (listeners[alias] = [])).push(fn);
      if (alias in values) fn(values[alias]);
    },
    onStatus: function (fn) { statuses.push(fn); fn(status); },
    onAlarm: function (fn) {
      alarms.push(fn);
      for (var id in grants) fn(grants[id]);
      return function () { alarms = alarms.filter(function (f) { return f !== fn; }); };
    },
    alarm: function (id, mode) {
      if (status !== 'online' || !socket || socket.readyState !== 1) return false;
      seq = seq % 2147483647 + 1;
      socket.send(JSON.stringify({t:'alarm_prepare', id:id, mode:mode, seq:seq}));
      return seq;
    },
    cancelAlarm: function (id, n) {
      if (status !== 'online' || !socket || socket.readyState !== 1) return false;
      socket.send(JSON.stringify({t:'alarm_cancel', id:id, seq:n}));
      return true;
    },
    onHistory: function (fn) { histories.push(fn); },
    history: function (id, seq) {
      if (status !== 'online' || !socket || socket.readyState !== 1) return false;
      socket.send(JSON.stringify({t:'history', id:id, seq:seq}));
      return true;
    },
    onMedia: function (fn) { media.push(fn); },
    media: function (id, seq, op, value) {
      if (status !== 'online' || !socket || socket.readyState !== 1) return false;
      socket.send(JSON.stringify({t:'media', id:id, seq:seq, op:op, value:value}));
      return true;
    },
    onAck: function (fn) { acks.push(fn); },
    action: function (id, params) {
      if (status !== 'online' || !socket || socket.readyState !== 1) return false;
      socket.send(JSON.stringify({t:'action', id:id, p:params}));
      return true;
    }
  };
  window.addEventListener('online', connect);
  window.addEventListener('pageshow', connect);
  window.addEventListener('pagehide', function () {
    if (framed) { changeStatus('offline'); return; }
    clearTimeout(retry);
    if (socket) {
      socket.onclose = socket.onmessage = null;
      socket.close();
      socket = null;
      changeStatus('offline');
    }
  });
  connect();
}(window));
