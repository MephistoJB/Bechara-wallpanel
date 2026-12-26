/* Optional numeric display state. Only the authenticated root frame gets a port. */
(function () {
  'use strict';
  var frame = document.getElementById('panel');
  var key = 'wp.display.' + frame.getAttribute('data-store');
  var channel;
  function valid(rows) {
    if (!Array.isArray(rows) || rows.length > 128) return false;
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      if (!Array.isArray(row) || row.length > 12) return false;
      for (var j = 0; j < row.length; j++) {
        if (typeof row[j] !== 'number' || row[j] < 0 ||
            row[j] > 9007199254740991 || row[j] % 1 !== 0) return false;
      }
    }
    return true;
  }
  function bind(e) {
    if (channel || e.source !== frame.contentWindow || e.origin !== 'null' ||
        e.data !== 'display:' + frame.getAttribute('data-frame') || e.ports.length !== 1) return;
    channel = e.ports[0];
    window.removeEventListener('message', bind);
    var rows;
    try { rows = JSON.parse(localStorage.getItem(key)); } catch (ignore) {}
    channel.postMessage(valid(rows) ? rows : []);
    channel.onmessage = function (event) {
      if (!valid(event.data)) return;
      try {
        if (event.data.length) localStorage.setItem(key, JSON.stringify(event.data));
        else localStorage.removeItem(key);
      } catch (ignore) {}
    };
  }
  window.addEventListener('message', bind);
}());
