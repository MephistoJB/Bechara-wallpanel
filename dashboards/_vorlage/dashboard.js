(function (panel) {
  'use strict';
  var time = document.getElementById('time');
  var date = document.getElementById('date');
  var connection = document.getElementById('connection');
  var labels = {
    connecting: 'Verbinde …', online: 'Verbunden', offline: 'Daten veraltet · Neu laden',
    expired: 'Neu anmelden', revoked: 'Zugriff gesperrt', published: 'Neue Version laden'
  };
  panel.subscribe('time', function (value) { time.textContent = value == null ? '–' : value; });
  panel.subscribe('date', function (value) { date.textContent = value == null ? '–' : value; });
  panel.onStatus(function (status) {
    connection.className = status;
    connection.disabled = status === 'online' || status === 'connecting';
    connection.textContent = labels[status];
  });
  connection.onclick = function () { window.location.reload(); };
}(window.Wallpanel));
