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

Entitäts-IDs gegen die tatsächlichen IDs austauschen. Aliase und Aktions-IDs sind jeweils eindeutig, beginnen mit einem ASCII-Buchstaben und dürfen danach Buchstaben, Ziffern, Bindestrich und Unterstrich enthalten. Maximal 63 Zeichen. `constructor` und `prototype` sind reserviert. Pro Dashboard sind bis zu 256 Einträge mit je 32 Attributen sowie 64 Aggregate möglich. Eine Entität darf unter verschiedenen Aliasen mehrfach verwendet werden.

`read` und `control` sind separate boolesche Freigaben und standardmäßig aus. Jede Aktion erfordert zusätzlich Steuerrechte am Dashboard und die [Berechtigung in Home Assistant](https://contributors.home-assistant.io/core/internals/permissions/). Dienste laufen als `call_service` im Benutzerkontext mit einer vom Server vorgegebenen Zielentität. Für Gruppen, Skripte oder andere indirekte Wirkungen gilt der in Home Assistant konfigurierte Wirkungsbereich. Nur tatsächlich gewünschte Geräte freigeben.

### Transformationen

| transform | Ausgabe |
|---|---|
| `raw` (Standard) | Zustand als Zeichenkette |
| `number`, `temperature` | Dezimalkomma mit `digits` Nachkommastellen (0–4, Standard 1), Temperatur mit Einheit °C, °F oder K |
| `date`, `time` | Deutscher Wochentag mit Tag und Monat bzw. Stunde und Minute aus ISO-Werten. `wallpanel.clock` liefert die Serverzeit im Minutentakt, Standardzone Europe/Berlin |
| `weather` | Objekt mit übersetztem Wetterzustand und gewählten Attributen, etwa `temperature` |
| `calendar` | Objekt mit aktuellem Kalenderzustand und den gewählten Terminattributen, etwa `message`, `start_time`, `end_time` |
| `media` | Objekt mit Wiedergabestatus und gewählten Metadaten, siehe Beispiel |
| `history` | Bis zu 32 numerische Sensorwerte. Nach der ersten lesbaren Meldung einmaliger Abruf über die [Verlaufs-API](https://contributors.home-assistant.io/core/internals/rest-api/) pro Verbindung, danach Fortschreibung aus Ereignissen. Ohne Recorder-Daten beginnt die Reihe beim aktuellen Wert |

Fehlende, unbekannte oder nicht verfügbare Zustände ergeben `null`. Sobald Attribute ausgewählt sind, entsteht ein Objekt mit `state` und den angeforderten Attributen. Nur skalare Werte werden ausgegeben. Verschachtelte Werte und Zeichenketten über 2048 Zeichen ergeben `null`. `history` und die interne Uhr erlauben keine Attribute. Keine vertraulichen Sensoren oder Attribute freigeben. Namen wie `access_token` und `entity_picture` sind gesperrt.

Für Sonos gibt `cover_version` eine Kennung statt der Bild-URL aus Home Assistant zurück. Nur bei neuer Kennung das relative Ziel `cover/music?v=<Kennung>` laden, hier für den Alias `music`. Bei `null` das Bild ausblenden. Der Server prüft auch vor einem Cache-Treffer die Leseberechtigung über `/api/states/{entity_id}`. Er lädt ausschließlich vom festen HA-Medienproxy, folgt keinen Weiterleitungen und skaliert JPEG, PNG oder WebP auf höchstens 320 × 320 Pixel. Grenzen sind 5 MB Eingabe, 12 Megapixel und 32 verkleinerte JPEGs im Prozesscache.

Aggregate verwenden die Rohzustände explizit lesbarer Quellaliase. `any` liefert `on`, sobald mindestens ein Kontakt offen ist, und `off`, wenn alle geschlossen sind. `count` zählt eingeschaltete Kontakte. `sum` und `mean` rechnen mit Zahlen. Fehlen zur Berechnung nötige Eingaben, ist das Ergebnis `null`.

### Aktionskatalog

| Domain | Dienste und zulässige numerische Bereiche |
|---|---|
| light | toggle, turn_off, turn_on optional mit brightness 0–255 |
| switch, input_boolean, fan | toggle, turn_off, turn_on |
| media_player | media_play_pause, media_play, media_pause, media_next_track, media_previous_track, volume_up, volume_down, volume_set mit volume_level 0–1 |
| cover | open_cover, close_cover, stop_cover, set_cover_position mit position 0–100 |
| climate | set_temperature mit temperature 5–35 |

Im Manifest steht der Dienst ohne Domain. Für jede parametrisierte Aktion legt `params` die Grenzen inklusive beider Endpunkte fest. Engere Grenzen sind zulässig. Der Aufruf muss exakt die definierten Parameter liefern. Helligkeit und Position erfordern ganze Zahlen. Home Assistant kann je nach Gerät weitere Einschränkungen anwenden.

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
