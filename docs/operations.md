# Betrieb, Import und Wiederherstellung

## Update auf 2.5.0

Vor dem Update die App einschließlich ihres Datenbereichs sichern. Die Migration auf Schema 4 legt die Tabelle für [To-dos](todos.md) automatisch an. Ältere Versionen benötigen die Sicherung aus der Zeit vor dem Update. Nach dem Wechsel Ingress, normalen Dashboard-Login und die beiden Meldelinks prüfen. Eine tatsächliche Meldung nur im vorgesehenen Dashboard und mit passendem Auftrag anlegen.

Meldungen sind in der App-Sicherung enthalten. Ein ZIP enthält sie nicht. Ein Import unter gleicher ID, Deaktivierung und Änderungen am Dashboard erhalten die Liste. Beim Löschen wird sie entfernt. Beim Duplizieren entsteht eine leere Liste.

## Update auf 2.2.0

Vor dem Wechsel eine HA-Sicherung einschließlich Wallpanel erstellen. Beim Start legt die App im selben SQLite-Datenbereich eine separate Tabelle für [Dokumentation pro Dashboard](dashboard-documentation.md) an und hebt die Schemaversion auf 3. Prüfe anschließend bei jeder Anzeige den Reiter **Dokumentation** sowie ihre gespeicherten Bezüge. Frühere App-Versionen benötigen bei einer Rückkehr die Sicherung aus der Zeit vor dem Update.

Dashboard-ZIPs enthalten keine Einträge. Ein Import auf dieselbe ID behält deren vorhandene Dokumentation bei. Löschen entfernt die zugehörigen Einträge. Duplikate beginnen ohne Dokumentation.

## Speicherung und Backup

Die App legt bei der ersten Ausführung /data/wallpanel.sqlite3 mit dem Referenz-Dashboard an. In einer gemeinsamen Transaktion werden Dokumente und deren vorherige Stände gespeichert. Eine Revisionsnummer verhindert das unbemerkte Überschreiben eines neueren Dashboard-Entwurfs. Für gemeinsame Dateien gilt der zuletzt gespeicherte Bestand. Daher nur eine Verwaltung gleichzeitig an gemeinsamen Dateien arbeiten lassen. Pro ID und für den gemeinsamen Ordner bleiben maximal 20 Vorgänger erhalten.

Unter Einstellungen → System → Backups eine Sicherung einschließlich Bechara Wallpanel erstellen. Eine vollständige Sicherung umfasst den Datenbereich der installierten App. Bei Teilsicherungen die App ausdrücklich auswählen und die Sicherung auf einem getrennten Medium aufbewahren. Backup-Schlüssel getrennt sichern. Die Quelldateien einer lokalen App zusätzlich separat sichern. Vor riskanten Änderungen einen ZIP-Export erstellen.

- Einzelnen Stand im Editor über **Versionen** wiederherstellen, Rechte überprüfen und Dateien veröffentlichen. Die vorherige Freigabekonfiguration wird bereits beim Wiederherstellen aktiv.
- Bei versehentlicher Löschung den zuletzt exportierten Bestand importieren. Für eine vorhandene ID überschreibt ein Import den Entwurf und beendet aktive Sitzungen. Nach Prüfung veröffentlichen und aktivieren.
- Bei Verlust der Datenbank über die HA-Wiederherstellung gezielt die App aus der Sicherung wiederherstellen. Das ersetzt deren aktuellen Datenbereich und kann frühere Sitzungen und Berechtigungen zurückbringen. Anschließend Sitzungen, Freigaben, Konfiguration und die Zuordnung der Hostnamen prüfen. Nicht mehr benötigte Sitzungen widerrufen.

## Austauschformat

Einzel- und Gesamtexporte sind normale ZIP-Dateien mit dem zuletzt **gespeicherten Entwurf**. Das Manifest enthält die Benutzer-IDs und Gerätefreigaben. Es gehört nicht in eine öffentlich geteilte Datei. Keine Sitzungen, Passwörter oder HA-Tokens ergänzen. Dateien aus externen Quellen vor dem Öffnen prüfen.

```text
fire/
  manifest.json
  index.html
  style.css
  dashboard.js
  assets/
    logo.webp
kitchen/
  manifest.json
  index.html
shared/
  logo.webp
```

Der Einzelexport lässt den ersten ID-Ordner weg. Auch ein einzelnes Verzeichnis mit passender ID kann als Bestand importiert werden. Der Ordner shared ist immer auf oberster Ebene. Bei abweichenden gleichnamigen gemeinsamen Dateien wird der Import zurückgewiesen. Das Manifest ist UTF-8-JSON mit mindestens id, name, access und users. Ein vollständiges Beispiel steht in [manifest.json](../wallpanel/example/manifest.json). ID und Ordnername müssen übereinstimmen. Zugriff ist admins, selected oder all. users ordnet stabile HA-IDs den Rollen view oder control zu. Weitere Optionen sind description, timezone, width, height, entities und aggregates.

- HTML, CSS und JS in UTF-8 liegen direkt im Dashboard-Verzeichnis. index.html ist Pflicht. Weitere Quellen sind optional.
- Assets unter assets/ oder shared/ dürfen Unterverzeichnisse verwenden. Unterstützt sind PNG, JPEG, GIF, WebP, ICO, AVIF, SVG, WOFF, WOFF2, TTF, MP3, WAV und MP4 mit kleingeschriebener Endung. ASCII-Dateinamen mit Buchstaben, Ziffern, Bindestrich, Unterstrich und Punkten verwenden. Keine versteckten Dateien, absoluten Pfade, Symlinks oder übergeordneten Pfade.
- Höchstens 256 Dateien und 16 MiB Nutzdaten pro Dashboard bzw. gemeinsamem Bestand. Einzeldateien bis 8 MiB, Quelltexte bis 1 MiB. ZIP-Import mit Store oder Deflate, maximal 2.048 Einträge und je 64 MiB komprimiert und entpackt. Größere Sammlungen einzeln exportieren und einlesen. Große Imports benötigen temporär mehr RAM durch JSON und Base64. Extraktion erfolgt ausschließlich im Speicher.
- Der Export übernimmt weder Sitzung noch Versionshistorie, Aktivierung oder App-Optionen. Die öffentliche Dashboard-Adresse wird lokal konfiguriert.

## Wechsel von der lokalen Installation

Der Supervisor führt die lokale App und die GitHub-App als getrennte Installationen mit eigenen Datenbanken. Für die Repository-URL aus der [Installationsanleitung](../README.md#installation-unter-home-assistant-os) lautet die GitHub-ID `7b2c0a54_bechara_wallpanel`.

1. Lokale App mit Home Assistant sichern. Optionen, Port, Freigaben, aktivierte und veröffentlichte Dashboards festhalten. Zusätzlich alle Entwürfe per ZIP sichern und veröffentlichte Dateien mit den Entwürfen vergleichen. Bei Abweichungen beide Stände sichern und separat übernehmen. Während der Übertragung keine weiteren Änderungen vornehmen.
2. GitHub-App installieren und für die Vorbereitung den externen Port der neuen App leeren. Optionen übertragen. Über Ingress Dateien und Freigaben übernehmen, zuvor veröffentlichte Stände veröffentlichen und die Aktivierung abgleichen. Abweichende Entwürfe anschließend nur speichern. Ein frischer Bestand enthält bereits das Beispiel `fire`. Bei einem ZIP-Import die Deaktivierung und den Entzug von Sitzungen beachten.
3. Neue App stoppen und den bisherigen Port eintragen. Autostart und Watchdog der lokalen App ausschalten, lokale App stoppen. GitHub-App mit den bisherigen Starteinstellungen starten. Nur eine der beiden Installationen darf den Dashboard-Port belegen.
4. Über Ingress Freigaben und Dateien kontrollieren. Healthcheck, Anmeldung, Live-Daten und Abmelden an der bisherigen Dashboard-Adresse testen. Für die neue Installation eine eigene HA-Sicherung anlegen. Die lokale Sicherung und ihre Versionshistorie gehören weiterhin zur lokalen App.
5. Um bei Problemen zurückzuwechseln, zuerst neue Änderungen sichern, die GitHub-App samt Autostart und Watchdog deaktivieren und stoppen. Falls die lokale App noch installiert ist, mit dem bisherigen Port und den ursprünglichen Starteinstellungen wieder starten. Nach einer Deinstallation zuerst die gesicherten lokalen Quellen unter `/addons/bechara_wallpanel/` bereitstellen, den Store neu laden und gezielt die lokale App aus der zugehörigen HA-Sicherung wiederherstellen. Die alte Sicherung enthält nur den Stand vor dem Wechsel.

## Update von 1.x auf 2.0

Sichere die App mit Home Assistant. Schließe vor dem Wechsel alle noch geöffneten Dashboard-Seiten von 1.x. Bereits ausgeführter Code lässt sich durch den Server nicht nachträglich isolieren. Bei unklarer Vertrauenslage die Websitedaten der bisherigen Dashboard-Hosts löschen und neu anmelden. Prüfe bei Proxybetrieb die Weiterleitung einschließlich `/frame/` und WebSocket-Subprotokoll. Vertrauliche Pfade aus den Protokollen ausschließen.

Beim ersten Start speichert die App die erste alte Adresse als Basis sowie zusätzliche, an die ursprünglichen IDs gebundene Alias-Adressen in einer eigenen SQLite-Tabelle. Die Supervisor-Liste `dashboards` bleibt für diesen einmaligen Import lesbar. Änderungen danach in Ingress unter **Basis-URL** vornehmen. Bei unzulässigen Adressen bleibt der Direktzugriff gesperrt, die Verwaltung bleibt erreichbar. Neuinstallationen richten dort die Adresse einmalig ein. Eine spätere Speicherung ersetzt die Alias-Adressen und widerruft nicht mehr passende Sitzungen. Alte Cookies gelten nur für die jeweils zugehörige ID und Adresse.

Prüfe nach dem Start die aktiven URLs, öffne sie in neuen Tabs und vergleiche Freigaben, Dateistände und Verbindungen. Bei einer Rückkehr zu 1.x die passende App-Sicherung mit zugehöriger Version verwenden und neuere Änderungen gesondert sichern. Ein ZIP enthält keine Basis-URL.

## Änderungen und Updates

Eine Änderung am HTML-Dashboard benötigt keinen App-Neubau. Der Dateistand wird beim Veröffentlichen als separates Live-Dokument gespeichert. Verbundene Referenzclients zeigen bei geänderten Dateien die Option zum Laden der neuen Version. Durch die URL des Dashboards wird jeweils der aktuelle Stand geholt. Nach regulären Statusmeldungen findet kein Neuladen statt.

Für ein App-Update die Versionsnummer in `wallpanel/config.yaml` erhöhen und `wallpanel/CHANGELOG.md` ergänzen. Nach dem freigegebenen Push auf `main` den Store neu laden und die angebotene Version prüfen. Vor der Aktualisierung die GitHub-App sichern. Das Update über Home Assistant installieren. Status, Watchdog, Anmeldung, Referenzdaten und Diagnose prüfen. Vor dem Start werden Schemaänderungen anhand von SQLite user_version ausgeführt. Version 2 ergänzt den Index der Versionshistorie. Version 3 legt die Dokumentation je Dashboard an. Version 4 ergänzt die To-do-Liste. Eine unbekannte neuere Datenbank wird abgelehnt. Zum Zurückrollen den zugehörigen Quellstand und die dazu passende Sicherung gemeinsam wiederherstellen.

## Fehler eingrenzen

| Symptom | Prüfung |
|---|---|
| Verwaltung verweigert Zugriff | Über **Benutzeroberfläche öffnen** neu aufrufen. Aktives Administratorkonto, Ingress-ID, Erreichbarkeit von Core und Supervisor sowie die verwendete HA-Version prüfen. |
| Dashboard nicht erreichbar | Bei 404 Host mit Port, Aktivierung, veröffentlichte Dateien und korrekte ID prüfen. Der Pfad endet mit einem Schrägstrich. |
| Anmeldung wiederholt sich | Cookie-Speicherung, Uhrzeit, HTTPS, Erreichbarkeit von ha_url und ha_internal prüfen. Einen abgebrochenen Code-Flow über die Dashboard-Adresse neu beginnen. |
| Zugriff nach Anmeldung verweigert | Modus, Benutzer-ID und Sperre in der Diagnose prüfen. Bei einer bewusst entzogenen Berechtigung bleiben auch vorhandene Sitzungen gesperrt. |
| Daten veraltet | Unter Diagnose HA-Verbindung prüfen. Bei Proxybetrieb WebSocket-Upgrade und ausreichend lange Leerlaufzeit konfigurieren. |
| Keine Cover oder Werte | Entitäts-ID, Leserechte, freigegebene Attribute und Verfügbarkeit in HA prüfen. Cover erfordern cover_version und ein geeignetes Bild vom HA-Medienproxy. |
| Speichern abgelehnt | Bei paralleler Bearbeitung eigene Änderungen separat sichern und aktuelle Revision neu öffnen. Dateinamen, Größen, eindeutige Aliase und Parametergrenzen prüfen. |
| Neustart schlägt fehl | App-Protokoll, Basis-URL und separaten HA-Anmeldehost, HTTPS-Vorgaben, Plattenplatz und Schema prüfen. Zugriffstoken und private URLs nicht in Supportausgaben übernehmen. |
