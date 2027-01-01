# Bechara Wallpanel

Die Administration unter **Weboberfläche öffnen** ist über Ingress für aktive Home-Assistant-Administratoren erreichbar. Die optionale Seitenleiste führt ebenfalls dorthin. Im Auslieferungszustand ist kein Dashboard-Port für angemeldete Benutzer freigeschaltet, bis eine Basis-URL eingetragen wurde. Der Dienst antwortet bereits auf `/health`.

## Erste Einrichtung

1. Unter Konfiguration die interne Core-Adresse `ha_internal` für den Container und die im Tablet erreichbare Adresse `ha_url` für die HA-Anmeldung prüfen. Beide ohne Pfad angeben. Beispiel für die interne Adresse ist `http://homeassistant:8123`.
2. App starten und unter **Weboberfläche öffnen → Dashboards → Basis-URL** die gemeinsame Adresse ohne Pfad speichern. Beispiel für ein vertrauenswürdiges LAN bei ausdrücklich freigegebenem `allow_http` ist `http://homeassistant:9128`. HTTP ermöglicht das Mitlesen von Sitzungen. Keine Internetfreigabe. Für die HA-Anmeldung einen separaten Hostnamen verwenden.
3. Bei HTTPS die vollständige Basis am vorhandenen Proxy an Port 9128 weiterleiten. Host inklusive externem Port, Upgrade und WebSocket-Subprotokoll erhalten. Nur den Proxy zum Backend zulassen. Keinen Ingress-Port weiterleiten. Cache und Protokollierung von Dateipfaden, Cookies und Anmeldeparametern deaktivieren.
4. Im Editor unter **Entitäten & Aktionen** die Beispiel-IDs ersetzen und unter **Zugriffsberechtigungen** Benutzer und gewünschte Rollen wählen. **Speichern** übernimmt Rechte sofort. **Veröffentlichen** schaltet die Dateien frei. Bei einem deaktivierten Dashboard zusätzlich **Aktivieren** wählen.
5. Mit **URL kopieren** den Link, etwa `http://homeassistant:9128/dashboard/fire/`, öffnen und über HA anmelden. In **Diagnose** Verbindung und Sitzungen prüfen. Beim Gerätewechsel die Sitzung widerrufen. Standardlaufzeit 90 Tage, konfigurierbar über `session_days`.

## Energiestatistiken ab 2.8.0

Bei Bedarf im Manifest unter `energy_history` die Tageswerte `day` und die stündlichen Mittelwerte `plot` konfigurieren. Pro Eintrag einen lesbaren Sensoralias und den Umrechnungsfaktor angeben. Zulässig sind 1, 1000 und 1000000. Beispiel für einen Zähler in kWh und eine Leistung in W ist `"energy_history":{"day":{"heute":["zaehler",1000]},"plot":{"verlauf":["leistung",1]}}`. Der Client ruft `Wallpanel.history('energyDay', seq)` oder `Wallpanel.history('energyPlot', seq)` mit eigener positiver Sequenznummer auf und prüft die passende Antwort mit `Wallpanel.onHistory`. Ein Energiezähler benötigt Änderungsstatistiken, ein Leistungssensor Mittelwerte im Recorder. Bei Lücken Einheit, Zeitfenster, Freigaben und die Statistik in Home Assistant prüfen. Der Server liefert nur heute abgeschlossene Stunden. Die erste Stunde des Tages hat noch keine vollständigen Stundenmittel.

## To-dos per Langdruck ab 2.7.0

Unter **Dashboards → Bearbeiten → Einstellungen → To-dos per Langdruck** aktivieren, speichern und die Anzeige neu laden. Die Funktion ist anfangs ausgeschaltet. Ein kurzer Tipp bedient wie gewohnt das Dashboard. Nach einer Sekunde erscheint eine goldene Kontur. Bis zur eingestellten Auslösedauer lässt sich die Meldung durch Loslassen abbrechen. Ab der Kontur wird auch der normale Klick unterdrückt. Die Dauer ist von 1.500 bis 5.000 ms einstellbar. Nach standardmäßig zwei Sekunden erscheint bei erfolgreicher Speicherung kurz die To-do-Nummer. Bei fehlender Bestätigung erst die Liste prüfen. Es gibt keinen automatischen Neuversand.

Die Anzeige bleibt geöffnet. Das To-do enthält Zeitpunkt, Bereich, Element, gemeldete Position, Ansichtsgröße, verfügbaren Gerätekontext und den Stand des Dashboards. Bei zugeordneten Aliasen ergänzt der Server die lesbaren Entitäten und geeignete Zustände aus dem aktuellen HA-Datenstrom. Die optionale Historie speichert höchstens fünf Bedienereignisse, Antworten oder Fehler im Arbeitsspeicher der Seite. Erst die Meldung übermittelt diese Auswahl. Weder der gewünschte Sollzustand einer Funktion noch die Absicht des Meldenden lassen sich sicher ableiten. Beschreibung und Priorität bei Bedarf im To-do ergänzen.

Die Freigabe erlaubt dem Code des Dashboards, Meldungen zu erstellen. Deshalb nur bei geprüften Dashboards aktivieren. Eingabefelder, Schieberegler und eingebettete Fremdseiten sind ausgenommen. Eigene Gerätesteuerungen erst bei Klick auslösen. Bei Aktionen direkt beim Aufsetzen des Fingers kann der Langdruck eine bereits erfolgte Aktion nicht rückgängig machen.

## Probleme melden ab 2.5.0

Unter **Dashboards → Bearbeiten → To-dos** den **Meldelink** für das Handy oder den **Tablet-Link** für die Anzeige mit zusätzlichem Meldeknopf kopieren. Für die normale Anzeige bleibt die Adresse gleich. Auf dem Handy müssen Dashboard und Home Assistant erreichbar sein. Die App richtet keinen Fernzugriff ein.

Für eine Meldung genügt nach der Dashboard-Anmeldung ein Titel. Bereich, Priorität und Details sind optional. Erst **Meldung senden** legt die Aufgabe an. Keine Geheimnisse eintragen. Nur Administratoren sehen die Liste. Die Übersicht zeigt die Anzahl der unerledigten Aufgaben. Beim Abschließen Lösung und Test dokumentieren.

Vor dem Wechsel auf Datenbankschema 4 eine App-Sicherung erstellen. Sie enthält auch die To-dos. Dashboard-ZIPs lassen die To-dos aus. Beim Löschen eines Dashboards werden seine Meldungen entfernt.

## Direktabos ab 2.4.0

Unter **Entitäten & Aktionen** die gewünschte Quelle hinzufügen, einen eigenen Alias vergeben und unter **Aufbereitung** das passende Direktabo wählen. Nur **Lesen** aktivieren und Attribute leer lassen. Im Dashboard wie gewohnt mit `Wallpanel.subscribe(alias, callback)` empfangen. Das erste Ergebnis und ein nicht verfügbares Abo können `null` sein.

- **Direktabo · 3 Folgetage** für `weather.*` liefert `day1` bis `day3`. Jedes Feld enthält Wochentag und Datum, HA-Zustand, Höchst- und Tiefsttemperatur, getrennt durch `|`. Die Werte sind ganze Grad in der Einheit der Wetterentität. Für das aktuelle Wetter dieselbe Entität mit eigenem Alias und normalen Attributen hinzufügen.
- **Direktabo · Bis zu 7 Tage** ab 2.9.0 liefert in `forecast` die verfügbaren Tageswerte ab heute. Maßgeblich ist die Zeitzone des Dashboards. Die Dreitagesansicht und die Tagesdetails teilen sich ein einziges Tagesabo.
- **Direktabo · Bis zu 23 kommende Stunden** ab 2.9.0 liefert in `forecast` die verfügbaren Stunden nach dem aktuellen Zeitpunkt. Die aktuelle Messung kommt weiter über den normalen Zustand der Wetterentität.
- **Direktabo · Offene Aufgaben** für `todo.*` liefert in `items` bis zu zehn offene Aufgabentitel der Liste. Nur Listen auswählen, deren Titel für alle vorgesehenen Benutzer sichtbar sein sollen. Texte mit `textContent` ausgeben.

Für die Wetterdetails enthält jeder Eintrag in `forecast` einen UTC-Zeitpunkt `datetime` und die von Home Assistant gelieferten Wetterfelder. Die Einheiten über den Alias des aktuellen Zustands mitlesen. `precipitation_probability` ist die Wahrscheinlichkeit in Prozent, `precipitation` die Menge in der Einheit `precipitation_unit`. Felder können fehlen. Der Wert 0 bleibt erhalten.

Die Quelle muss das Abo in Home Assistant unterstützen. Die App verwendet die vorhandene Benutzerverbindung. Für ein weiteres Dashboard müssen die Quellen dort separat freigegeben werden.

## Dokumentation je Dashboard

Ab 2.2.0 unter **Dashboards → Bearbeiten → Dokumentation** pro Thema einen Eintrag anlegen. Ein Dashboard zuerst speichern. Unter **Dashboard-Bezüge** stehen die gespeicherten Aliase, Entitäten und Aktionen. Ein Alias als Schlagwort macht den Eintrag auch über die zugehörige Entitäts-ID auffindbar. Codex kann Einträge im Rahmen einer Wartung über Ingress pflegen. Die App führt keine KI im Hintergrund aus.

Nur Administratoren sehen die Einträge. Keine Geheimnisse eintragen. Das Speichern eines Eintrags ändert weder den Entwurf noch die laufende Anzeige. Die App-Sicherung enthält die Dokumentation, ein Dashboard-ZIP lässt sie aus. Beim Löschen des Dashboards wird seine Dokumentation gelöscht. Vor dem Update auf das neue Datenbankschema 3 eine App-Sicherung erstellen.

## Wechsel von 1.x

Vor dem Update die App sichern und alte Dashboard-Tabs schließen. Die erste bisherige Adresse wird automatisch zur Basis. Weitere frühere Adressen bleiben für ihre ursprüngliche ID bis zum nächsten Speichern der Basis-URL erhalten. Das Optionsfeld `dashboards` dient nur der einmaligen Übernahme. Neue Anzeigen werden direkt in der Verwaltung angelegt. Nach dem Update die normalen Dashboard-Links neu öffnen. Interne Frame-Adressen sind vertraulich und ungeeignet als Lesezeichen.

## Externe HTTPS-Seiten ab 2.1.0

Veröffentlichte Dashboards akzeptieren normale HTML-Iframes mit HTTPS-Ziel ohne App-Option. Prüfe vor dem Update auch alte Dashboard-Dateien auf bisher blockierte Einbettungen. Die App überschreibt keine gespeicherten Dateien. Eine eigene Sperre in älterem Dashboard-JavaScript bleibt wirksam.

Für Tablets den Frame erst beim Öffnen erzeugen und beim Verlassen entfernen. Verwende vertrauenswürdige Ziele, `referrerpolicy="no-referrer"` und `sandbox="allow-scripts"`. Keine Zugangsdaten oder Zustände in URLs. Die Zielseite kann Verbindungen ins Netz aufbauen. Die geerbte Sandbox kann Cookies, Anmeldung und Datenabrufe verhindern. Die Editor-Vorschau lädt keine solchen Seiten. Das Fully JavaScript Interface deaktivieren.

## Betrieb

Dashboard-Dateien, die letzten 20 Dateistände und Sitzungen liegen unter /data. Die App in die HA-Sicherung einschließen, Sicherungen verschlüsselt aufbewahren. Vor Updates zusätzlich ZIP exportieren. ZIP enthält Quelltexte, Manifest und Assets. Sitzungen und Versionshistorie sind nur in der App-Sicherung enthalten. Für die Wiederherstellung einzelner Dateien den Versionsreiter verwenden. ZIP-Importe sind zunächst deaktiviert.

Bei 403 die Ingress-Identität, HA-Administratorrolle oder Dashboard-Freigabe prüfen. Bei 404 die ID, Aktivierung und den Host abgleichen. Eine abgelaufene Sitzung durch erneutes Öffnen der Dashboard-URL ersetzen. Bei unterbrochenem Datenstrom Core-Adresse und WebSocket-Upgrade prüfen. Zugangsdaten und OAuth-URLs nie in Fehlerberichte kopieren.

## Alarmanlagen ab 2.6.0

In **Entitäten & Aktionen** eine Entität der Domain `alarm_control_panel` wählen. **Steuern** aktivieren und jeden gewünschten Modus einzeln freigeben. Nur nach Prüfung der tatsächlichen Codepflicht der Anlage die Option **Entschärfen mit Code** wählen. Zusätzlich benötigt der Benutzer die Rolle **Steuern** und die nötigen Home-Assistant-Rechte.

Das Dashboard muss die Alarm-API verwenden. Die sichere Host-Seite öffnet den Bestätigungsdialog nur über HTTPS. Bei HTTP bleibt die Anlage eine Anzeige. Keine Codes in Dashboard-Dateien, Entitätsattributen oder der Konfiguration hinterlegen. Die Anlage prüft den eingegebenen Code. Nach einem unklaren Ergebnis den tatsächlichen Anlagenstatus prüfen. Keine automatische Wiederholung.

## Intercom

Die isolierte Anzeige wählt Ziele. Nur der vertrauenswürdige HTTPS-Host darf nach Bedienung der Mikrofontaste aufnehmen. Ohne Freigaben bleibt der Versand gesperrt.

1. Vor Änderungen App und Daten sichern. Unter `intercom_url` die lokale HTTP-Basis mit privater IPv4 und Port 9128 ohne abschließenden Schrägstrich eintragen. Der Audioabruf ist für ein vertrauenswürdiges LAN vorgesehen.
2. Unter `intercom_rooms` jedes Ziel an Dashboard, Benutzer, Raum, Player und Abrufadresse binden. Leserecht und Attribut `group_members` im Manifest prüfen. Gruppen und Zielgeräte vor jedem Test kontrollieren.
3. Standardtests gelten ab App-Start höchstens 15 Minuten. Für einen längeren Einzeltest darf genau ein Eintrag in `intercom_rooms` stehen. Dort `extended_trial: true`, `verified: false`, höchstens 10 % Lautstärke und `test_until` als Unix-Zeit in Sekunden setzen (maximal 14 Stunden im Voraus). Die App neu starten und das Dashboard neu laden. Der Endzeitpunkt bleibt auch bei Neustarts fest. Nach Ablauf verweigert der Server weitere Durchsagen, selbst bei noch sichtbarer Taste. Die separate Mikrofonberechtigung des Browsers bleibt davon unberührt.
4. Nur mit ausdrücklicher Freigabe ein einzelnes Ziel vor Ort mit niedriger Lautstärke und befristetem `test_until` prüfen. `verified` erst nach erfolgreicher Abnahme aktivieren. Keine Aufnahmen oder privaten Zuordnungen in den Projektdateien speichern.


### Durchsagen ab 3.0.3

Der erste Druck nach Neuladen prüft nur das Mikrofon. Nach der Freigabe erneut gedrückt halten. Ein echter Fokusverlust während der Aufnahme verwirft diese weiterhin. Der Server hebt leise Passagen um bis zu rund 8 dB an und begrenzt Spitzen. Die Lautstärke der Durchsage ist pro Ziel einstellbar. Für mehrere freigegebene Ziele werden getrennte Aufträge parallel versendet. Es gibt keine Änderung der Lautsprechergruppen und keine Garantie für synchrone Wiedergabe. Bei bestätigter Sonos-Übergabe bleibt das Ziel für die Dauer der Aufnahme plus eine Sekunde reserviert, sonst vorsichtshalber bis zum Ende der 32 Sekunden Abruffrist.

### Intercom verwalten ab 3.0.4

Nach dem Update bereits geöffnete Anzeigen einmal neu laden. Unter Intercom die bestätigten Sonos-Ziele pro Dashboard auswählen und die Durchsagelautstärke (1–30 %) einstellen. Mehrfachauswahl und Abbruchfrist (1–5 Sekunden) gelten für alle Anzeigen. Unter Sprachqualität lässt sich die automatische Anhebung deaktivieren oder zwischen 1 und 12 dB einstellen. Standard sind 8 dB. Hochpass und Spitzenbegrenzung bleiben aktiv.

„Änderungen übernehmen“ speichert in der App-Datenbank. Verbundene Hosts erhalten die Einstellungen über die bestehende Verbindung, getrennte beim Wiederverbinden. Offene Aufnahmen können verworfen werden. Bereits gestartete Wiedergabe lässt sich damit nicht zurückrufen. Bei konkurrierenden Änderungen neu laden und die Auswahl erneut prüfen. Neue Geräte und Benutzer erfordern weiterhin die geprüfte Grundkonfiguration der App. Nach deren Änderung die Auswahl erneut prüfen.

Diagnose bei Bedarf aktualisieren. Die letzten 40 Übergabeergebnisse liegen ohne Audio im Arbeitsspeicher. Ein bestätigter Testton spielt einen kurzen Ton auf genau einem freigegebenen Gerät. Ein erfolgreicher Abruf bestätigt keine hörbare Wiedergabe. Bei unbekanntem Gruppenstatus, Stummschaltung oder Gruppierung bleibt der Versand gesperrt.

### AirPlay ab 3.0.5

Die Option `apple_tv` benötigt eine separate, vertrauenswürdige Auskunft über das tatsächliche Ausgabeziel. Die App fragt nur beim Prüfen und Senden über den Supervisor den administrativen WebSocket-Befehl `wallpanel_airplay_probe/inspect` mit der freigegebenen `entity_id` ab. Erwartet werden `status=single`, `count=1`, `airplay_id_available=true` und `airplay_match=true`. Der Dienst ist optional und wird nicht mitinstalliert. Ohne Bestätigung bleiben AirPlay-Ziele gesperrt. Widersprechende Gruppeninformationen haben Vorrang.

Vor der Freigabe den tatsächlichen Audioabruf, die Trennung von anderen Räumen und die hörbare Wiedergabe einzeln prüfen. AirPlay kann das Audio über den Home-Assistant-Host abrufen. Nur die bestätigte Abrufadresse eintragen. Standardmäßig bleiben Lautstärke und Gruppen unangetastet. Nur ruhende Geräte mit bekannter positiver Lautstärke bis zur eingestellten Grenze sind zulässig. Die Diagnose ist eine Momentaufnahme. Die App prüft erneut vor der Übergabe. Gruppenänderungen nach der Übergabe kann die App nicht verhindern.

### Temporäre AirPlay-Lautstärke ab 3.0.6

Für bestätigte Einzelgeräte mit `platform: apple_tv` und `verified: true` kann pro Zuordnung `temporary_volume: true` gesetzt werden. Für dasselbe Gerät überall gleich setzen. Damit wird der Prozentwert (1 bis 30) zur Durchsagelautstärke. Die App merkt sich die bisherige positive Lautstärke, setzt den Zielwert und prüft ihn vor der Wiedergabe. Bei unbekannter Lautstärke, Stummschaltung, Gruppen oder laufender Musik erfolgt keine Durchsage. Die bisherigen Obergrenzen gelten bei weggelassener Option weiterhin.

Die WAV-Datei erhält 800 ms Stille. Der Dienstaufruf hat 18 Sekunden zusätzlich zur gesamten Audiodauer Zeit. Kein erneuter Versand bei Zeitüberschreitung. Nach Abruf wartet die App mindestens die Audiodauer plus zwei Sekunden und prüft den Ruhezustand und die Einzelausgabe vor dem Rückstellen. Bei manueller Änderung, fehlender Bestätigung oder Verbindungsverlust kann die Rückstellung ausbleiben. Dann den aktuellen Wert am Gerät prüfen. Während einer Durchsage die App nicht neu starten. Ein gemeldeter Abruf ist kein akustischer Nachweis.

### Wiederverbindung ab 3.0.7

Die Hostseite nach dem Update einmal vollständig neu laden. Nach mindestens 45 Sekunden im Hintergrund oder ohne Fensterfokus erneuert der Host beim Zurückkehren die Verbindung. Ein Online-Ereignis löst ebenfalls einen Neuaufbau aus. Die Seite trennt den alten Kanal zuvor und wiederholt keine Befehle. Bleibt beim Aufbau eine erste Antwort 25 Sekunden aus, greift der gestaffelte Wiederverbindungsversuch. Meldet der Server einen Ausfall von Home Assistant, übernimmt er dessen Wiederverbindung.

Der Hinweis auf veraltete Werte bleibt bis zum ersten vollständigen Datenstand sichtbar. Vorhersagen können anschließend separat eintreffen. Bei geänderten Berechtigungen oder einer neuen Veröffentlichung bleibt die manuelle Anmeldung bzw. Aktualisierung erforderlich. Fehlen alle Browserereignisse und bleibt ein defekter Kanal scheinbar offen, kann die Anzeige weiterhin veralten. In diesem Fall die Verbindung in der Verwaltung kontrollieren und die Seite neu laden.
