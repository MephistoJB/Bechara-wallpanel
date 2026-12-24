/* Separate, metadata-only port. The frame never receives audio or upload credentials. */
(function (api) {
  'use strict';
  if (!api || api.onIntercom || window.parent === window || !window.MessageChannel) return;
  var pair = new MessageChannel(), port = pair.port1, rooms, receive, online;
  api.onStatus(function (s) { online = s === 'online'; });
  api.onIntercom = function (fn) {
    receive = fn;
    if (rooms) fn(rooms);
  };
  api.intercom = function (op, keys, group, box) {
    if (op === 'cancel') port.postMessage({op:op});
    else if (op === 'arm' && box && online && rooms) {
      port.postMessage({op:op, keys:keys, group:!!group,
        rect:[box.left, box.top, box.width, box.height]});
    } else return false;
    return true;
  };
  port.onmessage = function (event) {
    if (event.data.phase === 'rooms') rooms = event.data;
    if (receive) receive(event.data);
  };
  parent.postMessage('voice:' + location.pathname, location.protocol + '//' + location.host, [pair.port2]);
}(window.Wallpanel));
