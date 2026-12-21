# AGENTS.md

## Projekt

Bechara Wallpanel ist ein Home-Assistant-Add-on zur zentralen Verwaltung und Auslieferung individuell entwickelter HTML-Dashboards. Der [Projektauftrag](./Projektauftrag.md) ist die maßgebliche Spezifikation für Implementierung, Abnahme und Dokumentation. Bei Architekturentscheidungen hat die Ressourcenschonung des Dashboard-Clients Vorrang. Das primäre Zielgerät ist das Fire HD 8 (2018).

## Arbeitsumgebung

- Verwende den noraserver als primäre Arbeitsumgebung. Verwende den macserver ausschließlich nach ausdrücklicher Genehmigung.
- Ändere produktive Home-Assistant-Dashboards und bestehende Netzwerkkonfigurationen nur nach vorheriger Freigabe.
- Beziehe benötigte Entwicklungszugangsdaten gemäß der allgemeinen Anweisung zuerst über Psono MCP. Halte `token.md` lokal und von Git ignoriert. Schreibe keine Geheimwerte in Repository-Dateien oder Logs.
- Nutze für das installierte Add-on die vorgesehenen Home-Assistant- und Supervisor-Schnittstellen.

## Architektur und Sicherheit

- Trenne Administration, Backend und Dashboard-Client. Schütze die Administration über Ingress und verwende getrennte Origins und eine Sandbox für die Editor-Vorschau gemäß Projektauftrag.
- Liefere handgeschriebenes HTML, statisches CSS und Vanilla JavaScript aus. Halte den Dashboard-Client frei von Frameworks und generischen Renderern.
- Bereite Daten serverseitig auf und prüfe dort Sitzungen, Dashboard-Berechtigungen sowie Entitäts- und Aktionsfreigaben. Halte Home-Assistant-Tokens serverseitig und führe Aktionen möglichst im Kontext des authentifizierten Benutzers aus.
- Verwende eine persistente WebSocket-Verbindung pro Dashboard-Client. Sende beim Verbindungsaufbau einen Snapshot, danach nur Änderungen. Verwende kein regelmäßiges Entitäts-Polling.
- Prüfe vor der Implementierung die offiziellen Home-Assistant-Schnittstellen. Python mit aiohttp ist die bevorzugte Ausgangsbasis. Bewerte Go und dokumentiere die Entscheidung.

## Koordination mit Subagenten

- Agiere als Supervisor und setze Subagenten ein, wo immer sich Arbeit sinnvoll delegieren lässt. Gib jedem Subagenten einen klar abgegrenzten Auftrag und ein überprüfbares Ziel.
- Kontrolliere Fortschritt und Zwischenergebnisse während der gesamten Bearbeitung. Gleiche die Arbeit regelmäßig mit dem beabsichtigten Ergebnis, dem Projektauftrag und den geltenden Vorgaben ab.
- Greife bei Abweichungen ein. Präzisiere oder ändere Aufträge, veranlasse Nacharbeit oder korrigiere und integriere die Ergebnisse selbst. Prüfe das zusammengeführte Ergebnis vor der Abnahme. Die Verantwortung für das Gesamtergebnis bleibt bei dir.

## Entwicklung und Prüfung

- Halte Änderungen auf den Projektauftrag fokussiert und prüfe die betroffenen Funktionen. Dokumentiere Build-, Test- und Benchmarkbefehle hier, sobald sie im Projekt verifiziert sind.
- Prüfe ältere Fire-OS-WebViews und Fully Kiosk Browser. Kennzeichne bei Benchmarks das tatsächlich verwendete Gerät und unterscheide Messungen am Zielgerät von Simulationen.
- Halte den Projektauftrag und die zugehörige Dokumentation beim Entwickeln im Blick.

## Git und GitHub

- Erstelle für jede logisch zusammengehörige Änderung einen separaten Commit.
- Lege zu Beginn der Projektarbeit ein GitHub-Projekt für Bechara Wallpanel an. Für diese Ersteinrichtung darfst du GitHub auch direkt nutzen und die GitHub CLI (`gh`) bei Bedarf installieren und einrichten.
- Verwende für die laufenden GitHub-Zugriffe den GitHub MCP.
- Veröffentliche Änderungen auf GitHub nur auf ausdrückliche Anweisung.
