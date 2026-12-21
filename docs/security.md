# Architektur und Sicherheitsprüfung

## Aufteilung

Der Supervisor startet genau einen Prozess mit zwei voneinander getrennten aiohttp-Anwendungen. `server.py` verbindet HTTP, Ingress und WebSockets. `auth.py` kapselt Anmeldung und Sitzungsprüfung. `storage.py` verwaltet die SQLite-Datei in /data und behandelt ZIP-Dateien ausschließlich im Speicher. `stream.py` enthält die geschlossene Menge an Projektionen und Geräteaktionen. Das Beispiel unter `example/` wird bei der Ersteinrichtung kopiert. Danach sind ausschließlich die gespeicherten Dateien maßgeblich.

Python mit aiohttp erlaubt asynchrone Verbindungen, HTTP, WebSockets und Tests mit derselben Bibliothek. SQLite und ZIP sind Teil der Standardbibliothek. Pillow erzeugt verkleinerte Bilder außerhalb der Ereignisschleife. Go könnte den serverseitigen Speicherbedarf und Prozessstart verbessern. Es ändert weder Bytes noch Rechenaufwand des Tablet-Clients. Der zusätzliche Aufwand für Datenbanktreiber, WebSocket- und Bildverarbeitung rechtfertigt hier keinen zweiten Stack. Ein Leistungsvergleich der Backendsprachen wurde nicht gemessen.

## Vertrauensgrenzen

| Kanal | Prüfung | Befugnis |
|---|---|---|
| Ingress auf 8099 | TCP-Gegenstelle exakt 172.30.32.2, vom Supervisor gesetzte Benutzer-ID, aktive Person mit Eigentümerstatus oder Gruppe system-admin | Administration einschließlich Veröffentlichung von ausführbarem Code |
| Dashboard auf 9128 | ausdrücklich zugeordneter Host, HA-Anmeldung, Cookie, aktive Freigabe und bei WebSockets die exakte Origin | Dateien und explizit freigegebene Aliase des jeweiligen Dashboards |
| Editor-Vorschau | statischer Bootstrap in einer Sandbox und zweite Sandbox mit opaker Data-URL, beide nur mit Skripterlaubnis | lokale Kopie und Beispieldaten, keine Ingress-URL im inneren Dokument |
| Supervisor-Proxy | internes SUPERVISOR_TOKEN mit homeassistant_api | Benutzer-, Zustands- und Registry-Abfragen für die Administration |
| Core direkt | Zugriffstoken aus dem OAuth-Prozess des jeweiligen Benutzers | Abonnement, Aktion, Verlauf und Cover im Benutzerkontext |

Der [Ingress-Leitfaden](https://contributors.home-assistant.io/apps/guides/ingress/) beschreibt die Herkunft und das mögliche Fehlen der Identitätsheader. Sichtbarkeit der Seitenleiste allein garantiert keine Administratorrolle. Eine fehlende Identität oder fehlgeschlagene Rollenprüfung verhindert den Zugriff. Der Provider der Benutzerliste ist der von Core implementierte [WebSocket-Befehl config/auth/list](https://github.com/home-assistant/core/blob/dev/homeassistant/components/config/auth.py). Er ist eine versionsabhängige Frontend-Schnittstelle. Bei einer inkompatiblen Änderung bleibt die Administration gesperrt. Die manuelle ID-Eingabe hilft bei einem fehlenden Entitätskatalog, sie umgeht diese Prüfung nicht. Die App reicht weder Credentials noch komplette Registry-Antworten an den Browser weiter.

Der [Supervisor-Proxy](https://contributors.home-assistant.io/apps/guides/communication/) verfügt technisch über weitreichende Rechte. Zugriff ist auf den fest konfigurierten internen WebSocket und die im Code benannten Abfragen beschränkt. Keine freie Proxy-Route, kein Host-Netz, keine Freigaben von Hostverzeichnissen, kein privilegierter Container. Die App benötigt keinen allgemeinen Supervisor-API-Zugriff. Das Admin-Frontend lädt keine externen Skripte. Schreiboperationen erfordern JSON und einen eigenen Request-Header. Der Server erlaubt kein CORS. Dashboard-Code kann weder die Ingress-Oberfläche einbetten noch deren DOM lesen.

## Anmeldung und Widerruf

Die [HA-Authentifizierung](https://contributors.home-assistant.io/core/internals/auth-api/) erfolgt bei Aufruf des Dashboard-Stamms per Authorization Code mit PKCE S256. Der Client-Identifier ist die konfigurierte Origin mit abschließendem Schrägstrich. Der Callback liegt auf derselben Origin unter /callback. State ist einmalig, fünf Minuten gültig, mit einer HttpOnly-Browserkennung gekoppelt und auf 512 offene Anmeldungen begrenzt. Der Server erzeugt die PKCE-Prüfwerte selbst. Er tauscht den Code ohne HTTP-Redirects direkt bei Core, prüft die Benutzeridentität und setzt erst nach der Freigabe eine zufällige Sitzungskennung. Nur der SHA-256-Wert der Kennung wird persistiert. Die Diagnose verwendet eine andere ID.

Das Cookie ist hostgebunden mit HttpOnly und SameSite=Lax. Bei HTTPS kommen Secure und der Präfix __Host- hinzu. Im explizit aktivierten HTTP-Betrieb entfällt dieser Schutz. Die Standardlaufzeit beträgt 90 Tage. Das Backend erneuert den HA-Zugriff kurz vor Ablauf, für aktive Verbindungen mit einer regelmäßigen Sitzungsprüfung ohne Entitätsabfrage. Bei aktivem Socket wird die HA-Identität nach etwa 60 bis 75 Sekunden neu geprüft. Bis dahin kann ein externer Rollenwechsel noch nicht sichtbar sein. HA-Rechte gelten zudem auf der Core-Verbindung. App-interne Änderungen trennen betroffene Verbindungen unmittelbar. Nach erneutem Verbindungsaufbau gilt ausschließlich das neue Manifest.

Ein Dashboard kann über einen gleichursprünglichen POST an `logout` abmelden. Widerruf und Logout entfernen die lokale Sitzung vor dem Widerrufsversuch bei HA. Ist Core währenddessen unerreichbar, die entsprechende Anmeldesitzung zusätzlich im HA-Profil widerrufen. Eine Sperre gilt für eine Sitzung, eine dauerhafte Zugangssperre gehört in das Dashboard-Manifest. Freigaben bereits angesehener Daten lassen sich nicht rückwirkend zurücknehmen. Geschützte Antworten erzwingen eine erneute Berechtigungsprüfung vor jeder ETag-Bestätigung.

## Netzwerk und ausführbarer Inhalt

Jedes Dashboard benötigt einen anderen Hostnamen. Verschiedene Pfade oder Ports genügen für die Isolation von Cookies nicht. Keine gemeinsam beschreibbaren Subdomains oder anderen Dienste auf demselben Hostnamen verwenden. Das Backend ignoriert vom Client gesetzte Forwarding-Header für die Origin-Prüfung. Bei HTTPS den Host unverändert übergeben, TLS am vorhandenen Proxy terminieren und den Backend-Port auf den Proxy beschränken. Keine Zwischenspeicherung oder Protokollierung von Cookies, Callback-Parametern und Ingress-Pfaden. Die URL der HA-Anmeldung und die interne Core-Verbindung müssen vertrauenswürdig sein. Eine HTTP-Installation bleibt auf ein vertrauenswürdiges lokales Netz beschränkt. Netzteilnehmer mit Zugriff auf den Verkehr könnten Anmeldungen und Sitzungen mitlesen oder manipulieren.

Nur geprüften Code veröffentlichen. Die Dashboard-CSP erlaubt lokales und eingebettetes JavaScript und CSS für individuelle Dateien. Ein veröffentlichtes Skript kann alle Daten und Aktionen seines Dashboards im Rahmen der Benutzersitzung verwenden. Die CSP beschränkt Netzverbindungen, Formulare, Worker und Einbettungen. Sie garantiert keinen Schutz vor absichtlich schädlicher Navigation oder Ressourcenerschöpfung. Hochgeladene SVG-Dateien erhalten eine restriktive eigene CSP. Vorschauen haben keine Netzfreigabe, keine Formulare, keine Top-Navigation und keine gleichursprüngliche Skripterlaubnis. Für WebSockets gelten Nachrichten-, Frequenz- und Verbindungslimits sowie ein geschlossenes Aktionsformat. Siehe [Echtzeitprotokoll](stream.md).

## Restrisiken und Wartung

Die SQLite-Datei enthält erneuerbare HA-Tokens im Klartext innerhalb des privaten App-Datenbereichs. Der Prozess setzt umask 0077. Die Host- und Backup-Administratoren gehören zur Vertrauensgrenze. Sicherungen verschlüsselt verwahren. Die App deaktiviert das HTTP-Zugriffsprotokoll und sendet generische Fehler. Betriebssystem, Proxy und Core protokollieren unabhängig davon. Die editorseitige und serverseitige Validierung ersetzt keine Quellcodeprüfung. Benutzer mit Veröffentlichungsrecht müssen vertrauenswürdig sein. Die Tests prüfen die App-Schnittstellen und ihre Trennung, keine externe Sicherheitszertifizierung.
