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

Die Ergebnisse gelten für Desktop-Chrome. Die WebView in Fully Kiosk Browser kann andere Prozessgrenzen und Speicherkosten haben. Der frühere [Fire-HD-8-Vergleich](fire-2017.md) betraf die alte Version und Lovelace. Ein Vorher-Nachher-Vergleich der Sandbox auf dem Tablet steht aus.
