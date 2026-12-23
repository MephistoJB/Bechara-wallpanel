# Kaltstart ohne externe Einbettung

Der Test prüft den Start des Schlafzimmer-Dashboards bis zur Übernahme des ersten Zustands. Die Netzwerkkachel bleibt dabei geschlossen. Die Messung erfasst weder das Öffnen einer externen Seite noch die Leistung auf dem Fire HD 8.

## Versuchsaufbau

Das Test-Dashboard und das zugehörige Messskript gehören zum lokalen Entwicklungsstand. Die Messung verwendet die Methode des öffentlichen [Architekturvergleichs](../tools/compare_arch.py). Beide Server liefern dasselbe neutrale Schlafzimmer-Paket aus. Eine Sitzung im Arbeitsspeicher und der Zustand aus `preview.json` ersetzen die Anmeldung und den Home-Assistant-Datenstrom. Die Host-Seite, die Dashboard-Sandbox, der Client und der Verbindungsaufbau laufen in Chrome. Jeder Lauf startet einen eigenen Browser mit leerem Profil. Die Reihenfolge wechselt von Paar zu Paar.

## Messung auf noraserver

Chrome 159.0.8154.113 headless auf macOS 15.8.3 x86_64 mit Touch-Emulation bei 1280 × 799 CSS-Pixeln. Median aus vier Kaltstarts je Variante, in Klammern Minimum und Maximum.

| Messgröße | Vorher | Mit HTTPS-Einbettungen |
|---|---:|---:|
| Ende des Ladeereignisses | 3.106 ms (2.425–3.952) | 2.440 ms (2.334–3.819) |
| Erster Zustand übernommen | 3.126 ms (2.447–4.000) | 2.552 ms (2.349–3.834) |
| HTTP-Anfragen | 8 | 8 |
| HTTP-Nutzdaten | 49.084 Byte (49.082–49.086) | 49.084,5 Byte (49.082–49.086) |
| WebSockets | 1 | 1 |
| DOM-Elemente inklusive Host | 729 | 729 |
| CPU der Renderer im Leerlauf | 0,15 % (0–0,58) | 0,00 % (0–0) |
| Belegter JavaScript-Heap | 3,78 MiB (3,78–3,84) | 3,79 MiB (3,78–3,85) |
| RSS aller vier Renderer | 401,71 MiB (401,18–413,03) | 401,81 MiB (401,10–403,62) |

Die beiden Zeiten beginnen mit der Navigation des Hauptfensters. Das Ladeereignis endet bei `loadEventEnd`. Ein MutationObserver erkennt die Übernahme des Zustands am Entfernen der Klasse `stale`. HTTP-Nutzdaten sind die Summe der übermittelten Antwortgrößen nach etwaiger Kompression, ohne Header, WebSocket-Upgrade und Nachrichten. Die komprimierte Host-Seite schwankt um wenige Bytes, weil sie pro Sitzung neue Zufallswerte enthält.

Eine Sekunde nach dem Start beginnt eine dreisekündige Ruhephase. Die Prozessorzeit der Renderer wird relativ zur Dauer des Intervalls gemessen. 100 % entsprechen einem Kern. Die Auflösung von `ps` auf macOS beträgt 10 ms. Kleine Werte können als null erscheinen. Am Ende werden der belegte JavaScript-Heap und die RSS aller Renderer der Testinstanz einschließlich Reserveprozessen erfasst. Gemeinsame Speicherseiten können mehrfach zählen. Details zur [Messmethode](architecture-benchmark.md#messmethode).

## Einordnung

Die vier Vergleichspaare isolieren die Änderung der Dashboard-CSP. Anschließend wurde die serverseitige Prüfung auf eingebettete Anmeldungen ergänzt. Ein zusätzlicher Kontrolllauf mit `--rounds 1 --idle 3` prüfte diesen Stand gegen dieselbe Referenz. Auch dort gab es je acht HTTP-Anfragen, einen WebSocket und 729 Elemente bei 49.082 bzw. 49.084 Byte. Der erste Zustand erschien nach 2.405 bzw. 3.158 ms. Dieser Einzelvergleich zeigt die umgekehrte Reihenfolge bei den Startzeiten und fließt nicht in die Tabelle ein.

Die Last auf dem gemeinsam genutzten Rechner war während der Messung sehr hoch. Aus den Laufzeiten und Speicherwerten lässt sich keine kleine Änderung der Leistung ableiten. Die Zahl der Anfragen, WebSockets und DOM-Elemente blieb gleich. Der Test prüft bei jedem Start, dass weder `network.js` noch `network.css` oder externe Dokumente abgerufen werden und sich die Anfragezähler im Leerlauf nicht ändern. Der geänderte CSP-Wert im Dashboard-Header hat dieselbe Länge wie sein Vorgänger. Für den Start wird kein zusätzlicher Client-Code benötigt.

## Kontrolle mit echter Netzwerkübersicht

Am 23. Dezember 2026 lief zusätzlich das private Schlafzimmer-Paket mit dem lokalen Add-on, Testwerten und einer echten HTTPS-Verbindung zum Ziel. Chrome 159 verwendete ein frisches Profil je Aufruf, 1280 × 799 und Touch-Emulation. Die Tests verwendeten weder eine Ausnahme für Zertifikate noch Änderungen an Zielantworten.

| Prüfung | Direkt geöffnet | Im Dashboard |
|---|---|---|
| Ressourcen | 12 erfolgreiche Antworten, darunter 3 Skripte und ein Datenabruf | HTML mit 200, zwei Stylesheets und zwei Skriptanforderungen blockiert, kein Datenabruf |
| Darstellung | Gestaltete Topologie mit Canvas | Ungestaltetes HTML ohne Topologie |
| Cookies | Keine gesendet oder gesetzt | Keine gesendet oder gesetzt, JavaScript-Zugriff wirft `SecurityError` |
| Touch | Clients einblenden und zwischen Hierarchie und Grafik wechseln funktioniert | Kontrollkästchen reagiert nativ, Ansichtswechsel ohne Wirkung |
| Rückkehr | Eigenständige Seite | „Zurück“ entfernt den Frame, Fokus wieder auf der Endgerätekarte, Dashboard-URL unverändert |

Die Zielseite lieferte Ressourcen mit `Cross-Origin-Resource-Policy: same-origin`. Unter der geerbten opaken Origin verweigerte Chrome deren Nutzung und blockierte zusätzlich ein Skript wegen fehlender CORS-Freigabe. Ein separater Test mit simulierter öffentlicher Ausgangsadresse wurde bereits durch den lokalen Netzwerkschutz des Browsers blockiert. Ein funktionierender Direktaufruf reicht für eine Einbettung nicht aus.

Der Vergleich ohne externe Seite bleibt von dieser Einschränkung unabhängig. Für eine funktionsfähige Topologie braucht es eine vom Ziel unterstützte Ansicht für opake Frames. Die Ladezeit einer interaktiven Topologie im Frame konnte deshalb nicht ermittelt werden. Die automatisierten Tests verwenden unabhängig vom privaten Ziel kontrollierte HTTPS-Antworten mit ausführbarem JavaScript und einem lesbaren Datenendpunkt.
