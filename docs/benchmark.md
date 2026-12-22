# Messverfahren und Performance-Review

Für die aktuelle Auslieferung gilt der [direkte Architekturvergleich](architecture-benchmark.md) mit echten HTTP-Servern und allen Renderer-Prozessen. Die folgende Einzelmessung dokumentiert den separaten Stand von 1.0.1. Ergänzend liegt ein [Vergleich auf dem echten Fire HD 8 von 2017 mit Fully Kiosk Browser](fire-2017.md) vor.

## Reproduzierbare lokale Prüfung

Aus dem Projektstamm mit Python 3.13, aiohttp, Playwright, Chrome und Node.js ausführen. Für das von Playwright verwaltete Chromium nach `.venv/bin/playwright install chromium` den Parameter `--channel chrome` weglassen.

```sh
node --test tests/client.test.cjs
.venv/bin/python tools/benchmark.py --channel chrome --screenshot /private/tmp/fire.png
.venv/bin/python tools/benchmark.py --channel chrome --width 853 --height 533
```

Ohne URL prüft das Werkzeug die einzelne Anzeige außerhalb der Produktiv-Sandbox. Es startet auf Loopback einen flüchtigen HTTP- und WebSocket-Server mit den echten Dashboard-Dateien, konstanten Beispielzuständen und simulierten Aktionen. Es prüft eine Verbindung, keine weiteren HTTP-Anfragen im Leerlauf und keine JavaScript-Ausnahmen. Nach dem Leerlauf folgen ein Lichtklick und 20 Änderungen der Luftfeuchte im Abstand von mindestens 200 ms. Kein Zugriff auf Home Assistant. Die Testinstrumentierung ist vom Add-on getrennt.

### Einzelmessung auf noraserver

Chrome 159.0.8154.113 headless auf macOS 15.8.3 x86_64, 1280 × 800 CSS-Pixel, lokales Beispiel ohne Albumgrafik, ohne Login. Keine Fire-Messung.

| Kennzahl | Ergebnis |
|---|---:|
| HTTP-Anfragen / WebSockets | 4 / 1 |
| Übertragene JavaScript-Nutzdaten komprimiert | 2 451 B |
| DOM-Elemente | 76 |
| loadEventEnd / Verbunden sichtbar | 210,4 / 477 ms |
| Automatisierter Klick bis sichtbarer Zustandswechsel | 200 ms |
| Zustandsmeldung bis DOM-Nachweis, Median | 16,9 ms |
| Hauptthread belegt, 10 s Leerlauf / Änderungen / gesamt ab Initialisierung | 0,011 / 5,407 / 1,71 % |
| WebSocket-Nutzdaten kumuliert, Start / nach Leerlauf / Ende | 330 / 330 / 1 227 B |
| Belegter JS-Heap, Start / nach Leerlauf / Ende | 2 676 200 / 2 676 200 / 3 439 824 B |
| Renderer-RSS, Start / nach Leerlauf / Ende | 302 740 / 303 016 / 309 164 KiB |
| JavaScript-Ausnahmen | 0 |

Die Bibliothek bleibt bereits als lesbarer Quelltext unter 10 KB, das Beispiel mit Bibliothek unter 50 KB. Die Tests prüfen beides. Nur abonnierte Elemente werden adressiert. Die Uhr läuft serverseitig im Minutentakt, im Browser existiert nur bei Verbindungsverlust ein Wiederanlauf-Timer. Ein neues Cover wird ausschließlich bei geänderter Kennung gesetzt. Das Beispiel zeigt keine permanenten Animationen.

Die Messung verwendet die Browser-Performance-API für Ladezeit und kodierte JS-Größe sowie CDP für Heap, Knotenzahl und Hauptthread-Zeit. `TaskDuration` geteilt durch Intervalllänge beschreibt die Hauptthread-Belegung. Systemweite CPU-Last muss separat erfasst werden. RSS summiert die Renderer des isolierten Browserlaufs einschließlich gemeinsam genutzter Speicherbereiche. Diese Werte enthalten Browser- und Messaufwand. Die DOM-Nachweise umfassen Playwright-Wartezeiten und messen keine physische Displaylatenz. WebSocket-Bytes zählen Anwendungsnachrichten beider Richtungen ohne Protokoll-Overhead. Kurze Laufzeit und Heap-Anstieg erlauben keine Aussage über Langzeitstabilität.

## Vergleich mit Lovelace und Langzeitprüfung

1. In einer Testinstanz eine native Lovelace-Ansicht mit denselben Sensoren, Uhr, Wetter, Kontakten, Licht, Anwesenheit und Sonos samt identischem Bildmaterial vorbereiten. Anzahl sichtbarer Werte, Fläche, Berechtigungen, Datenquellen und Aktualisierungsfrequenzen angleichen. Bestehende produktive Ansichten unverändert lassen.
2. Je Lauf einen frischen Browserprozess verwenden. Pro Variante fünf Kalt- und fünf Warmstarts in wechselnder Reihenfolge, gleiche Helligkeit, Netzwerk, Temperatur und Bildschirmgröße. Anmeldung vor der Messung abschließen. Für einen Desktop-Vergleich diese Befehle mit Testadressen und einem tatsächlich sichtbaren, erst nach Initialisierung verfügbaren Lovelace-Selektor ausführen.

```sh
.venv/bin/python tools/benchmark.py --channel chrome --url https://panel.example.org/dashboard/fire/ --idle 300
.venv/bin/python tools/benchmark.py --channel chrome --url https://ha.example.org/lovelace/test --ready 'hui-light-card' --idle 300
```

Der URL-Modus öffnet ein isoliertes Browserfenster, wartet auf die manuelle Anmeldung, leert den Browser-HTTP-Cache und lädt erneut. Er sendet keine Testaktionen. Service-Worker-Caches und nachträglich geladene Module gesondert berücksichtigen. Für Warmstarts in derselben Sitzung mit aktiven DevTools erneut laden, Cache beibehalten. Bei Version 2 wartet die Messung im Frame auf die Bereitschaft. Die DOM- und Hauptthread-Zähler des Hauptdokuments erfassen separat laufende Frame-Prozesse unvollständig. Dafür das Vergleichswerkzeug verwenden. Bei Lovelace enthält `elements` nur das äußere Dokument. Für den Vergleich `nodes` aus CDP und den DOM-Zähler der Performance-Tools einschließlich Shadow DOM heranziehen. Bei sehr vielen Ressourcen die vollständige Netzwerkliste in DevTools prüfen. Keine HAR-Dateien mit Sitzungscookies ablegen.

3. Zehn Minuten Ruhe, danach in beiden Ansichten dieselben 100 Sensorwechsel mit 1 Hz auslösen. In einer zweiten Reihe 20 einzelne Interaktionen mit einem Testlicht durchführen. Zeitpunkte von Touch, HA-Änderung und Anzeige per synchronisierter Testaufzeichnung erfassen. Median und 95. Perzentil getrennt berichten. Rücksetzbare Testentitäten verwenden.
4. Auf dem Fire HD tatsächliche WebView-Version, Viewport, Gerätemodell und Fully-Version dokumentieren. Mit freigegebenem USB-Debugging über Android Studio Profiler oder `adb shell dumpsys meminfo` und `adb shell top` App- und Renderer-Prozesse erfassen. RAM als PSS und CPU relativ zu einem Kern über die gesamte Messung sowie pro Ruhe- und Änderungsphase berichten. HTTP- und WebSocket-Volumen über dieselben Zeitfenster vergleichen.
5. Mindestens 24 Stunden pro Variante mit identischer Last laufen lassen. `--idle 86400` erzeugt auf dem Desktop alle fünf Minuten einen Messpunkt. Auf dem Gerät im selben Raster PSS, Heap, CPU, Abstürze, Reloads, Reconnects und Nachrichtenvolumen notieren. Nach Aufwärmen stündliche Speicher-Minima auf anhaltenden Anstieg prüfen. Geplante Verbindungsabbrüche getrennt protokollieren.

Ein Vergleichsvorteil gegenüber Lovelace oder eine 24-Stunden-Freigabe lässt sich aus dem lokalen Kurztest allein nicht ableiten.

### Native Ansicht ohne Speicherung

Für den Vergleich mit den fünf nativen Karten eine lokale Kopie von `wallpanel/example/manifest.json` unter `generated/` ablegen und dort die acht realen HA-IDs einsetzen. Die Aliasnamen beibehalten. In einer eigenen Browsersitzung starten und im Terminal erst nach vollständiger Anmeldung Enter drücken.

```sh
.venv/bin/python tools/benchmark.py --channel chrome --url https://ha.example.org/lovelace/0 --native-manifest generated/vergleich.json --idle 300
```

Der Browser erhält für die Messung seine Antwort auf `lovelace/config` aus dem lokalen Testprogramm. Es liefert eine Ansicht mit Uhr, Wetter, Entitätsliste, Licht und Media Control. Der Frontend-Code und die Zustände kommen live von Home Assistant. Die Ansicht wird nie in HA gespeichert. Die Karte für Licht und die Medienkarte würden echte Geräte schalten. Während dieser Messung keine Interaktion mit dem Dashboard ausführen. Für die Spielzeit, Datenübertragung und Speicherauslastung der vollständigen HA-Oberfläche gelten die auf der Instanz vorhandenen Erweiterungen. WebSocket-Routing über Playwright erzeugt zusätzliche Messlast und kann die Zählung beeinflussen. Messwerte und Grenzen stehen im [Prüfbericht](review.md).
