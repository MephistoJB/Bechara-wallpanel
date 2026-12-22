# 2.0.0

- Eine gemeinsame Basis-URL in der Verwaltung. Aktive Veröffentlichungen sind sofort unter `/dashboard/<id>/` verfügbar. Der Link lässt sich in Übersicht und Editor kopieren.
- Isolierte Ausführung im Sandbox-Iframe. Nur die Host-Seite verbindet sich mit dem Dashboard-WebSocket. Separate Cookies und Autorisierung pro Dashboard.
- Automatische Übernahme der ersten bisherigen Adresse und der weiteren ID-gebundenen Altadressen. Die bisherigen Dateien, Versionen und Benutzerfreigaben bleiben erhalten.
- Vor dem Update alle Tabs und Kioskseiten aus 1.x schließen. Nach dem Update über die Dashboard-Adresse neu öffnen. Für HTTPS-Proxys die gesamte Basis einschließlich `/frame/` und WebSocket-Subprotokoll durchreichen. Interne Dateipfade nicht protokollieren.

# 1.0.1

Der Editor zeigt die UTF-8-Größe jeder Datei sowie die Summen pro Quelltyp und insgesamt beim Schreiben.


# 1.0.0

Erste lokale Version mit Ingress-Editor, getrennten Dashboard-Hosts, OAuth mit PKCE, HA-Echtzeitdaten, Gerätefreigaben, ZIP-Austausch und Fire-HD-Beispiel.
