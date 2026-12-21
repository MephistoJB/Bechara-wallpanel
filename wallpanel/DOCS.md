# Bechara Wallpanel

Die Administration unter **Weboberfläche öffnen** ist über Ingress für aktive Home-Assistant-Administratoren erreichbar. Die optionale Seitenleiste führt ebenfalls dorthin. Im Auslieferungszustand ist kein Dashboard-Port für angemeldete Benutzer freigeschaltet, bis eine passende Origin eingetragen wurde. Der Dienst antwortet bereits auf `/health`.

## Erste Einrichtung

1. Unter Konfiguration die interne Core-Adresse `ha_internal` für den Container und die im Tablet erreichbare Adresse `ha_url` für die HA-Anmeldung prüfen. Beide ohne Pfad angeben. Beispiel für die interne Adresse ist `http://homeassistant:8123`.
2. Unter `dashboards` für jede ID einen eigenen Hostnamen mit Protokoll und ggf. Port als `origin` eintragen. Das Beispiel hat die ID `fire`. Für HTTPS etwa `https://panel.example.org` am vorhandenen Reverse-Proxy auf Port 9128 weiterleiten. Host inklusive externem Port und WebSocket-Upgrade beibehalten, Cache deaktivieren. Ausschließlich den Proxy zum Backend zulassen. Keinen Ingress-Port weiterleiten.
3. HTTP erfordert ausdrücklich `allow_http` und ein vertrauenswürdiges lokales Netz. HTTP ermöglicht das Mitlesen von Sitzungen. Keine Internetfreigabe. Eigene Hostnamen unabhängig von HA verwenden, da Cookies nicht nach Ports getrennt werden.
4. App starten bzw. nach Optionsänderungen neu starten. Die mitgelieferte Referenz darf zunächst nur von Administratoren angesehen werden. Im Editor unter **Entitäten & Aktionen** die Beispiel-IDs ersetzen und unter **Zugriffsberechtigungen** Benutzer und gewünschte Rollen wählen. **Speichern** übernimmt Rechte sofort. **Veröffentlichen** schaltet die Dateien frei.
5. Die kopierte URL im Browser öffnen und über HA anmelden. In **Diagnose** Verbindung und Sitzungen prüfen. Beim Abmelden oder Gerätewechsel die Sitzung widerrufen. Standardlaufzeit 90 Tage, konfigurierbar über `session_days`.

## Betrieb

Dashboard-Dateien, die letzten 20 Dateistände und Sitzungen liegen unter /data. Die App in die HA-Sicherung einschließen, Sicherungen verschlüsselt aufbewahren. Vor Updates zusätzlich ZIP exportieren. ZIP enthält Quelltexte, Manifest und Assets. Sitzungen und Versionshistorie sind nur in der App-Sicherung enthalten. Für die Wiederherstellung einzelner Dateien den Versionsreiter verwenden. ZIP-Importe sind zunächst deaktiviert.

Bei 403 die Ingress-Identität, HA-Administratorrolle oder Dashboard-Freigabe prüfen. Bei 404 die ID, Aktivierung und den Host abgleichen. Eine abgelaufene Sitzung durch erneutes Öffnen der Dashboard-URL ersetzen. Bei unterbrochenem Datenstrom Core-Adresse und WebSocket-Upgrade prüfen. Zugangsdaten und OAuth-URLs nie in Fehlerberichte kopieren.
