# Echtzeit, Freigaben und Datenaufbereitung

## Datenfluss

Die Host-Seite öffnet einen WebSocket zum Dashboard. Der Server prüft Host, Origin, Sitzung, Dashboard und das an Sitzung und Veröffentlichung gebundene WebSocket-Subprotokoll. Das isolierte Dashboard kommuniziert nur über seinen eigenen MessagePort mit der Host-Seite. Diese reicht ausschließlich geprüfte Aktionsnachrichten an den Server weiter. Für jeden Client hält das Backend einen eigenen [WebSocket zu Home Assistant](https://contributors.home-assistant.io/core/internals/websocket-api/) mit den Zugangsdaten des angemeldeten Benutzers. Das kostet etwas mehr Speicher auf dem Server, trennt jedoch Benutzer, Abonnements und Caches. Der Supervisor-Zugang hat hier keine Funktion.

Das Backend abonniert mit `subscribe_entities` nur die explizit lesbaren Entitäten. Ohne solche Entitäten sendet es kein Abonnement, da eine leere Filterliste alle Zustände liefern könnte. Home Assistant prüft seinerseits die Leserechte. Das Backend führt hinzugefügte, geänderte und entfernte Zustände und Attribute in einem Cache zusammen. Der Client bekommt daraus nur die freigegebenen und bereits formatierten Werte. Er muss weder Rohdaten zusammenführen noch Datums- oder Zahlenbibliotheken laden.

## Manifest

Dieses Beispiel zeigt den für den Stream relevanten Teil eines Manifests.

```json
{
  "timezone": "Europe/Berlin",
  "entities": [
    {"alias":"time","entity":"wallpanel.clock","transform":"time","read":true},
    {"alias":"temp","entity":"sensor.eg_wz_temperatur","transform":"temperature","digits":1,"read":true},
    {"alias":"window","entity":"binary_sensor.eg_wz_fenster","read":true},
    {"alias":"door","entity":"binary_sensor.eg_fl_tuer","read":true},
    {"alias":"lamp","entity":"light.eg_wz_licht","read":true,"control":true,
     "attributes":["brightness"],
     "actions":[
       {"id":"lamp_toggle","service":"toggle"},
       {"id":"lamp_dim","service":"turn_on","params":{"brightness":[1,200]}}
     ]},
    {"alias":"music","entity":"media_player.eg_wz_sonos","read":true,"transform":"media",
     "attributes":["media_title","media_artist","media_album_name","volume_level","cover_version"]}
  ],
  "aggregates":[{"alias":"open","op":"any","sources":["window","door"]}]
}
```

Entitäts-IDs gegen die tatsächlichen IDs austauschen. Aliase und Aktions-IDs sind jeweils eindeutig, beginnen mit einem ASCII-Buchstaben und dürfen danach Buchstaben, Ziffern, Bindestrich und Unterstrich enthalten. Maximal 63 Zeichen. `constructor` und `prototype` sind reserviert. Pro Dashboard sind ab 2.10.0 bis zu 384 Einträge mit je 32 Attributen sowie 64 Aggregate möglich. Eine Entität darf unter verschiedenen Aliasen mehrfach verwendet werden.

`read` und `control` sind separate boolesche Freigaben und standardmäßig aus. Jede Aktion erfordert zusätzlich Steuerrechte am Dashboard und die [Berechtigung in Home Assistant](https://contributors.home-assistant.io/core/internals/permissions/). Dienste laufen als `call_service` im Benutzerkontext mit einer vom Server vorgegebenen Zielentität. Für Gruppen, Skripte oder andere indirekte Wirkungen gilt der in Home Assistant konfigurierte Wirkungsbereich. Nur tatsächlich gewünschte Geräte freigeben.

### Transformationen

| transform | Ausgabe |
|---|---|
| `raw` (Standard) | Zustand als Zeichenkette |
| `changed` | Letzter Zustandswechsel laut HA in Unix-Millisekunden. Eigener Lesealias ohne Attribute, Steuerung oder Verwendung als Aggregatquelle |
| `persistent_notifications` | Einmalig über `wallpanel.notifications`. Begrenzter Bestand der persistenten HA-Mitteilungen, siehe unten |
| `number`, `temperature` | Dezimalkomma mit `digits` Nachkommastellen (0–4, Standard 1), Temperatur mit Einheit °C, °F oder K |
| `date`, `time` | Deutscher Wochentag mit Tag und Monat bzw. Stunde und Minute aus ISO-Werten. `wallpanel.clock` liefert die Serverzeit im Minutentakt, Standardzone Europe/Berlin |
| `weather` | Objekt mit übersetztem Wetterzustand und gewählten Attributen, etwa `temperature` |
| `calendar` | Objekt mit aktuellem Kalenderzustand und den gewählten Terminattributen, etwa `message`, `start_time`, `end_time` |
| `media` | Objekt mit Wiedergabestatus und gewählten Metadaten, siehe Beispiel |
| `forecast` | Die drei folgenden lokalen Kalendertage einer lesbaren Wetterentität über das Tagesabo von Home Assistant |
| `forecast_daily` | Bis zu sieben verfügbare lokale Tage ab heute mit einzelnen Wetterfeldern |
| `forecast_hourly` | Bis zu 23 künftige Stundenwerte mit einzelnen Wetterfeldern |
| `todo` | Bis zu zehn offene Aufgabentitel einer freigegebenen To-do-Liste |
| `history` | Bis zu 32 numerische Sensorwerte. Nach der ersten lesbaren Meldung einmaliger Abruf über die [Verlaufs-API](https://contributors.home-assistant.io/core/internals/rest-api/) pro Verbindung, danach Fortschreibung aus Ereignissen. Ohne Recorder-Daten beginnt die Reihe beim aktuellen Wert |

Fehlende, unbekannte oder nicht verfügbare Zustände ergeben `null`. Sobald Attribute ausgewählt sind, entsteht ein Objekt mit `state` und den angeforderten Attributen. Gewählte HA-Attribute liefern nur skalare Werte. Direktabos und Sonos-Gruppen besitzen eigene, fest begrenzte Ausgabeformate. Verschachtelte Werte und Zeichenketten über 2048 Zeichen ergeben `null`. Direktabos, `history` und die interne Uhr erlauben keine Attribute. Keine vertraulichen Sensoren oder Attribute freigeben. Namen wie `access_token` und `entity_picture` sind gesperrt.

Für Sonos gibt `cover_version` eine Kennung statt der Bild-URL aus Home Assistant zurück. Nur bei neuer Kennung das relative Ziel `cover/music?v=<Kennung>` laden, hier für den Alias `music`. Bei `null` das Bild ausblenden. Der Server prüft auch vor einem Cache-Treffer die Leseberechtigung über `/api/states/{entity_id}`. Er lädt ausschließlich vom festen HA-Medienproxy, folgt keinen Weiterleitungen und skaliert JPEG, PNG oder WebP auf höchstens 320 × 320 Pixel. Grenzen sind 5 MB Eingabe, 12 Megapixel und 32 verkleinerte JPEGs im Prozesscache.

Aggregate verwenden die Rohzustände explizit lesbarer Quellaliase. `any` liefert `on`, sobald mindestens ein Kontakt offen ist, und `off`, wenn alle geschlossen sind. `count` zählt eingeschaltete Kontakte. `sum` und `mean` rechnen mit Zahlen. Fehlen zur Berechnung nötige Eingaben, ist das Ergebnis `null`.

### Aktionskatalog

| Domain | Dienste und zulässige Parameter |
|---|---|
| light | toggle, turn_off, turn_on optional mit brightness 0–255 |
| switch, input_boolean, fan | toggle, turn_off, turn_on |
| media_player | media_play_pause, media_play, media_pause, media_next_track, media_previous_track, volume_up, volume_down, volume_set mit volume_level 0–1 |
| cover | open_cover, close_cover, stop_cover, set_cover_position mit position 0–100 |
| climate | set_temperature mit temperature 5–35 |
| number | set_value mit value gemäß Minimum, Maximum und Schrittweite |
| select | select_option mit option aus einer expliziten Liste |

Im Manifest steht der Dienst ohne Domain. Für jede parametrisierte Aktion legt `params` die Grenzen inklusive beider Endpunkte fest. Engere Grenzen sind zulässig. Der Aufruf muss exakt die definierten Parameter liefern. Helligkeit und Position erfordern ganze Zahlen. Home Assistant kann je nach Gerät weitere Einschränkungen anwenden.

#### Zahlen und Auswahlfelder ab 2.10.0

Beide Dienste setzen Lese- und Steuerfreigabe voraus. Im Editor unter **Entitäten & Aktionen** die Entität freigeben, die Aktion hinzufügen und bei Zahlen alle drei Grenzen eintragen. Bei einer Auswahl je Zeile einen internen HA-Wert eingeben. Beispiel für zwei Entitätszeilen

```json
[
  {"alias":"offset","entity":"number.offset","read":true,"control":true,
   "actions":[{"id":"offset_set","service":"set_value","params":{"value":[-2,2,0.1]}}]},
  {"alias":"profile","entity":"select.profile","read":true,"control":true,
   "actions":[{"id":"profile_set","service":"select_option","params":{"option":["normal","eco"]}}]}
]
```

Der Server prüft jede Änderung gegen das Manifest und die aktuellen Attribute der freigegebenen Entität. Bei [number](https://www.home-assistant.io/integrations/number/) muss der Wert auf beiden Rastern ab dem jeweiligen Minimum liegen. Im Manifest muss auch das Maximum bei positiver Schrittweite erreichbar sein. Bei [select](https://www.home-assistant.io/integrations/select/) sind 1 bis 64 verschiedene Optionen mit jeweils höchstens 128 druckbaren Zeichen zulässig. Verwende den internen Wert aus `options`. Fehlende Grenzen, unbekannter Zustand oder eine inzwischen unzulässige Auswahl sperren den Befehl.

```js
Wallpanel.action('offset_set', {value: 0.3});
Wallpanel.action('profile_set', {option: 'eco'});
```

Die Beispiele sind unabhängige Benutzeraktionen. Dezimalwerte vor dem Senden auf die gewünschte Präzision runden. Beim Öffnen oder bei einer Wiederverbindung keine Aktionen senden. Bestätigte Werte aus dem Zustandsstrom anzeigen.

### Direktabos ab Version 2.4.0

Beliebige Dashboards können neben Zustandsattributen auch strukturierte Daten einer ausdrücklich lesbaren Entität abonnieren. Jede Auswahl unter **Aufbereitung** ist an eine Domain gebunden. Der Server verwaltet je Benutzerverbindung ein Abo pro Kombination aus festem Lesebefehl und Entität. Mehrere Aliase teilen sich dieses Abo. Das Dashboard erhält die Daten mit dem gewohnten `Wallpanel.subscribe`. Die Registrierung, Abmeldung und erneute Anmeldung bei Verbindungswechseln liegen im Backend. Ein verweigertes Abo bleibt bis zur erneuten Verfügbarkeit der Quelle oder einem Verbindungswechsel gesperrt. Verspätete Nachrichten eines alten Abos werden verworfen.

Neue Quellen werden serverseitig in `FEEDS` mit Domain, festem Lesebefehl und einem Decoder für ein begrenztes Ergebnis eingetragen. Zeitabhängige Quellen können zusätzlich eine Funktion für den lokalen Datumswechsel definieren. Im Editor die Auswahl für die jeweilige Domain ergänzen. Weder ein importiertes Manifest noch ein Dashboard darf HA-Befehle, Optionen oder Ziel-IDs zur Laufzeit vorgeben.

#### Persistente HA-Mitteilungen ab 2.10.0

Im Editor `wallpanel.notifications` über **ID manuell hinzufügen** einmal eintragen. Der Server verwendet [persistent_notification/subscribe](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/persistent_notification/__init__.py) auf der HA-Verbindung des angemeldeten Benutzers. Das erste Ereignis `current` liefert den Bestand. Danach folgen [added, updated und removed](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/persistent_notification/helpers.py). Bei der Wiederverbindung beginnt das Abo neu. Die virtuelle Quelle gehört nicht in eine Aggregatgruppe.

```json
{"alias":"inbox","entity":"wallpanel.notifications","transform":"persistent_notifications","read":true}
```

`Wallpanel.subscribe('inbox', callback)` liefert zuerst `null`, dann ein Objekt mit `items` und `truncated`. Bei fehlender Berechtigung oder ungültiger Antwort bleibt die Quelle unbekannt. Die Liste enthält höchstens 32 aktive Einträge. Nur wenn eine Entfernung einen gekürzten Bestand betrifft, wird über dieselbe Verbindung der aktuelle Bestand einmalig nachgefragt. Bei `null`, Verbindungsverlust oder `truncated: true` keine Entwarnung aus fehlenden Einträgen ableiten.

Jeder Eintrag enthält die stabile opake Quellkennung `id`, `time` aus HA in Unix-Millisekunden oder `null`, `title` bis 160 und `message` bis 2048 Zeichen. Als Text darstellen und vertrauliche Inhalte weder speichern noch in Diagnosen übernehmen. Der Server blendet Felder mit erkannten Zugangsdaten oder URLs aus. Dieser Filter kann vertrauliche Inhalte nicht zuverlässig erkennen. Die Quelle nur auf Anzeigen freigeben, auf denen die Mitteilungen des HA-Kontos sichtbar sein dürfen.

**Einzeln in HA entfernen** ist eine optionale, zusätzliche Freigabe mit Wirkung für alle Benutzer in Home Assistant. Sie erfordert `"control":true` und `"dismiss":true` in derselben Zeile, die Steuerrolle am Dashboard und die Berechtigung des HA-Kontos. Dann enthält jeder Eintrag eine zusätzliche kurzlebige Kennung `item`. Der Alias muss sich von allen Aktions-IDs unterscheiden.

Erst nach bewusster Auswahl `Wallpanel.dismiss('inbox', meldung.item)` aufrufen. Der Server akzeptiert ausschließlich die aktuelle Kennung auf dieser Verbindung. Ein Update, eine Entfernung oder eine Wiederverbindung macht die vergangene Kennung ungültig. Der Server löst das Ziel auf und ruft [persistent_notification.dismiss](https://www.home-assistant.io/integrations/persistent_notification/) für genau eine HA-ID auf. Es gibt keinen Sammelbefehl. Die Rückmeldung über `Wallpanel.onAck` trägt den Alias als `id`. Erst die bestätigte Änderung im Abo aktualisiert den Bestand. Ein Fehler oder Zeitablauf liefert keine Bestätigung der Entfernung.

#### Offene Aufgaben

`{"alias":"tasks","entity":"todo.shopping","transform":"todo","read":true}` nutzt [todo/item/subscribe](https://github.com/home-assistant/core/blob/dev/homeassistant/components/todo/__init__.py). Geeignete Listentitel wählen und im HTML als Text behandeln. Beispielausgabe `{"items":["Milch","Brot"]}`. Die ersten zehn gültigen offenen Titel in Listenreihenfolge sind auf je 160 Zeichen begrenzt. IDs, Beschreibungen, Fälligkeit und erledigte Einträge werden nicht weitergeleitet. Eine Liste ohne offene Titel liefert `{"items":[]}`. Bei fehlender Berechtigung oder ungültiger Antwort bleibt der Wert `null`.

#### Tagesvorhersage

`{"alias":"forecast","entity":"weather.home","transform":"forecast","read":true}` erfordert eine lesbare Wetterentität ohne Attribute und Steuerung. Die tatsächliche Entitäts-ID aus dem eigenen System wählen. Dieselbe Entität darf unter einem weiteren Alias das aktuelle Wetter liefern. Je Benutzerverbindung und Quelle läuft erst nach einer lesbaren Zustandsmeldung höchstens ein [HA-Tagesabo](https://github.com/home-assistant/core/blob/dev/homeassistant/components/weather/websocket_api.py) mit `weather/subscribe_forecast`. Verbindungsende beendet alle Abos. Bei Entzug des Zugriffs oder Ausfall verwirft der Server die Daten und meldet das Abo ab. Ein abgelehnter Abruf führt zu keiner Wiederholung bei jeder Zustandsmeldung.

Der erste Snapshot enthält `null`. Ein Beispiel für eine anschließende Meldung ist `{"state":"23. Dezember","day1":"Do 24.|cloudy|12|10","day2":null,"day3":null}`. Die vier Felder je Tag sind Tagesbezeichnung, HA-Zustand sowie gerundete Höchst- und Tiefsttemperatur in der Einheit der Quelle. Fehlende Tage behalten ihre Position. Der Server filtert nach Dashboard-Zeitzone, hält nur die erforderlichen Felder für den Datumswechsel und überträgt ausschließlich Änderungen. Das Dashboard benötigt weder eine zweite Verbindung noch einen Helfer in Home Assistant.

#### Wetterdetails ab Version 2.9.0

Für jede benötigte Prognose einen eigenen Lesealias derselben Wetterentität anlegen. Die Dashboard-Zeitzone muss zum gewünschten lokalen Kalendertag passen.

```json
[
  {"alias":"current","entity":"weather.home","read":true,"attributes":["temperature","temperature_unit","wind_speed_unit","pressure_unit","precipitation_unit"]},
  {"alias":"days","entity":"weather.home","read":true,"transform":"forecast_daily"},
  {"alias":"hours","entity":"weather.home","read":true,"transform":"forecast_hourly"}
]
```

`forecast_daily` teilt sich das [HA-Tagesabo](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/weather/websocket_api.py) mit `forecast`. Das Stundenabo verwendet denselben Lesebefehl mit `forecast_type` gleich `hourly`. Liegen die [HA-Fähigkeiten](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/weather/const.py) vor, startet nur das jeweilige unterstützte Abo. Fällt ein Typ aus, bleiben der andere und der aktuelle Zustand erhalten. Solange keine verwertbaren Werte vorliegen, erhält der betreffende Alias `null`.

Beispiel für einen Stundenwert ist `{"forecast":[{"datetime":"2026-12-24T11:00:00Z","condition":"rainy","temperature":4.3,"precipitation":0.2,"precipitation_probability":70}]}`. Der Zeitstempel enthält die UTC-Zeitzone. Aus den [HA-Prognosefeldern](https://www.home-assistant.io/actions/weather.get_forecasts/) werden außerdem `templow`, `apparent_temperature`, `wind_speed`, `wind_gust_speed`, `wind_bearing`, `humidity` und `pressure` übernommen, soweit vorhanden. Werte stehen in der Einheit der Quelle. Fehlende Felder bleiben ausgelassen. Die Regenwahrscheinlichkeit ist eine Prozentangabe. Null ist ein gültiger Messwert.

Das Backend berücksichtigt pro Meldung die ersten 16 Tages- bzw. 48 Stundeneinträge und verwirft ungültige, doppelte und nicht eindeutig zeitlich zuordenbare Werte. Die Auswahl erfolgt nach dem Sortieren. Pro lokalem Tag zählt der erste Zeitpunkt ab dem heutigen Datum. Bei Stunden zählen die nächsten 23 gelieferten Zeitpunkte nach jetzt, auch über die Zeitumstellung hinweg. Der vorhandene Datenstrom verschiebt die Auswahl bei Zeitwechseln aus dem begrenzten Zwischenspeicher. Er fordert dafür keine zusätzlichen Daten an. Eine Anzeige braucht weder ein eigenes Abo bei Home Assistant noch einen Timer für neue Prognosen.

## WebSocket-Protokoll v1

JSON-Textnachrichten in UTF-8. Die ersten beiden Zeilen zeigen Servermeldungen, die dritte einen Clientbefehl und die folgenden Zeilen mögliche Serverantworten.

```jsonl
{"t":"init","v":1,"s":{"time":"08:15","temp":"21,4 °C","window":"off","door":"off","lamp":{"state":"on","brightness":100},"music":null,"open":"off"}}
{"t":"state","s":{"door":"on","open":"on"}}
{"t":"action","id":"lamp_dim","p":{"brightness":120}}
{"t":"ack","id":"lamp_dim","ok":true}
{"t":"ack","id":"lamp_dim","ok":false,"error":"denied"}
{"t":"status","online":false}
```

`init` ersetzt den gesamten lokalen Zustand. Bei `state` nur die genannten Aliase ersetzen, jeweils einschließlich ihres Attributobjekts. Änderungen verschiedener Aliase werden bis zu 25 ms gesammelt. Vor einem weiteren Wechsel desselben Alias wird die vorherige Änderung gesendet, damit kurze Impulse erhalten bleiben.

`p` kann bei parameterlosen Aktionen entfallen. `ack` bestätigt den Aufruf, der Gerätezustand folgt aus dem Abonnement. Fehler sind `denied` (nicht erlaubt oder ungültig), `busy` (Verbindung fehlt oder acht Aufrufe offen), `failed` (HA lehnt ab), `offline` oder `timeout` (Ausgang ungewiss). Befehle werden nicht automatisch wiederholt. Pro Verbindung sind maximal zwölf Nachrichten pro Sekunde und 2048 Zeichen pro Befehl zulässig. Das Überschreiten der Frequenz schließt die Verbindung mit Code 1008.

Bei `online:false` Werte als veraltet markieren und Bedienung sperren. Der Server baut die Verbindung zu Home Assistant mit exponentieller Wartezeit von 1 bis 60 Sekunden erneut auf und sendet nach erneuter Anmeldung und Subscription ein frisches `init`. Bei unterbrochener Browserverbindung übernimmt die Host-Seite den Neuaufbau. Es gibt kein regelmäßiges Entitäts-Polling.

## Prüfung

`.venv/bin/python -m pytest -q tests/test_stream.py` startet lokale aiohttp-Testserver für beide WebSocket-Strecken und den Medien- und Verlaufsabruf. Die Tests simulieren getrennte Benutzer, fehlende Rechte, manipulierte Befehle, schnelle Zustandswechsel und erneute Subscription ohne echte Schaltvorgänge.

## Raumverlauf auf Anforderung

Die optionale Liste `room_history` im Manifest enthält ausschließlich Verweise auf lesbare Aliase. Mit einem Eintrag wie dem folgenden kann eine Anzeige über die bestehende Verbindung die vergangenen 86.400 Sekunden eines Raums anfordern.

```json
{"id":"r1","temp":"t1","humidity":"h1","heaters":["heat1"]}
```

Temperatur und Feuchte verweisen auf numerische Sensoren in °C bzw. Prozent oder die freigegebenen Klimaattribute `current_temperature` und `current_humidity`. Fehlende Quellen als `null` eintragen. Für den Heizbetrieb bis zu acht Klimaentitäten mit freigegebenem `hvac_action` oder verlässliche binäre Aktivitätssensoren verwenden. Eine leere Liste liefert keine Heizspur. Die App akzeptiert höchstens 64 Räume. Sie begrenzt Anfragen mit Datenquellen auf sechs je fünf Sekunden pro Verbindung.

Die Anfrage `{"t":"history","id":"r1","seq":1}` enthält weder Geräte-IDs noch Zeiträume. Die Host-Seite leitet nur diese drei Felder weiter. Der Server prüft Sitzung, Manifest und die über Home Assistant lesbaren Quellen. Er fragt über den bestehenden Benutzer-WebSocket `history/history_during_period` einschließlich Anfangszustand und Attributänderungen ab. Der Empfang von Live-Ereignissen läuft weiter. Für reine Attributwechsel ist die Aktualisierungszeit `lu` maßgebend. Für jede Spur gelten bis zu 4.000 Zustandsmeldungen. Beim Überschreiten liefert der Server eine leere Spur. Die Zeitüberschreitung beträgt 15 Sekunden. Nur das Ergebnis der zuletzt zugelassenen Anfrage wird weitergeleitet.

Ergebnisse spiegeln `t`, `id` und `seq` und enthalten entweder `error` oder `end` sowie die Listen `temp`, `humidity` und `heat`. Die Zeitangaben sind Unix-Millisekunden. Jedes Paar aus Zeitpunkt und Wert gilt bis zur nächsten Änderung. Ein fehlender Anfang und `null` markieren unbekannte Abschnitte. Bei mehreren Geräten zählt eine laufende Heizung als 1. Erst wenn alle sicher inaktiv sind, gilt 0. Die Anzeige benötigt für diese Funktion die passende Backend-, Host- und Client-Fassung. Ältere numerische `history`-Transformationen bleiben unverändert.

## Mediensteuerung und Apple Music

Das optionale Manifestfeld `media` erlaubt dem Dashboard die unten aufgeführten Medienbefehle für bis zu 16 eindeutige Player. Die Namen in diesem Beispiel verweisen auf Entitätsaliase im selben Manifest.

```json
{
  "media": {
    "bedroom": "music",
    "sonos": ["music", "living", "dining", "guest"],
    "pods": ["pod1", "pod2", "pod3"],
    "sources": {
      "node": {
        "media_content_type": "music",
        "media_content_id": "media-source://sonos_web_bridge/apple_music"
      },
      "image_hosts": [
        "is1-ssl.mzstatic.com", "is2-ssl.mzstatic.com", "is3-ssl.mzstatic.com",
        "is4-ssl.mzstatic.com", "is5-ssl.mzstatic.com",
        "store-033.blobstore.apple.com", "store-035.blobstore.apple.com",
        "store-037.blobstore.apple.com"
      ]
    }
  }
}
```

Jeder Player erfordert eine eigene `media_player`-Entität, `read` und `control` mit Wert `true`, die Transformation `media` und das Attribut `supported_features`. Sonos-Aliase brauchen zusätzlich `group_members`. Nur Räume desselben Sonos-Systems aufnehmen. `bedroom` benennt den fest eingestellten Hauptplayer in `sonos`. Fehlende HomePods aus `pods` weglassen, eine leere Liste ist zulässig.

Der Server überträgt Gruppen als Aliasliste mit dem Koordinator an erster Stelle. Bei unvollständiger Zuordnung steht dort `null`. Gemeinsame [Medienbefehle](https://www.home-assistant.io/integrations/media_player/) gehen an den aktuellen Koordinator, Lautstärke und Stumm an den einzelnen Player. In einer Gruppe mit dem Hauptplayer dürfen andere Mitglieder nur ihre eigene Lautstärke und Stummschaltung ändern. Das gilt auch für herkömmliche Aktions-IDs. HomePods sind von der Sonos-Gruppierung und Quellenwahl ausgeschlossen.

### Nachrichten

`id` ist der Player-Alias. Eine aufsteigende ganzzahlige `seq` zwischen 1 und 2147483647 ordnet die Antwort der aktuellen Ansicht zu. Antworten enthalten `t`, `id`, `op`, `seq`, `ok` und bei Fehlern `error`. Das folgende Beispiel zeigt drei voneinander unabhängige Anfragen.

```jsonl
{"t":"media","id":"music","seq":1,"op":"browse"}
{"t":"media","id":"music","seq":2,"op":"search","value":"Mozart"}
{"t":"media","id":"music","seq":3,"op":"group","value":{"before":["music","living"],"after":["music","dining"]}}
```

| op | value | Wirkung |
|---|---|---|
| `play`, `pause`, `previous`, `next` | entfällt | Wiedergabe gemäß gemeldeter Gerätefunktion |
| `volume`, `mute` | Zahl 0–1 bzw. boolescher Wert | Lautstärke oder Stummschaltung eines Players |
| `seek` | Sekunden zwischen 0 und aktueller Dauer | Zu einer Position in einem zeitlich begrenzten Medium springen |
| `group` | `before` und `after` als Aliaslisten | Aktuellen Stand prüfen, abgewählte Mitglieder lösen, neue Einzelräume hinzufügen und die Zustandsmeldungen abwarten. Der Koordinator bleibt an erster Stelle |
| `browse` | entfällt oder opake Ordnerkennung | Konfigurierten Einstieg öffnen oder einen Ordner aufrufen |
| `search` | 1–128 druckbare Zeichen | Suche am konfigurierten Einstieg, sobald dieser `can_search` meldet |
| `start` | opake Kennung eines abspielbaren Eintrags | Nach Prüfung des Ziels und der Gruppe die von HA gelieferten Medienkennung und Typ an `play_media` übergeben |

Für die Navigation genügen Leserechte am Dashboard und Zugriff auf die Quelle mit dem angemeldeten HA-Konto. Die übrigen Befehle erfordern außerdem Steuerrechte. Ein Auftrag läuft höchstens 15 Sekunden, bei `search` und `start` bis zu 30 Sekunden. Bei `stale` die Gruppen- oder Quellenansicht neu aufbauen. Bei `changed` den Einstieg erneut anfragen, sofern die Quellenansicht noch aktiv ist.

### Herkunft und Grenzen

Ohne `sources` meldet der Server `unavailable`. Der konfigurierte HA-Medienknoten öffnet direkt Apple Music in der Sonos Web Bridge. Aus der bestehenden Benutzerverbindung liefert `media_player/browse_media` die Ordner für den ausgewählten Player. Für die Suche dient `media_source/search_media` mit der festen Kennung des Einstiegsknotens. Die Auswahl von Ordnern oder Suchtreffern bewirkt keine Wiedergabe.

Nur beim oben angegebenen Apple-Music-Einstieg sendet der Server zuerst die verfügbaren Treffer und fragt anschließend einmal über denselben HA-WebSocket mit demselben Suchtext bei `media-source://sonos_web_bridge/apple_music/library_search` nach. Die Bridge kann so Treffer aus der persönlichen Mediathek ergänzen, sobald ihr Index bereitsteht. Nur neue Kombinationen aus Medientyp und Originalkennung kommen als zweite Nachricht mit gleicher `id`, `op: "search"`, gleicher `seq` und `append: true`. Der Client hängt deren `items` an die aktive Liste an. Reihenfolge, bestehende Kennungen und Auswahl bleiben erhalten. Bei einem Fehler oder nach 30 Sekunden ohne Antwort bleibt die erste Liste nutzbar. Bei einem Wechsel verwirft der Server ausstehende Ergänzungen. Die Rückkehr aus einem Ordner zum zwischengespeicherten Suchergebnis enthält auch die bisherigen Ergänzungen und löst keine weitere Abfrage aus.

Die Reihenfolge im Antwortfeld `items` entspricht HA. Jeder Eintrag enthält `id`, `title`, `can_play` und `can_expand`. Zusätzlich können unter anderem `media_class`, `subtitle`, `disabled` und `thumbnail` vorliegen. Die Antwort enthält `can_search` für die Suche am Einstieg und gegebenenfalls die positive Zahl `not_shown` für von HA ausgelassene Inhalte. Die Bridge kann einen eigenen Weiter-Ordner liefern. Pro Antwort sind bis zu 512 Einträge und bis zu 32 Ordnerebenen zulässig.

Die Kennungen gelten nur für die aktuelle Verbindung, das Ziel und die zugehörige Ansicht. Der Server behält die Ordnerkette für die Rückkehr. Beim Öffnen lädt er die Inhalte neu. Vor dem Start überprüft er den ausgewählten Inhalt im zugehörigen Ordner. Das letzte Suchergebnis kann für die Rückkehr und den Start bis zu 60 Sekunden erneut verwendet werden. Danach wird die Suche wiederholt. Bei Änderungen der Gruppe oder der gemeldeten `source_list` werden die Kennungen verworfen. Ohne ein Ereignis des Anbieters sieht die Anzeige Änderungen am Katalog beim erneuten Aufruf. Es gibt keine periodischen Abfragen.

Bilder gelangen als relative Pfade `media/<Kennung>` über die bestehende Sitzungs- und Veröffentlichungsfreigabe zur Anzeige. Die App akzeptiert eng begrenzte HA-Bildpfade und die im Manifest einzeln freigegebenen Apple-Bildhosts. Externe Aufrufe verwenden HTTPS an öffentlichen IPv4-Adressen ohne Umleitungen, Cookies oder HA-Zugangsdaten. Pro Verbindung sind drei parallele Bildabrufe und 32 zwischengespeicherte JPEGs bis 96 × 96 Pixel möglich. Ein Original darf höchstens 2 MB und 12 Megapixel umfassen.

Die lokalen Tests in `tests/test_media_stream.py` prüfen beide WebSocket-Strecken, Befehlsziele, Gruppen, Suche, Ordnernavigation und den Zugriff auf Vorschaubilder mit simulierten HA-Antworten.

## Geschützte Alarmsteuerung

Ab Version 2.6.0 wird die Freigabe direkt an einer lesbaren Alarm-Entität konfiguriert. Beispiel für einen einzelnen Manifest-Eintrag

```json
{"entity":"alarm_control_panel.home","alias":"alarm","read":true,"control":true,
 "alarm":["armed_home","armed_away","armed_night","disarmed"]}
```

Die Liste darf zusätzlich `armed_vacation` enthalten. Ohne Liste gibt es keine Freigabe. Bei Alarmfreigaben sind nur der Rohzustand und leere Attribut- und Aktionslisten zulässig. Keine Trigger-, Umgehungs- oder Zwangsfunktion. Für das Entschärfen muss die Integration tatsächlich Codes prüfen. Der Server bietet es nur bei gemeldetem Zahl- oder Textformat und expliziter Freigabe an. Eine laufende Scharf- oder Unscharfschaltung lässt keine weitere Bedienung zu.

Einmal pro Verbindung fragt das Backend auf dem bestehenden Benutzer-WebSocket die HA-Dienste ab. Es bildet die Schnittmenge aus Manifest, aktueller Rolle, verfügbaren Diensten, Zustand und unterstützten Modi. Nachträgliche Änderungen am Dienstregister erfordern eine neue Verbindung. Die endgültige Rechte- und Codeprüfung liegt bei Home Assistant und der Integration. Die optionale Meldung `open_sensors` liefert Sperren. Die Namen stammen nur aus lesbaren Quellen. Wenn eine Tür oder ein Fenster zwischenzeitlich sicher geschlossen ist, wird eine ältere Offenmeldung desselben Kontakts verworfen. Ein leeres Feld garantiert keine Scharfschaltbarkeit.

Die Anforderung erzeugt eine einmalige Bestätigung für die Sitzung, Entität und Aktion. Nach höchstens 30 Sekunden, einem Zustandswechsel oder Abbruch verfällt sie. Die Host-Seite übernimmt auch dann die Bestätigung, wenn Scharfschalten ohne Code erlaubt ist. Der Server prüft unmittelbar vor dem Senden erneut und lässt je HA-Benutzer höchstens drei Versuche pro Minute mit mindestens einer Sekunde Abstand zu. Das Limit gilt über Verbindungen hinweg im aktuellen App-Prozess. Ein erfolgreicher HA-Aufruf allein genügt nicht. Bei fehlender Zustandsbestätigung wird nach etwa zwölf Sekunden ein Timeout gemeldet. Die Anlage kann trotzdem noch reagieren. Keine automatische Wiederholung.

Siehe [HA-Entität](https://contributors.home-assistant.io/core/entities/alarm-control-panel/), [HA-WebSocket](https://contributors.home-assistant.io/core/internals/websocket-api/) und [Client-API](client.md#alarmdialog).

## Energie auf Anforderung

Die optionale Manifestangabe `energy_history` verwendet dieselbe authentifizierte Verbindung und dieselben Größen- und Zeitgrenzen für Anfragen wie der Raumverlauf. Jedes Wertepaar nennt einen freigegebenen Sensoralias mit `read` und einen ganzzahligen Faktor von 1, 1000 oder 1000000. Für die HA-Statistiken die gespeicherte Einheit prüfen. Tageswerte werden in Wh, Leistungsmittel in W ausgegeben.

```json
{
  "energy_history": {
    "day": {"pvD":["solarCounter",1000],"homeD":["houseCounter",1000]},
    "plot": {"pvW":["solarPower",1],"homeW":["housePower",1]}
  }
}
```

Der Browser übergibt nur die feste ID `energyDay` oder `energyPlot` und die Sequenznummer an `Wallpanel.history`. Die Antwort enthält `day` mit bis zu 128 Energiedifferenzen seit lokaler Mitternacht oder `plot` mit bis zu vier gleich langen Reihen vollständiger Stundenmittel. Nicht verfügbare Werte sind `null`. Der Server fragt über die Sitzung des angemeldeten Benutzers ausschließlich konfigurierte und aktuell sichtbare Sensoren ab. Die Kennung `end` ist der Anfragezeitpunkt. Die Statistik kann zeitlich zurückliegen. Zeitumstellungen ergeben bis zu 25 Intervalle. Die API fordert keinen automatischen Hintergrundabruf an.
