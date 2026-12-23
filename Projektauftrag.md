Projektauftrag: Bechara Wallpanel – High-Performance Home Assistant Add-on

1. Zielsetzung

Entwickle ein eigenständiges, produktionsreifes Home-Assistant-Add-on zur zentralen Verwaltung und Bereitstellung individuell entwickelter HTML-Dashboards.

Die absolute Entwicklungsprämisse ist die Minimierung des Ressourcenverbrauchs auf den anzeigenden Client-Geräten. Das primäre Zielgerät ist ein Amazon Fire HD 8 aus dem Jahr 2017 mit Fully Kiosk Browser. Berücksichtige auch das Modell von 2018 mit 1,5 GB RAM, einem MediaTek-Quad-Core-Prozessor und einer nativen Bildschirmauflösung von 1280 × 800 Pixeln.

Das Add-on soll ausdrücklich kein weiteres generisches Dashboard-Framework und keine Alternative zur grafischen Lovelace-Kartenkonfiguration darstellen. Stattdessen sollen vollständig individuell entwickelte, handgeschriebene HTML-Dashboards zentral verwaltet und bereitgestellt werden.

Projektname: Bechara Wallpanel

2. Grundlegende Architektur

Trenne das System konsequent in drei funktionale Bereiche:

1. Administrationsoberfläche zur Verwaltung der Dashboards.
2. Backend zur Authentifizierung, Autorisierung, Datenaufbereitung und Kommunikation mit Home Assistant.
3. Extrem schlanke Client-Oberfläche zur Anzeige der individuellen Dashboards.

Die Ressourcenoptimierung des Clients hat ausdrücklich Vorrang vor der Optimierung des serverseitigen Ressourcenverbrauchs.

Vermeide jede unnötige Abstraktion, Laufzeitkomplexität und zusätzliche Verarbeitung auf den Clients.

Das Add-on muss vollständig innerhalb von Home Assistant OS betrieben werden können. Externe Server, Cloud-Dienste, Datenbanken oder weitere Container dürfen nicht zwingend erforderlich sein.

Prüfe vor der Implementierung die aktuellen offiziellen Home-Assistant-Entwicklerdokumentationen und insbesondere die Schnittstellen für Add-ons beziehungsweise Apps, Ingress, Authentifizierung, Autorisierung sowie REST- und WebSocket-APIs.

3. Technologische Vorgaben

Backend

Bevorzugt:

* Python mit aiohttp als schlankem HTTP- und WebSocket-Server.
* Asynchrone Verarbeitung.
* Möglichst wenige externe Abhängigkeiten.
* Persistente WebSocket-Verbindungen zu Home Assistant.
* SQLite oder eine geeignete dateibasierte Speicherung für Konfigurationen und Sitzungen.
* Serverseitige Datenaufbereitung.
* Serverseitiger Cache für häufig benötigte und aufbereitete Daten.

Prüfe, ob eine Implementierung in Go wesentliche Vorteile bringt. Entscheide begründet, ohne die Wartbarkeit unnötig zu verschlechtern.

Ein zusätzlicher NGINX-Webserver ist nicht erforderlich, sofern das Backend selbst alle benötigten HTTP- und WebSocket-Funktionen zuverlässig bereitstellt.

Dashboard-Frontend

Verbindliche Vorgaben:

* Handgeschriebenes HTML.
* Statisches CSS.
* Vanilla JavaScript.
* Keine Frontend-Frameworks.
* Kein React, Vue, Angular, Svelte oder Lit.
* Kein htmx.
* Kein virtuelles DOM.
* Keine generische Dashboard-Engine.
* Keine dynamische Komponentenbibliothek.
* Keine YAML-zu-HTML-Konvertierung.
* Keine serverseitige Template-Engine zur laufenden Generierung der Dashboard-Struktur.
* Keine externen CDNs.
* Keine externen Webfonts.
* Keine erforderlichen Cloud-Dienste.
* Keine vollständigen Seitenreloads zur Aktualisierung von Zuständen.

Die HTML-Dateien sind unmittelbar und unverändert auszuliefern. Technisch notwendige Sicherheitsmaßnahmen und eine optional eingebundene minimale Kommunikationsbibliothek sind zulässig, dürfen aber keinen generischen Renderer etablieren.

Administrationsoberfläche

Die Administrationsoberfläche ist strikt vom Dashboard-Frontend zu trennen.

Sie darf bei Bedarf umfangreichere Bibliotheken verwenden, sofern diese ausschließlich innerhalb der Administration ausgeliefert werden und keinerlei Auswirkungen auf die Client-Dashboards haben.

4. Verwaltung mehrerer Dashboards

Das Add-on soll beliebig viele unabhängige Dashboards verwalten können.

Jedes Dashboard besitzt:

* Eine eindeutige ID.
* Einen frei konfigurierbaren Namen.
* Einen optionalen Beschreibungstext.
* Eine eigene URL.
* Eine eigene HTML-Datei.
* Eine optionale separate CSS-Datei.
* Eine optionale separate JavaScript-Datei.
* Eigene Bilddateien und weitere lokale Assets.
* Eine individuelle Zugriffs- und Berechtigungskonfiguration.
* Eine individuelle Konfiguration der benötigten Home-Assistant-Entitäten.
* Eine individuelle Konfiguration erlaubter Home-Assistant-Aktionen.
* Optional eine Referenzauflösung und Angaben zur Bildschirmausrichtung.
* Einen Veröffentlichungsstatus.

Beispielhafte Verzeichnisstruktur:

/data/
  dashboards/
    living-room/
      index.html
      style.css
      dashboard.js
      manifest.json
      assets/
    kitchen/
      index.html
      style.css
      dashboard.js
      manifest.json
      assets/
  backups/
  configuration/
  database/

Alle Anzeigen verwenden eine gemeinsame, in der grafischen Verwaltung änderbare Basis-URL. Nach dem Veröffentlichen und Aktivieren ist die Adresse sofort verfügbar. Eine neue ID erfordert keine Konfigurationsdatei, keinen DNS- oder Proxy-Eingriff und keinen Neustart. Zeige den Status bei Entwurf, Deaktivierung und fehlender Basis verständlich an. Übernimm frühere Adressen, Inhalte, Versionen, Rechte und Optionen automatisch.

Beispielhafte Aufrufpfade:

/dashboard/living-room/
/dashboard/kitchen/
/dashboard/bedroom/

Ein Dashboard muss vollständig unabhängig von anderen Dashboards angepasst werden können.

Es darf nicht erforderlich sein, Änderungen am Add-on-Quellcode vorzunehmen oder das Add-on neu zu bauen, um neue Dashboards anzulegen oder bestehende zu bearbeiten.

5. Grafische Administrationsoberfläche

Stelle eine übersichtliche, moderne und funktionale Administrationsoberfläche über Home Assistant Ingress bereit.

Die Administration muss über „Weboberfläche öffnen“ und optional über die Home-Assistant-Seitenleiste erreichbar sein. Verlinke sie zusätzlich aus der Add-on-Konfiguration, soweit die unterstützten Home-Assistant-Mechanismen dies zulassen.

Die Administrationsoberfläche soll folgende Bereiche enthalten.

5.1 Dashboard-Übersicht

* Liste sämtlicher vorhandener Dashboards.
* Dashboard anlegen, bearbeiten, duplizieren und löschen.
* Dashboard aktivieren und deaktivieren.
* Veröffentlichungsstatus anzeigen.
* Vollständige Dashboard-URL nur für aktive Veröffentlichungen kopieren.
* Dashboard-Vorschau öffnen.
* Zeitpunkt der letzten Änderung.
* Anzahl aktiver verbundenen Clients.
* Übersicht des aktuellen Verbindungsstatus.

5.2 Dashboard-Editor

Implementiere einen einfachen grafischen Arbeitsbereich mit:

* Dateiverwaltung.
* HTML-Codeeditor.
* CSS-Codeeditor.
* JavaScript-Codeeditor.
* Syntaxhervorhebung.
* Zeilennummern.
* Automatischer Einrückung.
* Suche und Ersetzung.
* Rückgängig- und Wiederherstellen-Funktion.
* Speichern und Veröffentlichen.
* Live-Vorschau in einem getrennten Vorschaubereich.
* Einstellbarer Vorschauauflösung.
* Voreinstellung für 1280 × 800 Pixel.
* Umschaltung zwischen Hoch- und Querformat.
* Vollbildvorschau.

Der Editor soll sich auf die komfortable Bearbeitung vollständig individuellen HTML-Codes konzentrieren.

Entwickle ausdrücklich keinen komplexen Drag-and-drop-Dashboard-Builder, keinen Lovelace-kompatiblen Karteneditor und keine zusätzliche proprietäre Layoutsprache.

Eine grafische Auswahl von Entitäten und die Möglichkeit, geeignete HTML- oder JavaScript-Codefragmente einzufügen, sind erwünscht. Der individuelle Quellcode bleibt dabei stets die maßgebliche Grundlage des Dashboards.

5.3 Asset-Verwaltung

* Upload lokaler Dateien.
* Verwaltung von Logos, Hintergrundbildern, Icons und sonstigen Assets.
* Vorschau von Bildern.
* Dateigröße und Bildabmessungen anzeigen.
* Dateien umbenennen und löschen.
* Optionale serverseitige Bildoptimierung.
* Konvertierung in geeignete ressourcenschonende Bildformate.
* Skalierung auf die tatsächlich benötigte Darstellungsgröße.
* Erhalt der Originaldateien.
* Unterstützung dashboard-spezifischer und gemeinsam verwendeter Assets.

5.4 Import und Export

* Import vollständiger Dashboard-Verzeichnisse als ZIP-Dateien.
* Export einzelner Dashboards als ZIP-Dateien.
* Export des gesamten Dashboard-Bestands.
* Import einzelner HTML-, CSS- und JavaScript-Dateien.
* Automatische Versionierung vor Überschreiben bestehender Dateien.
* Wiederherstellung früherer Versionen.

Das Import- und Exportformat muss dokumentiert sein.

5.5 Dokumentation je Dashboard

Ergänze im Editor jedes Dashboards einen eigenen Reiter für durchsuchbare Wartungshinweise. Ordne Einträge mit stabiler ID, Status und Schlagwörtern ausschließlich ihrem Dashboard zu. Zeige die gespeicherten Aliase, Entitäts- und Aktions-IDs automatisch als Bezüge. Ermögliche Codex die gezielte Suche und konfliktgeschützte Pflege über die bestehende Ingress-Administration.

Speichere Einträge getrennt von Quelltexten und Veröffentlichungen in der App-Sicherung. Keine Auslieferung an Anzeige, Vorschau oder Dashboard-ZIP. Keine zusätzlichen Prozesse, Abfragen oder Ressourcen für Tablet-Clients.

5.6 Eigene To-dos je Dashboard

Ermögliche berechtigten Nutzern über eine feste URL pro Dashboard und einen optionalen Meldeknopf das Erfassen von Problemen. Das reine Öffnen einer Adresse darf keine Aufgabe anlegen. Lade das Meldeformular nur bei Bedarf. Halte die Liste von HA-Aufgaben und vom Datenstrom der Anzeige getrennt. Nur Administratoren können Aufgaben lesen, priorisieren, bearbeiten und mit dokumentiertem Ergebnis abschließen. Ermögliche die spätere gezielte Bearbeitung durch Codex über Ingress. Meldungen selbst erteilen keine Aufträge.

6. Authentifizierung über Home Assistant

Home Assistant bleibt die zentrale Instanz für die Benutzerverwaltung und Authentifizierung.

Eine zusätzliche Benutzerverwaltung mit eigenen Benutzernamen und Passwörtern ist ausdrücklich nicht erwünscht.

6.1 Administration

Die Administrationsoberfläche wird über Home Assistant Ingress bereitgestellt.

* Authentifizierung durch Home Assistant.
* Administrativer Zugriff ausschließlich für hierzu berechtigte Home-Assistant-Administratoren.
* Kein separates Administrationspasswort.
* Keine ungeschützte administrative Schnittstelle über den öffentlichen Dashboard-Port.

Prüfe anhand der aktuellen Supervisor- und Ingress-Dokumentation, wie die Identität und der Administratorstatus des Benutzers zuverlässig verifiziert werden können.

Vertraue Ingress-Identitätsheadern ausschließlich auf dem dafür vorgesehenen, gegen direkten Client-Zugriff abgesicherten Kommunikationsweg.

6.2 Dashboard-Authentifizierung

Die eigentlichen Dashboards müssen unabhängig vom umfangreichen Home-Assistant-Frontend direkt aufrufbar sein.

Implementiere hierzu den offiziell unterstützten OAuth-2-basierten Home-Assistant-Authentifizierungsprozess.

Beim erstmaligen Aufruf eines geschützten Dashboards:

1. Prüft das Backend, ob bereits eine gültige Sitzung besteht.
2. Wird der Benutzer bei Bedarf zur nativen Home-Assistant-Anmeldeseite weitergeleitet.
3. Erfolgt die Authentifizierung über Home Assistant.
4. Wird der Benutzer zum ursprünglichen Dashboard zurückgeleitet.
5. Werden die erhaltenen Zugangsdaten ausschließlich serverseitig verwaltet.
6. Erhält der Client eine abgesicherte Session-ID.
7. Wird das Dashboard nur ausgeliefert, wenn der authentifizierte Benutzer über die entsprechenden Berechtigungen verfügt.

Die Home-Assistant-Anmeldeseite darf nicht Bestandteil der laufenden Dashboard-Oberfläche sein. Nach erfolgreicher Anmeldung wird ausschließlich das schlanke Dashboard ausgeliefert.

Implementiere, soweit vom aktuellen Home-Assistant-Authentifizierungsverfahren unterstützt:

* Authorization Code Flow.
* PKCE.
* Sicheren OAuth-State.
* Serverseitigen Token-Austausch.
* Automatische Token-Erneuerung.
* Session-Verwaltung.
* Logout.
* Sperren und Widerrufen von Sitzungen.
* Sichere Behandlung abgelaufener oder widerrufener Home-Assistant-Tokens.

Verwende sichere Session-Cookies mit geeigneten HttpOnly-, Secure- und SameSite-Einstellungen.

Home-Assistant-Zugriffstoken und Refresh-Tokens dürfen niemals an das Dashboard-JavaScript ausgeliefert oder in HTML-Dateien, öffentlich erreichbaren Konfigurationen oder im Local Storage des Clients gespeichert werden.

Die Authentifizierung darf nicht bei jedem Seitenaufruf oder jeder Statusänderung erneut erfolgen.

Unterstütze langlebige, administrativ widerrufbare Sitzungen für dauerhaft installierte Wandtablets.

7. Zugriffskontrolle auf Dashboard-Ebene

Integriere in die Administrationsoberfläche für jedes Dashboard einen eigenen Reiter „Zugriffsberechtigungen“.

Dort soll grafisch konfiguriert werden können:

* Welche Home-Assistant-Benutzer Zugriff erhalten.
* Ob alle authentifizierten Home-Assistant-Benutzer Zugriff erhalten.
* Ob ausschließlich ausgewählte Benutzer Zugriff erhalten.
* Ob der Zugriff auf Administratoren beschränkt ist.
* Welche Benutzer das Dashboard ausschließlich betrachten dürfen.
* Welche Benutzer Geräte über das Dashboard steuern dürfen.
* Ob das Dashboard vollständig deaktiviert ist.

Bevorzugt soll die Konfiguration über eine Benutzerliste mit Checkboxen und Berechtigungsoptionen erfolgen.

Verwende intern stabile Home-Assistant-Benutzer-IDs statt bloßer Anzeigenamen.

Die Benutzerliste ist nach Möglichkeit über offiziell unterstützte Home-Assistant-Schnittstellen zu beziehen. Falls eine hierfür notwendige Schnittstelle nicht öffentlich unterstützt wird, implementiere einen sicheren, dokumentierten Alternativweg.

Ein anonym erreichbarer Dashboard-Modus darf optional angeboten werden, muss jedoch standardmäßig deaktiviert und zusätzlich abgesichert sein. Ein solcher Modus darf nicht ohne ausdrückliche Konfiguration Steuerbefehle ermöglichen.

Die Benutzerberechtigungen sind serverseitig durchzusetzen. Das bloße Ausblenden von Elementen im HTML ist keine Zugriffskontrolle.

Jede Änderung der Berechtigungen muss auch bei bereits verbundenen Clients wirksam werden.

8. Entitäts- und Aktionsberechtigungen

Ermögliche eine grafische Konfiguration der Home-Assistant-Entitäten, die einem Dashboard zur Verfügung stehen.

Die Administration soll hierzu eine durchsuchbare Auswahl bieten, beispielsweise nach:

* Entitäts-ID.
* Anzeigename.
* Gerät.
* Raum beziehungsweise Bereich.
* Entitätstyp beziehungsweise Domain.

Für jede Entität soll definiert werden können:

* Darf gelesen werden.
* Darf gesteuert werden.
* Welche Attribute bereitgestellt werden.
* Welche Aktionen zulässig sind.
* Welche Parameter bei Aktionen zulässig sind.
* Unter welchem kurzen Alias die Entität im Dashboard verfügbar ist.

Beispiel:

{
  "alias": "living_temperature",
  "entity": "sensor.wohnzimmer_temperatur",
  "permissions": ["read"],
  "attributes": ["unit_of_measurement"]
}

Ergänze optional benutzerspezifische Einschränkungen innerhalb eines Dashboards.

Die effektive Berechtigung muss sich aus der Schnittmenge der Home-Assistant-Berechtigung, der Dashboard-Berechtigung und der Entitäts- beziehungsweise Aktionsfreigabe ergeben.

Home-Assistant-Aktionen sollen nach Möglichkeit im Kontext des authentifizierten Benutzers ausgeführt werden. Verwende nicht pauschal einen privilegierten Supervisor-Token für sämtliche Client-Aktionen.

Wenn privilegierte technische Schnittstellen zwingend benötigt werden, verwende sie ausschließlich für klar abgegrenzte interne Aufgaben und dokumentiere die Sicherheitsgrenzen.

Verhindere ausdrücklich den Zugriff auf beliebige REST-Endpunkte, beliebige WebSocket-Kommandos oder frei formulierbare Service Calls durch die Dashboard-Clients.

9. Echtzeitkommunikation

Sämtliche Zustandsinformationen müssen ereignisgesteuert und nahezu in Echtzeit aktualisiert werden.

9.1 Kommunikation mit Home Assistant

* Persistente WebSocket-Verbindung zum Home-Assistant-Backend.
* Nutzung offiziell unterstützter Subscription-Mechanismen.
* Möglichst Subscription ausschließlich auf relevante Entitäten.
* Serverseitige Verarbeitung der empfangenen Statusänderungen.
* Automatischer Wiederaufbau unterbrochener Verbindungen.
* Erneute Subscription nach Verbindungsabbruch.
* Konsistente Aktualisierung des serverseitigen Zustands-Caches.

Verbindungen dürfen geteilt werden, sofern hierdurch keine Benutzer- oder Berechtigungsgrenzen verletzt werden.

9.2 Kommunikation mit Dashboard-Clients

Jeder geöffnete Dashboard-Client unterhält grundsätzlich nur eine persistente WebSocket-Verbindung zum Add-on.

Der Client erhält beim Verbindungsaufbau eine kompakte Initialnachricht mit den relevanten und für ihn freigegebenen Zuständen.

Anschließend werden ausschließlich tatsächlich veränderte Werte übertragen.

Beispielhafte Initialisierung:

{
  "t": "init",
  "s": {
    "temp": "21,4 °C",
    "light": 1,
    "window": 0
  }
}

Beispielhafte Zustandsänderung:

{
  "t": "state",
  "s": {
    "temp": "21,5 °C"
  }
}

Beispielhafter Steuerbefehl:

{
  "t": "action",
  "id": "living_light_toggle"
}

Die beispielhafte Protokollstruktur kann verbessert werden, muss aber kompakt, dokumentiert, versionierbar und leichtgewichtig bleiben.

Implementiere:

* Bidirektionale Kommunikation.
* Automatische Wiederverbindung.
* Exponentielles Reconnect-Backoff.
* Initialen State-Snapshot nach Wiederverbindung.
* Zustandskonsistenz.
* Fehlerquittierung bei Steuerbefehlen.
* Erkennung nicht verfügbarer Entitäten.
* Anzeige veralteter Daten bei Verbindungsverlust.
* Session- und Berechtigungsprüfung für WebSocket-Verbindungen.
* Serverseitige Begrenzung übermäßiger Nachrichtenfrequenzen.
* Zusammenfassung extrem schnell aufeinanderfolgender Updates, sofern hierbei keine relevanten Zustandsänderungen verloren gehen.

Ein regelmäßiges Polling von Entitätszuständen durch die Clients ist nicht zulässig.

10. Minimale Dashboard-Kommunikationsbibliothek

Stelle optional eine sehr kleine, gemeinsam verwendbare Vanilla-JavaScript-Datei zur Verfügung, die individuelle HTML-Dashboards einbinden können.

Diese Bibliothek darf ausschließlich grundlegende Aufgaben übernehmen:

* Aufbau der WebSocket-Verbindung.
* Initiale Statussynchronisierung.
* Wiederverbindung.
* Registrierung von Status-Callbacks.
* Versand erlaubter Steuerbefehle.
* Verbindungsstatus.
* Einfachste DOM-Bindings.

Beispiel einer möglichen Schnittstelle:

Wallpanel.subscribe("temp", function(value) {
  document.getElementById("temperature").textContent = value;
});
Wallpanel.action("living_light_toggle");

Optional kann eine deklarative Bindung über native HTML-Attribute angeboten werden:

<span data-state="temp"></span>
<button data-action="living_light_toggle">
  Wohnzimmer
</button>

Die Bibliothek darf daraus keine allgemeine UI-Rendering-Engine entwickeln.

DOM-Elemente sollen beim Initialisieren einmalig registriert beziehungsweise referenziert werden. Bei Statusänderungen dürfen ausschließlich die betroffenen Elemente aktualisiert werden.

Kein vollständiger DOM-Scan bei jeder Nachricht.

Zielgröße der Kommunikationsbibliothek: möglichst unter 10 KB minifiziert, sofern dies ohne Einschränkungen der Robustheit und Sicherheit sinnvoll erreichbar ist.

11. Serverseitige Datenaufbereitung

Verlagere sämtliche sinnvoll auslagerbaren Berechnungen auf das Backend.

Hierzu gehören insbesondere:

* Formatierung von Temperaturen.
* Rundung numerischer Werte.
* Formatierung von Datums- und Zeitangaben.
* Aggregation mehrerer Entitäten.
* Zusammenfassung von Fenster- und Türzuständen.
* Wetterdatenaufbereitung.
* Kalenderdatenaufbereitung.
* Aufbereitung von Medieninformationen.
* Ermittlung relevanter Sonos-Metadaten.
* Authentifizierter Abruf und Skalierung von Albumcovern.
* Aufbereitung historischer Sensorwerte.
* Optionale Generierung statischer Diagrammbilder.
* Zwischenspeicherung wiederkehrend benötigter Ressourcen.
* Filterung nicht benötigter Entitätsattribute.

Ermögliche die Definition einfacher serverseitiger Transformationen innerhalb der Dashboard-Konfiguration.

Verwende dafür deklarative, klar definierte Transformationen. Führe keinen beliebigen Python- oder JavaScript-Code aus nicht vertrauenswürdigen Konfigurationen aus.

Statische Diagramme oder aufbereitete Bilder sollen nur neu generiert werden, wenn sich ihre relevanten Eingangsdaten geändert haben.

12. Maximale Ressourcenoptimierung auf dem Client

Beachte folgende verbindliche Grundsätze:

* Möglichst wenig JavaScript.
* Möglichst geringe DOM-Größe.
* Keine permanenten Hintergrundberechnungen.
* Keine unnötigen Timer.
* Kein sekündliches Aktualisieren von Elementen ohne tatsächlichen Bedarf.
* Keine dauerhaften CSS-Animationen.
* Keine dynamischen Blur- und Glas-Effekte.
* Keine aufwendigen Schatteneffekte.
* Keine unnötigen GPU-Layer.
* Keine vollständigen Reflows bei Änderungen einzelner Zustände.
* Keine hochauflösenden Bildressourcen, wenn sie nur klein dargestellt werden.
* Keine mehrfache Dekodierung gleicher Bilder.
* Keine unnötigen HTTP-Anfragen.
* Keine regelmäßigen vollständigen Daten-Snapshots.
* Keine Bibliotheken zur Datum-, Zahlen- oder Stringformatierung auf dem Client.
* Keine extern nachgeladenen Icon-Bibliotheken.
* Keine unnötigen JavaScript-Polyfills.
* Keine automatischen Dashboard-Neurenderings.
* Kein Client-seitiges Parsing von YAML.

Verwende nach Möglichkeit einfache, ältere Browser unterstützende JavaScript- und CSS-Funktionen.

Prüfe insbesondere die Kompatibilität mit älteren Android-WebViews und Fully Kiosk Browser auf Fire OS.

Definiere eine konkrete und überprüfbare Browser-Kompatibilitätsmatrix.

Bevorzuge eine feste Bildschirmgeometrie für dedizierte Geräte. Berücksichtige dabei den Unterschied zwischen physischer Bildschirmauflösung und tatsächlichem CSS-Viewport.

Die Entscheidung über zusätzliche Medienfunktionen oder visuelle Effekte muss sich an ihrer realen Belastung auf den Zielgeräten orientieren.

13. Webserver und Caching

Implementiere eine performante Auslieferung statischer Dashboard-Dateien.

* Geeignete HTTP-Cache-Header.
* ETag beziehungsweise Last-Modified, sofern sinnvoll.
* GZIP-Komprimierung für Textressourcen, sofern vom Client unterstützt.
* Optional vorkomprimierte statische Dateien.
* Cache-Busting für geänderte Dateien.
* Veröffentlichung neuer Dashboard-Versionen ohne kontinuierliche Seitenreloads.
* Authentifizierte Auslieferung geschützter Dashboard-Dateien und Assets unter Berücksichtigung der Zugriffskontrolle.
* Keine öffentlich erreichbaren Konfigurationsdateien mit sensiblen Informationen.

Dashboard-HTML, CSS und JavaScript sollen nach Möglichkeit statisch ausgeliefert und nicht bei jedem Aufruf neu verarbeitet oder generiert werden.

Berücksichtige die Notwendigkeit, widerrufene Zugriffsberechtigungen trotz Browser-Caching zuverlässig durchzusetzen.

14. Sicherheitsanforderungen

Sicherheit darf nicht zugunsten geringer Client-Ressourcenbelastung vernachlässigt werden.

Implementiere insbesondere:

* Sichere Authentifizierungssitzungen.
* Schutz vor CSRF.
* Prüfung des WebSocket-Origin-Headers.
* Schutz gegen Path Traversal.
* Sichere Datei-Uploads.
* Schutz gegen ZIP-Slip und übergroße Archive.
* Größenlimits für Uploads und Nachrichten.
* Geeignete Content Security Policy unter Berücksichtigung individuell entwickelter Dashboards.
* Schutz gegen unautorisierte Dashboard- und Asset-Zugriffe.
* Serverseitige Entitäts- und Aktionsfreigaben.
* Validierung sämtlicher Client-Eingaben.
* Keine Auslieferung von Zugangstoken.
* Keine sensiblen Daten in Logdateien.
* Keine ungeschützten Administrationsendpunkte.
* Sichere Speicherung persistenter Sitzungsschlüssel.
* Sichere Anbindung an einen vorhandenen Reverse-Proxy.

Behandle individuell hochgeladenen HTML- und JavaScript-Code als potenziell ausführbaren Code. Ausschließlich autorisierte Administratoren dürfen solchen Code veröffentlichen.

Isoliere Administrationsoberfläche, Dashboard-Ausführung und Editor-Vorschau voneinander. Verwende geeignete getrennte Origins, abgesicherte Schnittstellen und sandboxed Vorschauen, sodass Dashboard-Code insbesondere keine administrativen Ingress-Berechtigungen oder fremden Dashboard-Sitzungen übernehmen kann.

Unterschiedliche Pfade sind keine Sicherheitsgrenze. Nur die minimale, vertrauenswürdige Host-Seite hält eine WebSocket-Verbindung. Führe individuell veröffentlichten Code in einem Sandbox-Iframe mit opaker Origin aus. Binde den Nachrichtenkanal an genau diesen Frame und erlaube ausschließlich definierte Aktionen im jeweiligen Benutzerkontext. Trenne OAuth-Vorgänge, Sitzungen und Dateirechte je Dashboard. Schütze auch gleichzeitig geöffnete Anzeigen und neu vergebene IDs vor der Übernahme früherer Rechte. Die Wallpanel-API und das Erscheinungsbild vorhandener Anzeigen bleiben erhalten.

Erlaube in veröffentlichten Dashboards normale HTML-Iframes für lokale und öffentliche HTTPS-Seiten ohne Domainliste oder Zusatzkonfiguration. JavaScript der Zielseite bleibt der vererbten Sandbox mit opaker Origin und den Zielserverregeln unterworfen. Administration und Vorschau bleiben getrennt. Kein Proxy und keine zusätzliche Clientarbeit ohne angeforderten Frame. Prüfe Fremdzugriffe, Datenabrufe, Cookies, Navigation, Touchbedienung und die Rückkehr bei blockierten Inhalten.

Entwickle ein nachvollziehbares Sicherheitsmodell für lokale und über einen Reverse-Proxy erreichbare Installationen.

15. Home-Assistant-Add-on-Integration

Erstelle die vollständige, offiziell unterstützte Repository- und Add-on-Struktur.

Das Repository soll direkt zur Home-Assistant-App- beziehungsweise Add-on-Verwaltung hinzugefügt werden können.

Implementiere:

* Repository-Metadaten.
* Add-on-Konfiguration.
* Dockerfile.
* Architekturunterstützung mindestens für amd64 und aarch64.
* Ingress-Integration.
* Start- und Stop-Verhalten.
* Watchdog beziehungsweise Healthchecks.
* Sichere Standardkonfiguration.
* Persistente Datenhaltung.
* Integration in Home-Assistant-Backups.
* Update- und Migrationsmechanismen.
* Versionierung.
* Installations- und Betriebsdokumentation.

Das Add-on muss mit möglichst wenig zusätzlichen Berechtigungen auskommen.

Keine privilegierte Container-Ausführung, kein Host-Networking und keine unnötigen Host-Dateisystemfreigaben, sofern diese nicht zwingend erforderlich sind.

Die Administrationsoberfläche soll über Ingress bereitgestellt werden. Für die eigentlichen Dashboard-Clients soll ein gesonderter direkter Zugriffskanal konfigurierbar sein, welcher nicht das Home-Assistant-Frontend lädt und dessen Authentifizierung unabhängig geprüft wird.

16. Client-Monitoring und Diagnose

Implementiere einen optionalen Diagnosebereich in der Administration.

Dieser soll anzeigen:

* Verbundene Clients.
* Zugeordnetes Dashboard.
* Authentifizierter Benutzer.
* Sitzungsstatus.
* Browser beziehungsweise User-Agent.
* Zeitpunkt des Verbindungsaufbaus.
* Letzte Aktivität.
* Anzahl übertragener Nachrichten.
* Übertragene Datenmenge.
* Reconnects.
* Fehler bei Steuerbefehlen.
* Verbindungsstatus zu Home Assistant.

Ein optionaler Client-Diagnosemodus darf zusätzliche Performance-Metriken erfassen.

Dieser muss im normalen Dashboard-Betrieb vollständig deaktivierbar sein und darf keine dauerhafte zusätzliche Belastung verursachen.

Keine externe Telemetrie.

17. Performanceziele und Benchmarking

Definiere Client-Performance als zentrales Abnahmekriterium.

Erstelle ein nachvollziehbares Benchmarkverfahren zum Vergleich zwischen:

1. Einem nativen Home-Assistant-Lovelace-Dashboard.
2. Einem vergleichbaren individuell entwickelten Bechara-Wallpanel-Dashboard.

Vergleiche auch die Ausführung der gleichen Anzeige vor und nach Einführung der Sandbox. Erfasse zusätzliche Prozesse und alle Dokumente. Vergleiche bei möglichst identischer Funktionalität und visueller Komplexität:

* RAM-Verbrauch.
* Durchschnittliche CPU-Auslastung.
* CPU-Auslastung im Ruhezustand.
* CPU-Auslastung bei Statusänderungen.
* Initiale Ladezeit.
* Zeit bis zur Bedienbarkeit.
* Reaktionszeit auf Benutzerinteraktionen.
* Verzögerung von Statusänderungen.
* Anzahl der HTTP-Anfragen.
* JavaScript-Transfergröße.
* DOM-Größe.
* Netzwerkverkehr im Dauerbetrieb.
* Stabilität im Dauerbetrieb.
* Speicherentwicklung über mindestens 24 Stunden, sofern entsprechende Testhardware verfügbar ist.

Angestrebte Entwicklungsziele:

* Keine externen Dashboard-Frontend-Frameworks.
* Eine persistente WebSocket-Verbindung pro Client.
* Kein regelmäßiges clientseitiges Entitäts-Polling.
* Keine vollständigen Seitenreloads im normalen Betrieb.
* Möglichst unter 10 KB für die minifizierte Kommunikationsbibliothek.
* Möglichst unter 50 KB für ein typisches Dashboard einschließlich HTML, CSS und JavaScript, exklusive Bildressourcen.
* Minimale CPU-Auslastung im Ruhezustand.
* Keine kontinuierlich steigende RAM-Belegung.
* Wahrnehmbar unmittelbare Zustandsaktualisierung.

Diese Ziele sind als technische Zielwerte zu verstehen. Weise tatsächlich gemessene Ergebnisse aus und erfinde keine Benchmarkdaten.

Falls kein reales Fire HD 8 für Tests verfügbar ist, entwickle geeignete reproduzierbare Testverfahren und kennzeichne simulierte beziehungsweise auf anderer Hardware ermittelte Ergebnisse entsprechend.

18. Referenz-Dashboard

Erstelle zur Demonstration ein eigenständiges handgeschriebenes HTML-Referenz-Dashboard für das Fire HD 8 im Landscape-Modus.

Das Referenz-Dashboard dient zur Erprobung der technischen Infrastruktur und soll austauschbare Beispielentitäten verwenden.

Es soll enthalten:

* Uhrzeit und Datum.
* Wetteranzeige.
* Temperatur- und Luftfeuchtigkeitswerte.
* Fenster- und Türzustände.
* Lichtsteuerung.
* Anwesenheitsstatus.
* Sonos-Mediaplayer mit Albumcover, Titel, Interpret, Wiedergabesteuerung und Lautstärke.
* Verbindungsstatus.

Gestalte es ruhig, hochwertig und funktional.

Berücksichtige:

* Einheitliche Fluchtlinien.
* Konsistente Kartenhöhen und -breiten.
* Feste Rastergeometrie.
* Hohe Lesbarkeit.
* Wenige und dezente Farben.
* Ausreichend große Touch-Bedienelemente.
* Keine unnötigen Animationen oder visuellen Effekte.

Die tatsächlich gewünschte finale Gestaltung, das Bechara-Logo und das Hintergrundbild werden separat bereitgestellt.

Das Referenz-Dashboard darf kein Bestandteil einer fest verdrahteten zentralen Rendering-Engine sein.

19. Qualitätssicherung

Erstelle automatisierte Tests insbesondere für:

* Authentifizierung.
* Token-Erneuerung.
* Sitzungswiderruf.
* Dashboard-Zugriffskontrolle.
* Benutzerberechtigungen.
* Entitätsfreigaben.
* Verweigerung nicht erlaubter Steuerbefehle.
* WebSocket-Authentifizierung.
* Status-Synchronisierung.
* Wiederverbindung.
* Gleichzeitige Nutzung mehrerer Dashboards.
* Isolation unterschiedlicher Benutzer und Dashboards.
* Datei-Uploads.
* Import und Export.
* Konfigurationsmigration.
* Sichere Fehlerbehandlung.
* Wiederherstellung nach Neustart.
* Verhinderung unautorisierter Administrationszugriffe.
* Manipulationsversuche durch direkt formulierte API-Anfragen.
* Zugriff auf nicht freigegebene Entitäten und Assets.

Führe zusätzlich einen vollständigen Sicherheits- und Performance-Review durch.

20. Dokumentation

Erstelle eine vollständige Dokumentation mit:

* Installationsanleitung.
* Architekturübersicht.
* Sicherheitskonzept.
* Beschreibung des Authentifizierungsverfahrens.
* Beschreibung der Benutzer- und Dashboard-Berechtigungen.
* Anleitung zum Erstellen eines eigenen HTML-Dashboards.
* Referenz der JavaScript-Kommunikationsbibliothek.
* Dokumentation des WebSocket-Protokolls.
* Beschreibung der Datenaufbereitung.
* Anleitung zur Konfiguration von Fully Kiosk Browser.
* Kompatibilitätsmatrix.
* Backup- und Wiederherstellungsverfahren.
* Updateverfahren.
* Troubleshooting.
* Benchmarkanleitung.
* Bekannten Einschränkungen.

Dokumentiere die Architekturentscheidungen und begründe insbesondere, warum bestimmte Funktionen serverseitig statt clientseitig umgesetzt werden.

21. Vorgehensweise und Arbeitsauftrag

1. Analysiere zunächst die verfügbaren offiziellen Home-Assistant-Schnittstellen sowie die vorhandene Projekt- und Systemumgebung.
2. Erarbeite eine konkrete technische Architektur einschließlich Sicherheitsmodell und Definition der Vertrauensgrenzen.
3. Identifiziere mögliche Kompatibilitätsprobleme mit älteren Fire-OS-WebViews.
4. Definiere die Repository-Struktur und die internen Schnittstellen.
5. Implementiere das Add-on-End-to-End.
6. Implementiere die Administrationsoberfläche.
7. Implementiere Authentifizierung und Autorisierung vollständig.
8. Implementiere die Dashboard- und Asset-Verwaltung.
9. Implementiere die minimale Kommunikationsbibliothek.
10. Erstelle das handgeschriebene Referenz-Dashboard.
11. Führe sämtliche möglichen Tests durch.
12. Führe Sicherheits- und Performance-Reviews durch.
13. Behebe festgestellte Probleme.
14. Dokumentiere die Installation, Nutzung und Weiterentwicklung.

Arbeite eigenständig und zielorientiert. Vermeide unnötiges Overengineering. Triff technisch sinnvolle Entscheidungen selbst und dokumentiere diese.

Verwende vorhandene Projekte wie LightDash oder HoaryDash höchstens als technische Referenz. Übernimm deren generische Dashboard- oder Rendering-Konzepte ausdrücklich nicht.

Verändere keine produktiv eingesetzten Home-Assistant-Dashboards oder bestehende Netzwerkkonfigurationen ohne vorherige Freigabe. Verwende den noraserver als primäre Arbeitsumgebung. Der macserver darf ausschließlich nach ausdrücklicher Genehmigung verwendet werden.

Liefere keine reine Konzeptstudie und keinen unverknüpften Proof of Concept, sondern ein funktionsfähiges, installierbares und getestetes Home-Assistant-Add-on.

Die wichtigste übergeordnete Anforderung lautet:

Maximale Ressourcenschonung des Dashboard-Clients bei vollständiger individueller Gestaltungsfreiheit, sicherer zentraler Authentifizierung über Home Assistant und nahezu unmittelbarer bidirektionaler Echtzeitkommunikation.
