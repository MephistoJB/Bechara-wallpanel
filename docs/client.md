# Dashboard und Tablet

## Meldeknopf und Handy-Link

Ab 2.5.0 zeigt die Host-Seite mit `/dashboard/<id>/?report=1` einen Meldeknopf unten rechts. Für das Handy öffnet `/dashboard/<id>/report` direkt das Formular. Im Editor unter **To-dos** beide URLs kopieren. Die Anzeige benötigt dafür keine Quellcodeänderung. Bei der Standardadresse bleibt der Knopf ausgeblendet. Die [Meldeseite](todos.md) lädt erst beim Öffnen. Bei der Rückkehr wird das Dashboard neu geladen.

## Eigenes Dashboard

1. Im Ingress ein Dashboard anlegen oder „Zuhause“ duplizieren. Unter **Basis-URL** die gemeinsame Adresse prüfen. Die Vorschau enthält Testdaten.
2. Unter Zugriffsberechtigungen mindestens den Testbenutzer auswählen. Zum Schalten braucht auch ein Administrator eine ausdrückliche Steuerfreigabe. Für Wandgeräte möglichst einen eigenen HA-Benutzer mit minimalen Rechten verwenden.
3. In der Entitätsauswahl einen Temperatursensor mit Alias `temp`, Leserecht und Transformation `temperature` hinzufügen. Eine Lampe als `lamp` mit Lese- und Steuerrecht sowie der Aktion `lamp_toggle` für `toggle` eintragen. Im Referenz-Dashboard heißen die beiden Lichtkennungen `light` und `light_toggle`.
4. Als `index.html` zum Beispiel folgenden Inhalt speichern.

```html
<!doctype html>
<html lang="de">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Esszimmer</title>
<link rel="stylesheet" href="style.css">
<h1>Esszimmer</h1>
<p id="temp">–</p>
<button id="light" disabled>Licht</button>
<p id="status" role="status"></p>
<script src="/client.js"></script>
<script src="dashboard.js"></script>
</html>
```

5. In `style.css` eine gut lesbare Grundgröße und große Touchflächen wählen, etwa `body { font: 24px sans-serif } button { font: inherit; padding: 1em }`. Die Datei `dashboard.js` könnte so aussehen.

```js
var temp = document.getElementById('temp');
var light = document.getElementById('light');
var statusText = document.getElementById('status');
Wallpanel.subscribe('temp', function (value) {
  temp.textContent = value == null ? '–' : value;
});
Wallpanel.onStatus(function (status) {
  light.disabled = status !== 'online';
  statusText.textContent = light.disabled ? 'Daten veraltet · ' + status : '';
});
Wallpanel.onAck(function (ack) {
  statusText.textContent = ack.ok ? '' : 'Schalten fehlgeschlagen';
});
light.onclick = function () { Wallpanel.action('lamp_toggle'); };
```

6. Prüfen, speichern und veröffentlichen. Die kopierte URL direkt in einem Testprofil öffnen. Zugriff, unverfügbare Werte und Verhalten nach Verbindungsverlust testen. Schaltversuche nur mit geeigneten Testgeräten durchführen.

Lokale Dateien relativ zum Dashboard verlinken, etwa `assets/logo.png` oder `shared/logo.png`. Für neue Inhalte nur geprüften Code von vertrauenswürdigen Administratoren verwenden. Texte aus Home Assistant mit `textContent` setzen. Das vollständige Beispiel in [wallpanel/example](../wallpanel/example) trennt Markup, Styles und Ereignisbehandlung. Bei der Ersteinrichtung die Beispielentitäten austauschen. `wallpanel.clock` liefert die Serverzeit.

## Externe HTTPS-Seiten

Ab 2.1.0 kann jede veröffentlichte Anzeige eine öffentliche oder lokale HTTPS-Adresse ohne Domainliste oder App-Option einbetten. Das Tablet muss den Namen auflösen, das Ziel erreichen und dem TLS-Zertifikat vertrauen. Ein normales Element mit `src` fordert die Seite direkt beim Aufbau an.

```html
<iframe title="Übersicht" src="https://status.example/ansicht"
        sandbox="allow-scripts" referrerpolicy="no-referrer"></iframe>
```

Auf dem Fire HD 8 empfiehlt sich ein Knopf und ein eigener Bereich für die externe Seite. Das folgende Beispiel lädt erst beim Antippen und gibt den Frame beim Schließen frei. So entsteht vor dem Öffnen kein externer Abruf, auch in WebViews ohne Lazy Loading.

```html
<button id="toggleView" aria-expanded="false" aria-controls="view">Übersicht öffnen</button>
<div id="view"></div>
<script>
(function () {
  var button = document.getElementById('toggleView');
  var view = document.getElementById('view');
  button.onclick = function () {
    var frame = view.firstChild;
    if (frame) {
      view.removeChild(frame);
    } else {
      frame = document.createElement('iframe');
      frame.title = 'Übersicht';
      frame.setAttribute('sandbox', 'allow-scripts');
      frame.setAttribute('referrerpolicy', 'no-referrer');
      frame.src = 'https://status.example/ansicht';
      view.appendChild(frame);
    }
    button.setAttribute('aria-expanded', view.firstChild ? 'true' : 'false');
    button.textContent = view.firstChild ? 'Übersicht schließen' : 'Übersicht öffnen';
  };
}());
</script>
```

In einer Anzeige mit interner Navigation den Frame auch beim Ansichtswechsel entfernen. Die Zurück-Taste außerhalb des Frames erreichbar halten. Ein `load`-Ereignis verrät bei fremden Dokumenten nicht, ob die Ansicht tatsächlich funktioniert. Mit Touch am Zielgerät prüfen. Die Editor-Vorschau unterbindet externe Einbettungen, `tools.dashboard preview` zeigt offline einen Platzhalter.

JavaScript kann im Ziel laufen. Wegen der [vererbten Sandbox](security.md#externe-https-seiten) können Ressourcen und Daten trotz HTTP 200 fehlen. Die Ansicht braucht dann eine dafür vorgesehene Einbettungsseite des Anbieters. Kein HA-Login im Frame. Keine Benutzereingaben, HA-Zustände oder internen Pfade in Zieladressen übernehmen.

## Bibliothek

Die Host-Seite öffnet einen WebSocket pro Anzeige unter `/dashboard/<id>/ws`, bei HTTPS mit WSS. `/client.js` verbindet sich im isolierten Dokument über einen MessageChannel mit der Host-Seite. Das unten beschriebene API bleibt unverändert. Im lokalen Einzeltest ohne Frame übernimmt die Bibliothek den Test-WebSocket selbst. Produktive Dashboard-Dateien laufen nur im Frame. Die Sandbox erlaubt weder Cookie- und Storage-Zugriff noch direkte Netzwerk-APIs. Für dynamische Inhalte die Wallpanel-API und für Cover den relativen Pfad `cover/<alias>?v=…` verwenden. Interne Adressen sind vertraulich und können verfallen. Sie liest keine Cookies oder Zugangsdaten aus JavaScript. Alle Registrierungen gelten bis zum Verlassen der Seite. Daher jedes Element und jeden Handler einmal beim Start registrieren.

| Aufruf | Verhalten |
|---|---|
| `Wallpanel.subscribe(alias, fn)` | Liefert den letzten bekannten Wert sofort, falls vorhanden, danach Werte aus Snapshots und Änderungen dieses Alias. `null` bedeutet nicht verfügbar. |
| `Wallpanel.onStatus(fn)` | Liefert den aktuellen Status sofort und bei Änderungen. Nur `online` zeigt einen synchronisierten Zustand an. |
| `Wallpanel.action(id, params)` | Sendet eine vorab freigegebene Aktion, etwa `Wallpanel.action('volume', {volume_level:0.25})`. Parameter sind bei einfachen Aktionen optional. `false` bedeutet offline, `true` bedeutet abgesendet. |
| `Wallpanel.onAck(fn)` | Empfängt Quittungen mit `id`, `ok` und im Fehlerfall `error`. Das Abonnement liefert den tatsächlichen Gerätezustand. |
| `Wallpanel.history(id, seq)` | Fordert 24 Stunden für einen freigegebenen Raum an. Nur beim Öffnen senden. Die positive Ganzzahl `seq` bezeichnet den Abruf, `false` bedeutet offline. |
| `Wallpanel.onHistory(fn)` | Empfängt Verlauf oder Fehler. Nur Antworten zum aktuell geöffneten Raum mit der zuletzt gesendeten Nummer verwenden. |
| `Wallpanel.media(alias, seq, op, value)` | Sendet eine [Medienanfrage](stream.md#mediensteuerung-und-apple-music) über die vorhandene Verbindung. Zielalias und fortlaufende Nummer vor dem Versand festhalten. `false` bedeutet offline. |
| `Wallpanel.onMedia(fn)` | Liefert `id`, `seq`, `op`, `ok` sowie das Ergebnis oder `error`. Nur zugehörige Antworten für die noch geöffnete Ansicht verarbeiten. Bei `changed` den Quelleneinstieg neu laden. |

Vor dem ersten Snapshot gilt `connecting`. Bei `offline` bleiben die letzten Werte sichtbar, als veraltet markiert. Verbindungsversuche erfolgen nach 1, 2, 4 Sekunden bis maximal 60 Sekunden plus weniger als 500 ms Zufallsanteil. Befehle werden nie nachgesendet. Bei `expired` (4401), `revoked` (4403) oder `published` (4410) endet der automatische Neuaufbau. Manuell wieder öffnen und gegebenenfalls anmelden. Bei einer wiederholt gescheiterten Verbindung prüft die Host-Seite den Sitzungsstatus mit einem geschützten Aufruf. Bei gesperrtem oder ausgetauschtem Stand beendet sie die Versuche und zeigt eine Schaltfläche zum Neuladen. Bei anhaltendem Offline-Status URL und Berechtigungen prüfen und erneut öffnen. Siehe auch [Protokoll und Transformationen](stream.md).

## Fully Kiosk Browser

- Fire OS, Fully-Version, WebView-Version, effektive CSS-Breite und -Höhe festhalten. Auf Fire OS hängen WebView-Aktualisierungen vom System ab. Siehe [Herstellerhinweise zu Fire-Geräten](https://www.fully-kiosk.com/docs/en/faq/fire).
- Querformat und Vollbild wählen. Genau eine [Start URL](https://www.fully-kiosk.com/docs/en/configuration/web-content) setzen, mit abschließendem Schrägstrich, z. B. `https://panel.example.org/dashboard/fire/`. Keine Anmeldedaten in der URL speichern. JavaScript und Cookies zulassen. Das zusätzliche [Fully JavaScript Interface](https://www.fully-kiosk.com/docs/en/configuration/advanced-web) ausschalten.
- Sowohl die Dashboard-Adresse als auch die HA-Anmeldung im selben WebView erlauben. Die TLS-Prüfung aktiv lassen. Mit dem vorgesehenen HA-Konto anmelden und nach App-Neustart die Sitzung prüfen. Bei leerer Login-Seite zuerst die HA-Anmeldung direkt im WebView testen.
- [Auto Reload](https://www.fully-kiosk.com/docs/en/configuration/web-auto-reload) bei Inaktivität, Aufwachen und Netzwerkwechsel deaktivieren. Cookies beim App-Start behalten. Erst nach erfolgreichem Funktionstest Kioskmodus und lokale Ausstiegssperre einrichten.
- WLAN auf dem Testgerät kurz trennen. Veraltete Werte und gesperrte Bedienelemente prüfen, anschließend erneuten Snapshot und nur eine aktive Clientverbindung in der Diagnose kontrollieren.

## Kompatibilitätsmatrix

| Umgebung | Prüfumfang und Stand |
|---|---|
| Chrome 159 auf macOS, 1280 × 800 CSS-Pixel | Zwei Sitzungen, opake Frames, Anfragen, Berechtigungen, Aktion und Wiederverbindung mit simuliertem HA getestet. [Architekturvergleich](architecture-benchmark.md) |
| Fire HD 8 (2018), Fully, Fire OS 6 oder 7 | Zielgerät. Echte WebView-Version erfassen. Anmeldung, HTTPS/WSS, Wiederanlauf, Touchbedienung und 24 Stunden Laufzeit am Gerät offen. |
| Ältere Android-WebViews, Chromium 60 und 74 | Statische Prüfung für Chrome 60 und 74 bestanden. ES5-Syntax, Flexbox ohne gap, Range, SVG und WebSockets geprüft. Login der installierten HA-Version gesondert prüfen. Kein bestätigter Mindeststand. |
| Fire HD 8 (2017), Android 8.1.0, Fully 1.61.4, WebView 138 | [Gerätevergleich](fire-2017.md) der Version 1.0.1 mit drei Messpaaren. Anmeldung und Datenverbindung bestätigt. Einige SVG-Symbole fehlten im Screenshot. [A/B-Vergleich mit Version 2.0.0](architecture-benchmark.md#fire-hd-8-von-2017-mit-fully-kiosk-browser) mit je drei Warmstarts bestanden. |
| Aktuelles Android System WebView mit Fully | Kontrollgruppe. Gleiche Prüfungen wie auf Fire OS einschließlich Sitzungswiderruf und Aufwachen. |

Die native Auflösung 1280 × 800 kann etwa 853 × 533 CSS-Pixeln entsprechen. Für einen Größenvergleich `--width 853 --height 533` im Benchmark verwenden. Die Referenz verwendet relative Spaltenbreiten und Höhen, mindestens 44 CSS-Pixel hohe Bedienelemente und eine gestapelte Ansicht auf schmalen Displays. Die Darstellung bleibt ohne Unterstützung für `accent-color` funktionsfähig. Ein geänderter User-Agent oder Viewport emuliert weder die WebView-Engine noch den Arbeitsspeicher des Fire HD.

## Alarmdialog

Voraussetzungen sind ein veröffentlichtes Dashboard mit HTTPS, eine explizite [Alarmfreigabe](stream.md#geschützte-alarmsteuerung) und die Rolle Steuern. Die isolierte Vorschau aktiviert keine echten Aktionen.

- `Wallpanel.onAlarm(fn)` liefert für jede freigegebene Entität Nachrichten mit `t: "alarm"`, `id` (Alias), `state`, `modes`, `format`, `required` und `blockers`. Das Ergebnis der Registrierung ist eine Funktion zum Abmelden. Nur die gemeldeten Modi bei passendem Zustand und aktiver Verbindung anzeigen. Bei Trennung alte Freigaben verwerfen. Ein leerer Modusvorrat bedeutet nur Anzeige.
- `Wallpanel.alarm(alias, mode)` fordert nach bewusster Auswahl einen Dialog der Host-Seite an und liefert die Sequenznummer oder `false`. Der Dialog zeigt Anlage und Aktion. Niemals selbst einen Code abfragen. Die Eingabe erfolgt ausschließlich im Host, auch für `disarmed`. Bei Navigation mit `Wallpanel.cancelAlarm(alias, seq)` einen offenen Dialog verwerfen. Bereits an HA gesendete Aufträge können dadurch nicht zurückgenommen werden.
- Derselbe Listener erhält `t: "alarm_result"`, `id`, `seq` und `error` mit `null`, `cancelled`, `blocked`, `denied`, `timeout` oder `failed`. Ergebnisse anhand von Alias und Sequenz zuordnen. Als Anzeige ausschließlich die tatsächliche Meldung von `Wallpanel.subscribe(alias, fn)` verwenden. Bei Fehlern nicht automatisch wiederholen.

### Lokaler Anzeigestand ab 2.10.0

Mit `"display_memory": true` im Manifest kann ein veröffentlichtes Dashboard einen kleinen numerischen Anzeigestand über Seitenneuladungen hinweg behalten. Das gilt pro Browserprofil, Benutzer, Berechtigungsstufe, Dashboard-Generation und Veröffentlichung. Eine neue Veröffentlichung beginnt leer. Der vertrauenswürdige Host speichert höchstens 128 Zeilen mit je zwölf nichtnegativen, sicheren Ganzzahlen. Kein Zugriff des Dashboards auf Cookies oder Web Storage. Keine Geheimnisse, Meldungstexte, Berechtigungen oder auszuführenden Befehle hinterlegen. Der Anzeigestand ist kein Nachweis für eine Freigabe. Bei deaktiviertem Speicher oder im privaten Browser kann er fehlen.

Die Anzeige übergibt einmalig einen eigenen MessageChannel an die vorhandene Host-Seite. Der Host akzeptiert nur den eingerichteten, opaken Hauptframe und dessen freigegebenen Pfad. Der erste Empfang liefert den Bestand oder ein leeres Array. Ein leeres Array zum Host löscht den Eintrag. Neue Werte nur bei Änderungen senden. Die Vorschau hat keinen solchen Speicher.

```js
var memory = new MessageChannel();
memory.port1.onmessage = function (e) { restoreDisplay(e.data); };
parent.postMessage('display:' + location.pathname, location.origin, [memory.port2]);
// Nach dem Wiederherstellen bei einer Benutzeraktion
memory.port1.postMessage([[1, 0, Date.now()]]);
```
