# Bechara Wallpanel

Die Administration unter **Weboberfläche öffnen** ist über Ingress für aktive Home-Assistant-Administratoren erreichbar. Die optionale Seitenleiste führt ebenfalls dorthin. Im Auslieferungszustand ist kein Dashboard-Port für angemeldete Benutzer freigeschaltet, bis eine Basis-URL eingetragen wurde. Der Dienst antwortet bereits auf `/health`.

## Erste Einrichtung

1. Unter Konfiguration die interne Core-Adresse `ha_internal` für den Container und die im Tablet erreichbare Adresse `ha_url` für die HA-Anmeldung prüfen. Beide ohne Pfad angeben. Beispiel für die interne Adresse ist `http://homeassistant:8123`.
2. App starten und unter **Weboberfläche öffnen → Dashboards → Basis-URL** die gemeinsame Adresse ohne Pfad speichern. Beispiel für ein vertrauenswürdiges LAN bei ausdrücklich freigegebenem `allow_http` ist `http://homeassistant:9128`. HTTP ermöglicht das Mitlesen von Sitzungen. Keine Internetfreigabe. Für die HA-Anmeldung einen separaten Hostnamen verwenden.
3. Bei HTTPS die vollständige Basis am vorhandenen Proxy an Port 9128 weiterleiten. Host inklusive externem Port, Upgrade und WebSocket-Subprotokoll erhalten. Nur den Proxy zum Backend zulassen. Keinen Ingress-Port weiterleiten. Cache und Protokollierung von Dateipfaden, Cookies und Anmeldeparametern deaktivieren.
4. Im Editor unter **Entitäten & Aktionen** die Beispiel-IDs ersetzen und unter **Zugriffsberechtigungen** Benutzer und gewünschte Rollen wählen. **Speichern** übernimmt Rechte sofort. **Veröffentlichen** schaltet die Dateien frei. Bei einem deaktivierten Dashboard zusätzlich **Aktivieren** wählen.
5. Mit **URL kopieren** den Link, etwa `http://homeassistant:9128/dashboard/fire/`, öffnen und über HA anmelden. In **Diagnose** Verbindung und Sitzungen prüfen. Beim Gerätewechsel die Sitzung widerrufen. Standardlaufzeit 90 Tage, konfigurierbar über `session_days`.

## Wechsel von 1.x

Vor dem Update die App sichern und alte Dashboard-Tabs schließen. Die erste bisherige Adresse wird automatisch zur Basis. Weitere frühere Adressen bleiben für ihre ursprüngliche ID bis zum nächsten Speichern der Basis-URL erhalten. Das Optionsfeld `dashboards` dient nur der einmaligen Übernahme. Neue Anzeigen werden direkt in der Verwaltung angelegt. Nach dem Update die normalen Dashboard-Links neu öffnen. Interne Frame-Adressen sind vertraulich und ungeeignet als Lesezeichen.

## Externe HTTPS-Seiten ab 2.1.0

Veröffentlichte Dashboards akzeptieren normale HTML-Iframes mit HTTPS-Ziel ohne App-Option. Prüfe vor dem Update auch alte Dashboard-Dateien auf bisher blockierte Einbettungen. Die App überschreibt keine gespeicherten Dateien. Eine eigene Sperre in älterem Dashboard-JavaScript bleibt wirksam.

Für Tablets den Frame erst beim Öffnen erzeugen und beim Verlassen entfernen. Verwende vertrauenswürdige Ziele, `referrerpolicy="no-referrer"` und `sandbox="allow-scripts"`. Keine Zugangsdaten oder Zustände in URLs. Die Zielseite kann Verbindungen ins Netz aufbauen. Die geerbte Sandbox kann Cookies, Anmeldung und Datenabrufe verhindern. Die Editor-Vorschau lädt keine solchen Seiten. Das Fully JavaScript Interface deaktivieren.

## Betrieb

Dashboard-Dateien, die letzten 20 Dateistände und Sitzungen liegen unter /data. Die App in die HA-Sicherung einschließen, Sicherungen verschlüsselt aufbewahren. Vor Updates zusätzlich ZIP exportieren. ZIP enthält Quelltexte, Manifest und Assets. Sitzungen und Versionshistorie sind nur in der App-Sicherung enthalten. Für die Wiederherstellung einzelner Dateien den Versionsreiter verwenden. ZIP-Importe sind zunächst deaktiviert.

Bei 403 die Ingress-Identität, HA-Administratorrolle oder Dashboard-Freigabe prüfen. Bei 404 die ID, Aktivierung und den Host abgleichen. Eine abgelaufene Sitzung durch erneutes Öffnen der Dashboard-URL ersetzen. Bei unterbrochenem Datenstrom Core-Adresse und WebSocket-Upgrade prüfen. Zugangsdaten und OAuth-URLs nie in Fehlerberichte kopieren.
