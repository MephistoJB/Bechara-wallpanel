(function (panel) {
  'use strict';
  function byId(id) { return document.getElementById(id); }
  var connection = byId('connection'), feedback = byId('feedback');
  var light = byId('light'), lightState = byId('lightState');
  var previous = byId('previous'), play = byId('play'), next = byId('next');
  var playIcon = byId('playIcon'), volume = byId('volume');
  var title = byId('title'), artist = byId('artist'), cover = byId('cover');
  var online = false, lamp = null, player = null, artwork = null;
  var captions = {
    online:'Verbunden', offline:'Daten veraltet · Neu laden',
    connecting:'Verbinde …', expired:'Neu anmelden', revoked:'Zugriff gesperrt',
    published:'Neue Version · Laden'
  };

  function put(element, value) {
    var text = value == null ? '–' : String(value);
    if (element.textContent !== text) element.textContent = text;
  }

  function display(alias, format) {
    var element = byId(alias);
    panel.subscribe(alias, function (value) {
      put(element, value == null || !format ? value : format(value, element));
    });
  }

  function contact(value, element) {
    element.className = value === 'on' ? 'open' : '';
    return value === 'on' ? 'Offen' : value === 'off' ? 'Geschlossen' : null;
  }

  function controls() {
    light.disabled = !online || lamp == null;
    previous.disabled = next.disabled = play.disabled = !online || !player;
    volume.disabled = play.disabled || player.volume_level == null;
  }

  display('time');
  display('date');
  display('temp');
  display('humidity', function (v) { return v + ' %'; });
  display('window', contact);
  display('door', contact);
  display('person', function (v) { return v === 'home' ? 'Zuhause' : 'Unterwegs'; });
  display('weather', function (v) {
    return v.state + (v.temperature == null ? '' : ' · ' + v.temperature + '°');
  });

  panel.subscribe('light', function (value) {
    lamp = value;
    light.setAttribute('aria-pressed', value === 'on' ? 'true' : 'false');
    put(lightState, value === 'on' ? 'An' : value === 'off' ? 'Aus' : null);
    controls();
  });

  cover.onerror = function () { cover.hidden = true; };
  panel.subscribe('sonos', function (value) {
    player = value;
    var media = value || {}, playing = media.state === 'playing';
    put(title, media.media_title || (value ? 'Keine Wiedergabe' : null));
    put(artist, media.media_artist);
    var label = playing ? 'Pause' : 'Wiedergabe';
    if (play.getAttribute('aria-label') !== label) {
      play.setAttribute('aria-label', label);
      playIcon.setAttribute('d', playing ? 'M6 4H9V20H6ZM15 4H18V20H15Z' : 'M7 4L20 12 7 20Z');
    }
    volume.value = media.volume_level || 0;
    if (artwork !== media.cover_version) {
      artwork = media.cover_version;
      cover.hidden = !artwork;
      if (artwork) cover.src = 'cover/sonos?v=' + encodeURIComponent(artwork);
      else cover.removeAttribute('src');
    }
    controls();
  });

  panel.onStatus(function (status) {
    online = status === 'online';
    connection.className = status;
    connection.disabled = online || status === 'connecting';
    put(connection, captions[status]);
    controls();
  });
  connection.onclick = function () { window.location.reload(); };
  panel.onAck(function (msg) {
    put(feedback, msg.ok ? '' : 'Aktion abgelehnt');
    if (!msg.ok && msg.id === 'volume') volume.value = player && player.volume_level || 0;
  });
  light.onclick = function () { panel.action('light_toggle'); };
  previous.onclick = function () { panel.action('previous'); };
  play.onclick = function () { panel.action('play'); };
  next.onclick = function () { panel.action('next'); };
  volume.onchange = function () { panel.action('volume', {volume_level:Number(volume.value)}); };
}(window.Wallpanel));
