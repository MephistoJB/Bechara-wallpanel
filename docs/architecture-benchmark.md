# Performance der Dashboard-Isolation

## Reproduktion

Vom Repository-Stamm mit der [Entwicklungsumgebung](../README.md#entwicklung), Chrome und der Git-Historie bis einschließlich [32a4b49](https://github.com/MephistoJB/Bechara-wallpanel/commit/32a4b491fc1fb91cd084b8cd3be4bcd3f7772f1b) ausführen.

```sh
.venv/bin/python -m tools.compare_arch --rounds 3 --idle 6 --clicks 20
```

Der Vergleich verwendet die tatsächlichen HTTP-Server der Version 1.0.1 und des Arbeitsbaums. Die alte Version wird in ein temporäres Verzeichnis exportiert. Beide liefern das Referenz-Dashboard `fire` aus. Das Werkzeug prüft vorab, dass HTML, CSS und Dashboard-JavaScript bytegleich sind. Die alte Version führt diese Dateien im Hauptfenster aus. Die neue Version nutzt eine Host-Seite und einen Sandbox-Frame mit opaker Origin.

Jeder Lauf startet eine neue Chrome-Instanz mit leerem Profil und eine eigene SQLite-Datenbank im Arbeitsspeicher. Eine künstliche Sitzung ersetzt die Anmeldung. HTTP-Auslieferung, Cookie-Prüfung, WebSocket-Aufbau, Client und Bedienoberfläche sind echt. Ein lokaler Testdienst ersetzt die Home-Assistant-Kommunikation hinter dem WebSocket. Er schickt einmal die Beispieldaten ohne Cover und beantwortet jeden Lichtklick mit einem Zustandswechsel und einer Bestätigung. Dabei werden keine Geräte geschaltet. Die Messung trifft keine Aussage über OAuth-Latenz, reale HA-Aktionen oder die Dauer einer Geräteantwort.

## Messmethode

- **Laden und Bereitstehen** beginnen mit der Navigation des Hauptfensters. `loadEventEnd` bezeichnet das Ende des Ladeereignisses. Ein MutationObserver protokolliert separat, wann nach dem Einlesen des HTML der Verbindungsstatus online und die Lichtschaltfläche aktiv sind. Dieser Zeitpunkt kann vor oder nach dem Ladeereignis liegen.
- **Bedienung** misst die Zeit vom programmatischen Klick bis zur DOM-Änderung von `aria-pressed` nach der WebSocket-Antwort. Die Zeit bis zur tatsächlichen Bildschirmdarstellung bleibt offen. Auf jede Antwort folgen 200 ms Pause.
- **CPU** umfasst die Chrome-Renderer der Testinstanz. Auf macOS wird die Differenz der mit `ps` ermittelten CPU-Zeit durch die Dauer des Intervalls geteilt. 100 % entsprechen einem Kern. Die Auflösung von 10 ms begrenzt die Aussagekraft bei niedriger Last. Die separate Hauptthread-Messung summiert über das Chrome DevTools Protocol die Änderung von `TaskDuration` für die Seite und gegebenenfalls den eigenen Frame-Prozess. Die Messung beginnt nach einer Sekunde Beruhigungszeit.
- **RAM** wird am Ende der Ruhephase erfasst. Der verwendete JavaScript-Heap stammt aus `JSHeapUsedSize`. Die Summe der Renderer-RSS schließt Reserveprozesse ein und zählt gemeinsame Speicherseiten mehrfach. Sie ist keine Messung des privaten Speicherbedarfs. Die DOM-Zahl umfasst die Elemente aller Dokumente.
- **HTTP** zählt die Antworten des App-Servers ohne WebSocket-Upgrade. Die Nutzdaten sind die Summe der Content-Length-Werte nach etwaiger Kompression, ohne Header und WebSocket-Nachrichten. Das Werkzeug prüft je Lauf, dass genau ein WebSocket entsteht und nach dem Laden keine weiteren HTTP-Anfragen eintreffen.

## Ergebnisse auf noraserver

Chrome 159.0.8154.113 headless auf macOS 15.8.3 x86_64, 1280 × 800 CSS-Pixel, Loopback. Median aus drei Kaltstarts je Variante, abwechselnde Reihenfolge pro Paar, jeweils sechs Sekunden Ruhe und 20 Klicks. Die Klickzeit ist der Median der drei laufweisen Mediane.

| Messwert | 1.0.1 | Mit Sandbox |
|---|---:|---:|
| Ladezeit | 107,4 ms | 1.904,7 ms |
| Bedienbereit | 270,4 ms | 1.908,4 ms |
| Spanne bis bedienbereit | 233,2–386,9 ms | 1.827,6–2.619,1 ms |
| Klick bis DOM-Änderung | 2,45 ms | 3,15 ms |
| CPU der Renderer in Ruhe | 0,478 % | 0,000 % |
| CPU der Renderer während der Klicks | 2,252 % | 2,649 % |
| Hauptthread-Belegung in Ruhe | 0,205 % | 0,012 % |
| Hauptthread-Belegung während der Klicks | 1,287 % | 1,490 % |
| Renderer-Prozesse | 3 | 4 |
| Summierte Renderer-RSS | 293,28 MiB | 386,49 MiB |
| Verwendeter JavaScript-Heap | 1,78 MiB | 3,06 MiB |
| DOM-Elemente | 76 | 87 |
| HTTP-Anfragen | 4 | 5 |
| HTTP-Nutzdaten | 5.242 B | 7.240 B |
| WebSockets | 1 | 1 |
| Weitere HTTP-Anfragen nach der Initialisierung | 0 | 0 |

**Der wesentliche Nachteil ist der Kaltstart.** Das Dashboard war in der Sandbox im Median 1,64 Sekunden später bedienbar. Chrome erzeugte einen zusätzlichen Renderer für den Frame. Die summierte RSS stieg um 93,21 MiB. Welcher Anteil der Startzeit allein auf diesen Prozess entfällt, wurde nicht getrennt gemessen. Die Zusatzkosten im laufenden Betrieb lagen bei 0,70 ms pro Testaktion und 0,40 Prozentpunkten Renderer-CPU während der Klicks.

Die kurze Ruhephase erfasst auch Nacharbeiten des Browserstarts. Ein auf null gerundeter CPU-Wert bedeutet, dass der Zähler im Messintervall nicht weiterzählte. Aus diesen drei Läufen lässt sich kein belastbarer Vorteil in Ruhe oder eine Vorhersage des Langzeitverbrauchs ableiten. Parallele Last auf dem Entwicklungsrechner und Messinstrumentierung können die Werte beeinflussen.

Die Ergebnisse gelten für Desktop-Chrome. Die WebView in Fully Kiosk Browser kann andere Prozessgrenzen und Speicherkosten haben. Der frühere [Fire-HD-8-Vergleich](fire-2017.md) betraf die alte Version und Lovelace. Die getrennte Messung der beiden App-Versionen auf dem Tablet folgt unten.

## Fire HD 8 von 2017 mit Fully Kiosk Browser

Am 22. Dezember 2026 wurde dasselbe Dashboard `fire` vor und nach dem produktiven Update mit Fully 1.61.4, Android 8.1.0 und WebView 138.0.7204.63 gemessen. Querformat, 1280 × 799 CSS-Pixel. Die verwendeten Dateien stimmten bytegenau überein. Die folgenden Werte sind Mediane aus drei gültigen Warmstarts pro Version auf dem Tablet.

| Messwert | 1.0.1 | 2.0.0 |
|---|---:|---:|
| Ende des Ladeereignisses | 203 ms | 339 ms |
| Bedienbereit | 413 ms | 784 ms |
| Abgelehnter Testbefehl bis Bestätigung | 4,2 ms | 7,4 ms |
| CPU in Ruhe, Anteil eines Kerns | 11,28 % | 12,32 % |
| PSS des erfassten Prozessbestands | 369,19 MiB | 295,71 MiB |
| Belegter JS-Heap | 19,06 MiB | 20,13 MiB |
| DOM-Elemente insgesamt | 76 | 87 |
| HTTP-Anfragen | 4 | 5 |
| WebSockets und initiale Snapshots | 1 / 1 | 1 / 1 |
| Weitere HTTP-Anfragen in Ruhe | 0 | 0 |

**Die zusätzliche Startzeit betrug im Median 371 ms.** Die Aktion benötigte 3,2 ms mehr bis zur Antwort. Der Speicher schwankte stark. Fully war zwischenzeitlich kurz nicht erreichbar, und WebView kann Speicher aus vorherigen Seitenaufrufen zurückhalten. Die niedrigere PSS der zweiten Serie belegt keine ursächliche Einsparung durch die Sandbox. Anders als in Desktop-Chrome wurden in beiden Geräteserien jeweils drei Prozesse erfasst.

| Version und Lauf | Laden (ms) | Bereit (ms) | Antwort (ms) | CPU Ruhe (%) | PSS (MiB) | JS-Heap (MiB) |
|---|---:|---:|---:|---:|---:|---:|
| 1.0.1 · 1 | 137 | 398 | 3,7 | 11,28 | 405,13 | 24,01 |
| 1.0.1 · 2 | 231 | 413 | 4,7 | 10,49 | 369,19 | 19,06 |
| 1.0.1 · 3 | 203 | 539 | 4,2 | 13,46 | 368,78 | 18,67 |
| 2.0.0 · 1 | 339 | 784 | 7,4 | 12,32 | 368,18 | 55,41 |
| 2.0.0 · 2 | 607 | 1.167 | 6,4 | 12,08 | 295,71 | 20,13 |
| 2.0.0 · 3 | 291 | 405 | 29,4 | 14,10 | 293,91 | 18,18 |

### Messablauf

1. Vor dem Test Fully-Startadresse, aktuelle Ansicht, Tab und Bildschirmschoner kontrollieren. Über den autorisierten ADB-Client auf dem macserver die Fully-WebView per Chrome DevTools Protocol beobachten. Über die native HA-Anmeldung das Dashboard öffnen und den ersten Seitenaufbau als Aufwärmlauf verwerfen.
2. Mit vorhandenem Cache neu laden. Navigation Timing des Hauptfensters für das Ladeereignis verwenden. Ab 200 ms nach dem Ladebefehl in etwa 100-ms-Schritten bis zum vollständigen Dokument, dem ersten Snapshot und der sichtbaren Online-Kennung prüfen. Ab Version 2 die Kennung im isolierten Dokument beobachten. Die Bereitschaftszeit enthält das Abfrageintervall und den Messkanal.
3. Zwei Sekunden stabilisieren lassen. Den Zuwachs der Prozess-CPU über zehn Sekunden anhand von Android-Prozessstatistiken erfassen. Anschließend PSS aus `dumpsys meminfo` für Fully und die erfassten WebView-Prozesse summieren. Heap und Netzwerkanfragen aus CDP, Elementzahl aus Hauptdokument und Frame. In keinem gültigen Lauf trat eine JavaScript-Ausnahme auf.
4. Eine im Manifest nicht vorhandene Testaktion fünfmal mit 200 ms Abstand senden. Bis zur negativen Quittung über `onAck` messen und je Lauf den Median bilden. Der Versuch prüft den Weg zwischen Dashboard, Server und Dashboard. Geräte- und HA-Schaltzeiten sind darin nicht enthalten.
5. Die Serien wurden nacheinander gemessen. Einen unterbrochenen Versuch mit abgeschaltetem Display und einen Lauf mit aktivem Bildschirmschoner ausschließen. Nach den Messungen abmelden, die ursprüngliche Lovelace-Anzeige wiederherstellen und die unveränderte Start-URL, Tab 0 und den aktiven Bildschirmschoner kontrollieren. Der Test war keine 24-Stunden-Messung.
