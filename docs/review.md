# Prüfung von 2.0.0 am 22. Dezember 2026

Auf noraserver bestanden 37 Python-Tests einschließlich Playwright mit Chrome und sechs Node-Tests. Ruff und die statische Prüfung auf ES5 und Browser-APIs für Chrome 60 und 74 bestanden. Die neue Auslieferung wurde mit echter HTTP- und WebSocket-Schicht auf Loopback und simulierter Home-Assistant-Gegenseite geprüft. [A/B-Vergleich samt Grenzen](architecture-benchmark.md).

- Eine neue ID war ohne Konfigurationsänderung unmittelbar nach Veröffentlichung verfügbar. URL und Kopierschaltfläche folgten dem Aktivierungsstatus. Der Test ersetzt die Systemzwischenablage an der Browsergrenze.
- Im selben Browserprofil waren gleichzeitig zwei Sitzungen mit getrennten Cookies und Berechtigungen aktiv. Das Test-Dashboard mit Steuerungsrecht erhielt eine positive Antwort. Das andere erhielt für denselben Befehl eine Ablehnung. Der opake Frame hatte keinen Zugriff auf Eltern-DOM, Cookies und Origin-Speicher.
- Bei der unabhängigen Prüfung wurden die Bindung an die Dashboard-Generation, die einmalige Portübergabe und die Prüfung nach abgelehntem Wiederaufbau ergänzt. Die Regressionstests decken Löschung und Wiederanlage, Import, laufende OAuth-Vorgänge, parallele Sitzungen, abgelehnte Handshakes, erneute Initialisierung, Abmeldung und Widerruf ab.
- Die alte Konfiguration wurde auf eine Basis mit ID-gebundenen Altadressen überführt. Eine neue Initialisierung aus derselben Datenbank behielt die Konfiguration. Die Migration lässt Dokumente und Versionshistorie unverändert.

## Produktives Update auf 2.0.0

Nach der HA-Teilsicherung wurde die GitHub-App über den Supervisor von 1.0.1 auf 2.0.0 aktualisiert. Die bisherige erste Adresse wurde automatisch zur Basis. Healthcheck 200, Anmeldung beider aktiven Anzeigen per Weiterleitung, Verwaltungs-API am Dashboard-Port 404. Watchdog und automatischer Start blieben aktiv.

Die beiden veröffentlichten Dashboards `fire` und `schlafzimmer` waren gleichzeitig in einem Browserprofil über dieselbe Basis erreichbar. Beide erhielten jeweils einen eigenen WebSocket und einen Snapshot. Beide Dokumente hatten eine opake Origin. Die drei bzw. sechs Live-Dateien stimmten bytegenau mit der Sicherung überein. Manifeste, Rechte, gemeinsame Dateien, Revisionen und Versionslisten waren gleich. Beide lokalen Schriften der Schlafzimmeransicht luden. Der bereits fehlende Vorhersagewert blieb unverfügbar. Die Prüfung änderte keine Rollen oder Geräte. Beide Abmeldungen lieferten 204. [Ergebnisse auf dem Fire HD 8](architecture-benchmark.md#fire-hd-8-von-2017-mit-fully-kiosk-browser).

# Prüfbericht vom 21. Dezember 2026

Ergänzend liegt ein [Vergleich auf dem echten Fire HD 8 von 2017 mit Fully Kiosk Browser](fire-2017.md) vor.

## Installation und Funktionsnachweis

Die lokale App `local_bechara_wallpanel` wurde über Supervisor unter Home Assistant OS 18.4 mit Core 2026.12.3 und Supervisor 2026.12.4 installiert, gebaut, mit Optionen versehen und auf 1.0.1 aktualisiert. Der auf der Freigabe zurückgelesene Quellstand stimmt mit dem Projektordner wallpanel überein. Supervisor meldete nach dem Neustart started, automatischen Start und aktivierten Watchdog. /health antwortete mit 200. Ein einzelner Supervisor-Messpunkt ergab 35.311.616 Byte App-Speicher. Er beschreibt keinen Langzeitverbrauch. Die Abhängigkeiten wurden separat als Linux-Wheels für Python 3.13 auf amd64 und aarch64 aufgelöst. Nur das tatsächlich installierte System wurde als Container gestartet.

- Über die HA-Schaltfläche **Benutzeroberfläche öffnen** die Administration mit einem aktiven Administratorkonto geladen. Benutzerliste und Entitätskatalog waren verfügbar. Der direkte Dashboard-Port verweigerte den API-Aufruf mit 404 und ein unangemeldetes Stylesheet mit 401.
- Referenz-Dashboard fire unter Ingress mit tatsächlich vorhandenen Entitäten für Wohnzimmer, Haustür, Anwesenheit, Wetter und Sonos verknüpft. Steuerung auf das verwendete HA-Administratorkonto beschränkt. Weitere Administratoren haben Lesezugriff. Keine Freigabe für sonstige Benutzer oder anonyme Clients. Konfiguration nach Update erneut gelesen.
- Dashboard-Aufruf führte zur nativen Anmeldung. Nach Callback HTTP 302 zum ursprünglichen Dashboard, dann 200 und ein HttpOnly-Cookie mit SameSite=Lax. Im lokalen Netz wurde explizit HTTP aktiviert. Die Sitzung hat dort keinen Secure-Schutz. Kein externer Zugriff wurde eingerichtet.
- Der Client erhielt genau einen Snapshot mit zehn verfügbaren Aliasen. Ein nicht freigegebener Befehl wurde mit denied abgelehnt und die Ablehnung angezeigt. In einem Lauf über mehr als eine Minute gab es einen Socket, eine Initialnachricht und eine Änderungsmeldung. Weder Licht noch Sonos wurden im Haushalt testweise geschaltet. Positive Aktionen wurden am simulierten HA-WebSocket überprüft.
- Beim gezielten App-Neustart nach dem Update öffnete der Client nach einem erfolglosen Versuch wieder eine Verbindung mit neuem Snapshot. Die Sitzung überlebte auch ein manuelles Neuladen. Unveränderte JS- und CSS-Dateien wurden nach der Prüfung mit 304 bestätigt. Logout ergab 204 und anschließend ergab die CSS-Anfrage 401.
- Im installierten Editor zeigten Dateiauswahl und Summenzeile für HTML 3.278 B, CSS 4.010 B, JS 3.785 B, insgesamt 11.073 B. Die separat geladene Bibliothek misst 2.919 B. Die unkomprimierte Referenz inklusive Bibliothek umfasst damit 13.992 B vor Bildern.

## Umstellung auf das GitHub-Repository

Der Supervisor hat Version 1.0.1 aus dem öffentlichen Repository gebaut. Die GitHub-App `7b2c0a54_bechara_wallpanel` wurde zunächst ohne externen Port gestartet. Die Verwaltungsübersicht der lokalen App zeigte ein aktiviertes und veröffentlichtes Dashboard, keine gemeinsamen Dateien und keine offenen Sitzungen. Die drei Quelldateien des Entwurfs stimmten bytegenau mit den ausgelieferten Dateien überein. Das mitgelieferte Beispiel entsprach dem ursprünglichen Dateistand. Der gespeicherte Entwurf mit allen Entitäten und Benutzerrechten wurde auf der neuen Installation als Revision 2 veröffentlicht. Der Vorgänger ist dort das frisch installierte Beispiel. Die historischen Zeitstempel sind in der Sicherung der lokalen App enthalten.

Anschließend wurde die lokale App gestoppt und auf manuellen Start ohne Watchdog gesetzt. Die GitHub-App übernahm Port 9128, Optionen, Autostart und Watchdog. Supervisor meldete `started`. Der Healthcheck ergab 200, die Verwaltung am Dashboard-Port 404 und der unangemeldete Dashboard-Aufruf 302. Der Ingress-Abgleich bestätigte Manifest, Dateien und Freigaben. Nach der Anmeldung kamen ein WebSocket und ein vollständiger Snapshot zustande. Alle drei Live-Dateien bestanden den erneuten Bytevergleich. Abmeldung ergab 204, danach war das Stylesheet mit 401 geschützt. Für beide Installationen wurde jeweils eine separate HA-Teilsicherung erfolgreich erstellt.

### Bereinigung am 22. Dezember 2026

Nach Prüfung beider HA-Sicherungen wurden die lokalen App-Quellen separat archiviert, die lokale App deinstalliert und ihr Quellordner aus der Add-ons-Freigabe entfernt. Nach dem Neuladen zeigte der Supervisor im Store und unter den installierten Apps nur die GitHub-Version von Bechara Wallpanel. Ingress, Berechtigungen, Anmeldung, ein vollständiger Snapshot über einen WebSocket und die Abmeldung wurden erneut geprüft. Alle drei ausgelieferten Dashboard-Dateien entsprachen dem gesicherten Stand.

## Automatisierte Abnahme

26 Python-Tests einschließlich Playwright und sechs Node-Tests bestanden. Beim ersten Durchlauf der Umstellung scheiterte die Screenshot-Aufnahme der lokalen Vorschau in Chrome. Der vollständige Wiederholungslauf bestand ohne Codeänderungen. Ruff meldete keine Fehler. [Befehle](../AGENTS.md). Der Browserlauf prüft den echten Editor mit simuliertem Ingress, u. a. Quellgrößen einschließlich mehrbytiger Zeichen und Rückgängig, Tabs, Speichern, dargestellte Vorschau, opake Origin und fehlenden Referrer. Die Programmlogik wird unter anderem gegen fehlende oder falsche Identität, fremde Hostnamen, falschen Origin, wiederverwendeten State, Token-Erneuerung, Datenbankmigration, Sitzungswiderruf und konkurrierende Dashboard-Sitzungen getestet.

Geprüft wurden außerdem Entitäts- und Parametergrenzen, Abonnement nach Unterbrechung, Zustandswechsel, Bilder und Verlauf, Versionskonflikte, getrennte Entwürfe und Veröffentlichungen, Archivgrenzen, Pfadprüfung sowie unerlaubte Asset-Anfragen. Kein generischer Dienstaufruf oder HA-Token im Client. Die Referenz benötigt keine externen Ressourcen. Ein manueller Review der Vertrauensgrenzen ist im [Sicherheitskonzept](security.md) festgehalten. Der Sicherungsweg über Home Assistant wurde dokumentiert. Eine reale Rücksicherung auf dem Produktivsystem wurde nicht vorgenommen.

## Live-Vergleich

Einzelmessungen auf noraserver mit Chrome 159 im Headless-Modus, 1280 × 800 CSS-Pixel, bereits angemeldet, Service Worker blockiert und Browser-Cache per CDP deaktiviert. Für Lovelace lieferte ausschließlich die temporäre Browsersitzung eine Vergleichskonfiguration für fünf native Karten. Alle fünf wurden angezeigt. Die Produktivansichten blieben unverändert. Für die Messung der veröffentlichten Referenz wurde derselbe Gerätesatz verwendet. Geprüft wurde die Sichtbarkeit der Medienkarte bzw. der Online-Status. Dies sind unterschiedliche Bereitschaftskriterien. Die Messung belegt keinen festen Beschleunigungsfaktor.

| Beobachtung | Native HA-Ansicht | Wallpanel |
|---|---:|---:|
| loadEventEnd | 276,9 ms | 71,3 ms |
| Sichtbarkeitskriterium | 14.673 ms | 275 ms |
| Anfragen zu diesem Zeitpunkt | 214 | 4 |
| WebSockets | 1 | 1 |
| Übertragene JS-Daten laut Resource Timing | 6.974.399 B | 2.476 B |
| CDP-Knoten | 6.641 | 379 |
| JS-Heap | 79.398.504 B | 3.465.656 B |
| JS-Heap nach weiteren rund 10 s | 99.306.212 B | 3.251.444 B |
| Anfragen nach weiteren rund 10 s | 236 | 4 |
| WebSocket-Nutzdaten kumuliert am Ende | 6.878.752 B | 314 B |
| Gemeldete Seitenfehler | 1 | 0 |

Die native Ansicht lud weitere Module nach. Playwright meldete dabei ein nicht näher bezeichnetes Objekt als Seitenfehler, auch bei einer Wiederholung. Eine eindeutige Ursache ließ sich nicht ermitteln. Die native Vergleichsmessung enthält zusätzlich WebSocket-Instrumentierung für die isolierte Ansicht. Hintergrundaktivität und die HA-Erweiterungen der Instanz beeinflussen das Ergebnis. Die CPU-, Interaktions- und Aktualisierungsmessungen mit kontrollierten Ereignissen, Befehle und Grenzen der Langzeitprüfung stehen im [Benchmarkbericht](benchmark.md).

## Geräteabdeckung und Grenzen

Die lokale Simulation mit 853 × 533 CSS-Pixeln bestand ebenfalls. Sie ergab vier HTTP-Anfragen, einen Socket, 490,9 ms bis zum sichtbaren Verbindungsstatus, 17,1 ms medianen Nachweis einer Zustandsänderung und keine Seitenfehler. Beide Bildschirmgrößen wurden visuell kontrolliert. Der Client und das Referenzskript bestanden die Syntaxprüfung mit Acorn im ES5-Modus. ESLint mit eslint-plugin-compat 6.2.1 meldete für beide ausgelieferten Skripte und die Browserziele Chrome 60 und 74 keine inkompatiblen API-Aufrufe. Die Gegenprobe mit navigator.clipboard wurde für Chrome 60 abgelehnt. Die Daten von caniuse-lite 1.0.30001835 bestätigen für Chrome 60, 74 und 138 Flexbox, WebSocket, SVG, object-fit, Viewport-Einheiten, Range-Eingabe, Touch-Action, Media Queries und numerische Schriftvarianten. Dabei handelt es sich um statische Prüfungen der Chromium-Funktionen. Herstelleranpassungen im WebView und die eigenständige HA-Anmeldeseite benötigen einen Test am Gerät.

Am 21.12.2026 gegen 21:43 Uhr Europe/Berlin lieferte die aktuelle UniFi-Clientliste 71 WLAN-Einträge bei Limit 500, ohne Offline-Historie. Eine lokale Namenssuche nach Fire, Tablet, Fully, Kiosk, Wallpanel oder Kindle lieferte zwei Kandidaten. Ein Fully-Endpunkt antwortete nicht innerhalb von fünf Sekunden. Am anderen meldete die Geräteabfrage Fire HD 8 **2017**, Android 8.1.0, Fully 1.61.4, WebView 138 und 1280 × 800. Eine verwaltete HA-Integration für fully_kiosk war nicht eingetragen. Geräte mit anderen Namen oder offline sind damit nicht ausgeschlossen. Die aktive Tablet-Anzeige blieb unverändert.

Ein freies Fire HD 8 von 2018 war nicht nachweisbar. Ein realer Kiosk-Lauf, die alten Android-WebView-Engines, systemweite CPU und RAM über 24 Stunden sowie die Langzeitstabilität sind damit nicht am Zielgerät bestätigt. [Geräteprüfungen](client.md) und das reproduzierbare [Messverfahren](benchmark.md) bleiben für eine spätere Hardwareabnahme verfügbar.
