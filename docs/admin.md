# Bechara Wallpanel verwalten

Öffne in Home Assistant unter Einstellungen → Apps → Bechara Wallpanel die Weboberfläche. Nur aktive HA-Administratoren können die Verwaltung über Ingress öffnen. Auch Ingress prüft bei jedem API-Aufruf die Administratorrolle. In der Kopfzeile steht der Verbindungsstatus der letzten Abfrage.

## Eine Basis-URL für alle Dashboards

Öffne in der Übersicht **Dashboards** den Bereich **Basis-URL**. Bei einer neuen Installation ohne Adresse ist er bereits aufgeklappt. Gib dort die vom Tablet erreichbare Adresse des Dashboard-Servers ein, etwa `https://panel.example.org`. Für ein vertrauenswürdiges lokales Netz ist bei aktiviertem `allow_http` auch `http://homeassistant:9128` möglich. Der Hostname muss sich von dem der Home-Assistant-Anmeldung unterscheiden. Lass Zugangsdaten, Pfad, Suchparameter und Fragment weg.

Mit **Basis-URL speichern** gilt die Adresse sofort für alle Dashboards. So ergeben sich aus einer Basis-URL automatisch etwa `https://panel.example.org/dashboard/fire/` und `https://panel.example.org/dashboard/schlafzimmer/`. Für weitere Anzeigen sind weder App-Optionen noch ein Neustart erforderlich.

Beim Upgrade dient die erste bisherige Adresse als gemeinsame Basis. Weitere frühere Adressen bleiben für ihre ursprüngliche ID gültig. **Erneutes Speichern der Basis-URL entfernt diese Zusatzadressen.** Überprüfe vorher die Startadressen der Tablets. Sitzungen an entfallenen Adressen werden widerrufen. Melde dich auf diesen Geräten über den neuen Link erneut an.

## Vom Entwurf zum Wandtablet

1. Wähle **Neues Dashboard**, gib einen Namen und eine feste ID ein. Beginne mit einem Kleinbuchstaben. Danach sind Kleinbuchstaben, Ziffern und Bindestriche erlaubt, insgesamt maximal 48 Zeichen. Die IDs `catalog` und `shared` sind reserviert. Lege Breite und Höhe des CSS-Viewports fest. Mit **Drehen** wechselst du zwischen Hoch- und Querformat. Die Zeitzone gilt für serverseitige Zeitangaben.
2. Unter **Code** zeigt die Dateiauswahl die Größe jeder Datei. Die Leiste darunter summiert alle HTML-, CSS- und JS-Dateien des aktuellen Entwurfs in unkomprimierten UTF-8-Bytes. Sie reagiert sofort auf Eingaben und Rückgängig. Assets und die separat geladene Bibliothek `/client.js` zählen nicht zum Quelltext. Hier bearbeitest du die Startdatei `index.html`. Daneben kannst du eigene HTML-, CSS- und JavaScript-Dateien anlegen oder importieren. Verwende UTF-8 und höchstens 1 MiB pro Quelldatei. Verlinke CSS und JavaScript relativ, die gemeinsame Kommunikationsbibliothek über `/client.js`. **Einfügen** setzt einen Platzhalter in HTML oder den dazugehörigen Callback in JavaScript. Suche und Ersetzung arbeiten mit exaktem Text in der aktuellen Datei. Rückgängig und Wiederholen gelten bis zum nächsten Laden des Entwurfs. Strg+S oder ⌘S speichert das gesamte Dashboard.
3. Über **Assets** lädst du z. B. Logos hoch. **Pfad kopieren** liefert den relativen Pfad. Nach dem Umbenennen müssen Verweise im Code angepasst werden. Eine WebP-Kopie eines PNG-, JPEG-, GIF- oder WebP-Bilds passt in das gewählte Rechteck. Das Original bleibt erhalten. Bei Animationen wird ein Standbild verwendet. Pro Datei gelten 8 MiB, pro Dashboard insgesamt 16 MiB. **Gemeinsame Assets** besitzen einen eigenen Speicherknopf und Versionsverlauf. Sie werden nach dem Speichern sofort unter `shared/` für alle Dashboards verfügbar. Dort gehören nur Inhalte hin, die jeder Dashboard-Benutzer sehen darf.
4. Öffne **Entitäten & Aktionen**. Suche nach Namen, Gerätebezeichnung, Bereich, Domain oder ID und klicke den Treffer an. Für eine vorhandene Zeile kannst du auch die HA-ID ersetzen und den Alias beibehalten. Prüfe dabei bestehende Attribute und Aktionen. Verwende sprechende, eindeutige Aliase. **Lesen** gibt den Zustand und die gewählten Attribute frei. Für Aktionen aktiviere **Steuern**, wähle den Dienst und klicke **+ Aktion**. Vergib eine eindeutige Aktions-ID und grenze numerische Parameter ein. Unter **Gruppen** fasst du lesbare Aliase serverseitig zusammen. Für Datum und Uhrzeit ist die virtuelle Entität `wallpanel.clock` verfügbar.
5. Lege unter **Zugriffsberechtigungen** fest, ob ausschließlich Administratoren, alle angemeldeten Benutzer oder ausgewählte Benutzer zugelassen sind. In der letzten Variante ist ein expliziter Eintrag je Benutzer erforderlich. **Steuern** erlaubt nur den ausgewählten Personen freigegebene Aktionen im Rahmen ihrer HA-Rechte. In der Administratorvariante bleiben andere Benutzer auch mit Rolleneintrag ausgeschlossen. Falls der Katalog ausfällt, kannst du die stabile 32-stellige Benutzer-ID aus Home Assistant manuell ergänzen.
6. **Speichern** aktualisiert den Dateientwurf. Berechtigungen, Entitäten und Aktionen gelten bereits beim Speichern für den laufenden Betrieb. Prüfe vor Freigaben, welche veröffentlichte Version damit arbeiten kann. **Veröffentlichen** schaltet die Dateien frei. Eine deaktivierte Anzeige bleibt bis zur Aktivierung gesperrt. Nutze dafür **Aktivieren** in der Übersicht oder **Dashboard aktivieren** in den Einstellungen.
7. Sobald das Dashboard veröffentlicht und aktiv ist und die Basis-URL feststeht, erscheint **URL kopieren** in der Übersicht und im Editor. Der Link führt zur zuletzt veröffentlichten Fassung. Wenn der Browser den Zugriff auf die Zwischenablage verweigert, kannst du die vollständige URL aus dem Dialog kopieren.

## To-dos im Dashboard-Editor

Öffne **Bearbeiten → To-dos** oder klicke in der Übersicht auf den Zähler der offenen Aufgaben. Für aktivierte und veröffentlichte Dashboards kannst du den direkten Meldelink und einen Tablet-Link mit Meldeknopf kopieren. Neue Einträge siehst du beim Öffnen oder nach **Aktualisieren**. Die [Anleitung](todos.md) beschreibt Filter, Abschluss, Wiederöffnung und Bearbeitung mit Codex.

## Dokumentation im Dashboard-Editor

Unter **Bearbeiten → Dokumentation** kannst du Probleme und Lösungen pro Dashboard erfassen. Der Reiter zeigt automatisch die gespeicherten Entitäten, Aliase und Aktionen an. Einträge haben eine eigene Speicherfunktion und sind auch bei unveröffentlichten oder deaktivierten Dashboards verfügbar. Die [Anleitung zur Dokumentation](dashboard-documentation.md) beschreibt Suche, Codex-Zugriff, Konflikte und Sicherung.

## Vorschau und Sicherheit

[Externe HTTPS-Frames](client.md#externe-https-seiten) bleiben in der Ingress-Vorschau blockiert. Vor dem Veröffentlichen Ziele, Datenweitergabe und die Bedienung bei blockierter Einbettung separat prüfen.

Die Live-Vorschau rendert die lokale Startdatei nach einer kurzen Schreibpause. Im Reiter **Vorschau** gibt es mehr Platz. Größe und Drehung dort gelten nur für die Vorschau. Die Darstellung wird zum Einpassen skaliert. **Vollbild** nutzt den verfügbaren Ingress-Bereich und, sofern vom Browser erlaubt, den Vollbildmodus.

Die Vorschau führt Dashboard-Code in einer isolierten Sandbox mit Beispieldaten aus. Sie sendet keine Schaltbefehle. Die Kommunikationsbibliothek ist simuliert. Nur die Beispiel-Aliase erhalten Testwerte, andere Aliase liefern null. Statisch eingebundene lokale Quellen, Bilder und einfache CSS-URLs werden eingebettet. Dynamisch konstruierte Ressourcenpfade, Module mit Importen, Netzwerkanfragen und die Anmeldung benötigen einen separaten Test am veröffentlichten Dashboard. Die Vorschau ersetzt keine Prüfung von fremdem JavaScript. Öffne ausschließlich überprüften Code, auch um Endlosschleifen und übermäßige Speichernutzung zu vermeiden.

## Verwaltung und Diagnose

**Duplizieren** legt eine unabhängige Kopie mit neuer ID als Entwurf an. Der ZIP-Export enthält den gespeicherten Stand samt Freigaben und gemeinsamen Dateien. Bewahre ihn vertraulich auf. Ein Import kann vorhandene IDs ersetzen und deaktiviert die betroffenen Dashboards. Prüfe vor Veröffentlichung insbesondere Berechtigungen und Aktionsgrenzen. **Versionen** bietet bis zu 20 frühere Stände. Das Wiederherstellen ersetzt den Entwurf und übernimmt dessen Freigaben sofort. Für einen vollständigen Rückwechsel veröffentliche anschließend die wiederhergestellten Dateien. Exportiere vor dem Löschen eine Kopie.

**Diagnose** zeigt aktuell verbundene Browser, den zugeordneten Benutzer und Dashboard, Aktivität, HA-Verbindung, Nachrichten, Daten, erneute Verbindungen und Fehler. **Aktualisieren** lädt den aktuellen Stand. **Sperren** unterbindet die weitere Sitzungsnutzung bis zur Entsperrung. **Widerrufen** beendet die Sitzung und macht eine erneute Anmeldung erforderlich. Um einer Person den Zugang dauerhaft zu entziehen, passe auch die Zugriffsberechtigungen an.

## Editor-Abhängigkeit

Nur die Ingress-Verwaltung lädt CodeMirror 5.65.20. Der MIT-Lizenztext steht am Anfang von `wallpanel/admin/editor.js`. Die Datei enthält der Reihe nach die Bibliothek, die Modi XML, CSS, JavaScript und HTMLMixed, die Erweiterungen matchbrackets, closebrackets und closetag sowie xml-fold. `editor.css` entspricht `lib/codemirror.css`. Alle Bestandteile werden lokal ausgeliefert.
