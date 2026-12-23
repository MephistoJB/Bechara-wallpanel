# 2.2.0

- Eigener Reiter **Dokumentation** in jedem Dashboard. Einträge mit Schlagwörtern, Status und Prüfhinweisen suchen, pflegen und kopieren. Die App zeigt dazu automatisch die gespeicherten Zuordnungen von Alias, Entität und Aktionen.
- Eigene Ingress-API für die Pflege durch Codex. Eintragsrevisionen verhindern das Überschreiben paralleler Änderungen. Änderungen der Dokumentation lassen Entwürfe, Veröffentlichungen und Sitzungen unberührt.
- Vor dem Update die App sichern. Das neue SQLite-Schema 3 wird automatisch eingerichtet. Für eine Rückkehr zu 2.1.0 ist die vorherige Sicherung erforderlich. Dashboard-ZIPs enthalten keine Dokumentation.

# 2.1.0

- Alle veröffentlichten Dashboards können HTTPS-Seiten direkt per HTML-Iframe laden. Keine zusätzliche Konfiguration. Der Host und die Clientbibliothek bleiben unverändert.
- Vor dem Update vorhandene Einbettungen prüfen. Bisher blockierte Ziele können beim nächsten Laden Anfragen auslösen. Eingebettete Seiten erben die Sandbox. Die Regeln des Zielservers können Anmeldung, Darstellung und Datenabrufe verhindern.
- Erkennbare Frame-Aufrufe der Host-Seite und des OAuth-Callbacks werden vor der Anmeldung abgewiesen. Die Ingress-Vorschau bleibt offline.

# 2.0.0

- Eine gemeinsame Basis-URL in der Verwaltung. Aktive Veröffentlichungen sind sofort unter `/dashboard/<id>/` verfügbar. Der Link lässt sich in Übersicht und Editor kopieren.
- Isolierte Ausführung im Sandbox-Iframe. Nur die Host-Seite verbindet sich mit dem Dashboard-WebSocket. Separate Cookies und Autorisierung pro Dashboard.
- Automatische Übernahme der ersten bisherigen Adresse und der weiteren ID-gebundenen Altadressen. Die bisherigen Dateien, Versionen und Benutzerfreigaben bleiben erhalten.
- Vor dem Update alle Tabs und Kioskseiten aus 1.x schließen. Nach dem Update über die Dashboard-Adresse neu öffnen. Für HTTPS-Proxys die gesamte Basis einschließlich `/frame/` und WebSocket-Subprotokoll durchreichen. Interne Dateipfade nicht protokollieren.

# 1.0.1

Der Editor zeigt die UTF-8-Größe jeder Datei sowie die Summen pro Quelltyp und insgesamt beim Schreiben.


# 1.0.0

Erste lokale Version mit Ingress-Editor, getrennten Dashboard-Hosts, OAuth mit PKCE, HA-Echtzeitdaten, Gerätefreigaben, ZIP-Austausch und Fire-HD-Beispiel.
