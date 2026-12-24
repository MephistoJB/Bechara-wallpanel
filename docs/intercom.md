# Lokale Durchsagen im Wallpanel

Die Funktion ist standardmäßig gesperrt. Die Konfiguration erfolgt pro Dashboard, Benutzer und Raum in den Optionen der App. Die isolierte Dashboard-Datei darf Räume vormerken und abbrechen. Nur das oberste HTTPS-Dokument zeigt den aktiven Mikrofonknopf mit Empfänger oder Anzahl, akzeptiert echte Eingaben, fragt die Freigabe an und versendet Audio. Kein Zugriff aus Vorschau, Fremdseiten oder Dashboard-Code auf Stream, Cookie oder Medienadresse.

## Einrichtung und Abnahme

1. Vor dem Rollout die App samt Daten sichern und den aktuellen Dashboardexport über Ingress prüfen. Die neue App zuerst ohne Räume installieren. Bestehende Basis-URL, Proxy und Rechte beibehalten. Das Image benötigt FFmpeg und prlimit. Direkter lokaler Zugriff auf Port 9128 muss den tatsächlichen Absender erhalten. Ist das etwa durch NAT unmöglich, bleibt der Abruf gesperrt.
2. Unter `intercom_url` ausschließlich die lokale HTTP-Basis aus privater IPv4 und Port 9128 ohne abschließenden Schrägstrich eintragen. Das ist der Klartext-Abruf im vertrauenswürdigen LAN zwischen Gerät und App. Die Mikrofonseite und der Upload erfordern weiterhin HTTPS. Keine Portweiterleitung oder öffentliche Freigabe einrichten.
3. Je Eintrag unter `intercom_rooms` die folgenden Felder verwenden. Fehler in der Zuordnung können alle Freigaben sperren. Im Manifest braucht die zugehörige Entität Leserechte und das Attribut `group_members`. Die Sitzung benötigt zusätzlich Steuerrechte. Der Server verwendet den HA-Benutzer der Sitzung und prüft vor jedem Auftrag erneut.
4. Zum Abnehmen nur ein Ziel mit `verified` auf false und kurzer Frist eintragen. App mit geänderten Optionen starten und die Anzeige neu laden. Erst in Anwesenheit des Besitzers und im vereinbarten Zeitraum testen. Bei unklarer Isolation, falscher Lautstärke oder ausbleibender TV-Rückkehr sofort stoppen. Für dauerhafte Freigabe müssen Einzeltest, Gruppentrennung und gegebenenfalls TV-/Musiktest bestanden sein. Freigaben bei Geräte- oder Zuordnungsänderungen neu prüfen.

| Feld | Inhalt |
|---|---|
| dashboard, user | Dashboard-ID und vollständige HA-Benutzer-ID |
| room, label | Logischer Schlüssel und kurzer Anzeigename der vertrauenswürdigen Taste |
| entity | Geprüfte primäre media_player-Entität, keine Surround-Dublette |
| platform | sonos, playbar oder apple_tv |
| receiver | Private IPv4 des direkt abrufenden Players bzw. des tatsächlich abrufenden HA-Hosts |
| volume | Ganzzahl 1 bis 30 in Prozent, im Test höchstens 15 und immer die niedrigere vereinbarte Grenze einhalten |
| verified | Nur nach Abnahme einschalten |
| test_until | Optionaler Unix-Zeitpunkt in Sekunden, beim App-Start maximal 900 Sekunden in der Zukunft. Befristete Tests dürfen nur ein Ziel haben. Nach Ablauf wird der Versand auch in einer geöffneten Seite verweigert. |

Der [Beispieladapter](../tools/examples/intercom-client.js) wird nach client.js in das eigene Dashboard eingebunden. Im privaten Referenzdashboard sind die Schlüssel living, dining, bath, bedroom, child1, child2 und child3 fest den sichtbaren Tasten in dieser Reihenfolge zugeordnet. Die private Zuordnung der Kinder entspricht nicht zwingend der Nummerierung der Medienaliase. Namen im Attribut data-children und in den Host-Labels abgleichen.

## Ablauf und Grenzen

* Der erste Druck pro Seitenladung prüft nur die Freigabe. Danach erneut drücken und halten. Außerhalb loslassen verwirft die Aufnahme. Bei mehreren Empfängern bleiben nach dem Loslassen zwei Sekunden für einen Abbruch. Kein automatischer Neuversand.
* Upload einmalig als WebM/Opus bis 1 MiB. Ein begrenzter FFmpeg-Prozess dekodiert zu Mono-WAV mit 48 kHz. Die dekodierte Länge muss mindestens 350 ms und weniger als 20 Sekunden betragen. Das Backend akzeptiert höchstens zwei gleichzeitige Aufträge und einen je Sitzung. Keine Aufzeichnung im Dateisystem. Pro Raum bleibt eine zufällige, an Empfängeradresse und Host gebundene Abrufmöglichkeit für höchstens 32 Sekunden, mit bis zu acht GET-Abrufen. Für den Zeitraum bleibt der Raum belegt. Ein Neustart verwirft Medien und macht frühere Uploads ungültig. Der Replay-Schutz hält bis zu 65.536 Vorgangskennungen pro Prozess.
* Nur explizite Einzelmitgliedschaft im aktuellen HA-Rohzustand ist zulässig. Keine Gruppenänderung. Sonos erhält announce mit Lautstärke. Bei Testfreigaben muss auch die aktuelle Lautstärke unter oder auf dem vereinbarten Limit liegen, weil [HA Sonos](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/sonos/media_player.py) bei globalError auf normale Wiedergabe zurückfallen kann. Kein automatisches Zurückschalten ohne belastbare Zuordnung des Quellenwechsels. Die [Sonos-Voraussetzungen](https://www.home-assistant.io/integrations/sonos/) einschließlich TCP 1443 vom HA-Host separat prüfen.
* Die [Apple-TV-Integration](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/apple_tv/media_player.py) entscheidet über StreamFile bzw. PlayURL. [pyatv](https://pyatv.dev/documentation/supported_features/) unterstützt RAOP. Nur ruhende, isolierte Geräte mit bekannter zulässiger Lautstärke kommen in Betracht. Ohne belegte Gruppentrennung keine Freigabe. Keine automatische Musikfortsetzung.
* „Übergeben“ bedeutet HA-Annahme plus GET durch den vorgesehenen Empfänger. Ein Teilabruf beweist keine vollständige oder hörbare Ausgabe. „Unklar“ erfordert eine Prüfung vor Ort. Weder der Host noch das Add-on leiten aus der API eine Hörbestätigung ab.

## Rückweg

Die Raumliste und die Abrufbasis leeren und die App neu starten. Dadurch erlöschen alle flüchtigen Freigaben. Den gesicherten Dashboardexport als Entwurf importieren, Zuordnungen und Rechte vergleichen, dann die vorherige Fassung veröffentlichen und neu laden. Falls auch der App-Code zurückgesetzt werden soll, die gesicherte App-Version mit den dazugehörigen Daten wiederherstellen. Zwischenzeitliche Änderungen vorher sichern und abgleichen. Healthcheck, Ingress, Direktanmeldung, Live-Daten und bisherige Kacheln gegenprüfen. Keine Datenbankmigration für Intercom.

## Lokale Tests

Im Projektstamm mit Chrome, Node und FFmpeg ausführen. Die Aufnahmen werden simuliert. Nur stumme Testdaten gehen durch FFmpeg.

```sh
CHROME=chrome .venv/bin/python -m pytest -q tests/test_intercom_server.py tests/test_intercom_host.py
node --test tests/client.test.cjs
node tests/webview.cjs
```
