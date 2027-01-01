# 3.0.7

- Nach längerer Pause und bei Netzrückkehr erneuert der Host die Verbindung. Hängende Verbindungsversuche erhalten ein Zeitlimit.
- Bis zum erneuten Datenempfang kennzeichnet ein Hinweis möglicherweise veraltete Werte. Befehle werden währenddessen gesperrt.

# 3.0.6

- AirPlay erhält 800 ms Stille vor der Sprache und ein Zeitlimit abhängig von der Audiodauer.
- Optional temporäre Durchsagelautstärke für verifizierte Einzelgeräte mit kontrollierter Rückstellung. Bestehende Grenzen bleiben ohne Aktivierung erhalten.

# 3.0.5

- Bestätigte AirPlay-Empfänger lassen sich pro Dashboard einschränken. Der Prozentwert ist eine Obergrenze für die aktuelle Lautstärke.
- Vor jeder AirPlay-Übergabe muss der Server genau eine zum Empfänger passende Ausgabe bestätigen. Bei fehlender Diagnose, Gruppierung oder pausierter Wiedergabe bleibt die Ausgabe gesperrt.

# 3.0.4

- Intercom im geschützten Verwaltungsbereich mit Freigaben pro Dashboard, Lautstärke, Mehrfachauswahl und Abbruchfrist.
- Einstellbare Sprachanhebung, Diagnose und einzeln bestätigter Testton. Änderungen erreichen verbundene Hosts ohne Neustart.

# 3.0.3

- Leise Sprache wird beim Umwandeln angehoben, laute Spitzen werden begrenzt.
- Kurze Fokuswechsel beim Mikrofon-Dialog erfordern keine erneute Freigabeprüfung. Die Aufnahme benötigt weiterhin einen eigenen Tastendruck.
- Bei bestätigter Sonos-Übergabe richtet sich die Sperrzeit nach der Länge der Durchsage.

# 3.0.2

- Optionaler, zeitlich begrenzter Intercom-Einzeltest mit höchstens 10 % Lautstärke. Die normale Testfrist bleibt unverändert.

# 3.0.1

- Die Installation enthält nur die App und ihre Ersteinrichtung. Gespeicherte Anzeigen bleiben erhalten.

# 3.0.0

- Zusätzliche SQLite-Tabellen. Vor dem Update die App einschließlich Daten sichern und die Wiederherstellung prüfen. Bestehende Dashboards werden nicht automatisch migriert.

# 2.14.0

- Optionale lokale Durchsagen über die HTTPS-Hostseite. Das Mikrofon bleibt außerhalb des isolierten Dashboards. Ohne ausdrücklich konfigurierte Raumfreigaben ist die Funktion deaktiviert.
- Einmalige WebM-Übertragung, begrenzte Konvertierung im Arbeitsspeicher und getrennte Aufträge für zugelassene Mediengeräte. Unklare Gruppen werden gesperrt. Die App enthält jetzt FFmpeg.
- Einrichtung, Einschränkungen und Abnahme siehe [Intercom](DOCS.md#intercom).

# 2.13.0

- Die Aufbereitung „Verfügbarkeit“ liefert einen booleschen Wert über die bestehende Verbindung. Eine noch nie gedrückte Taste kann verfügbar sein, obwohl ihr letzter Betätigungszeitpunkt unbekannt ist. Fehlende und nicht verfügbare Entitäten liefern false.
- Aktionsfreigaben bleiben separat. Die neue Aufbereitung übermittelt keine Attribute und ändert bestehende Zuordnungen nicht.

# 2.12.0

- Eine freigegebene Home-Connect-Ofenaktion kann die Heizart zusammen mit Solltemperatur und Dauer starten. Zielgerät, zulässige Programme und Wertebereiche werden pro Aktion festgelegt. Diese Aktion startet das Gerät unmittelbar.
- Der Server prüft die Heizart gegen die aktuelle Optionsliste und das Manifest. Sekunden und Grad Celsius müssen innerhalb der freigegebenen Grenzen und Schrittweiten liegen. Vorhandene Dashboards erhalten keine neuen Rechte.

# 2.11.0

- Einzelne Home-Assistant-Tasten lassen sich im Manifest mit Lesen, Steuern und der parameterlosen Aktion `press` freigeben. Ein fehlender Zeitpunkt des letzten Tastendrucks ist zulässig. Fehlende und nicht verfügbare Entitäten bleiben gesperrt.
- Auswahllisten unterstützen die erste Wahl bei unbekannter aktueller Auswahl. Die angeforderte Option muss sowohl im Manifest als auch in der aktuellen Optionsliste von Home Assistant stehen.

# 2.10.1

- Medienquellen öffnen bereits besuchte Ordner schneller. Pro Verbindung bleiben höchstens acht Verzeichnisse mit insgesamt 512 Einträgen für maximal 60 Sekunden im Arbeitsspeicher des Add-ons. Erneutes Öffnen verlängert die Frist nicht.
- Wechsel von Raum, Gruppe oder Quellenliste verwerfen die zwischengespeicherten Verzeichnisse. Vor der Wiedergabe wird weiterhin live geprüft. Keine Änderung der Dashboard-Dateien erforderlich.

# 2.10.0

- Zahlen und Auswahllisten über einzeln freigegebene Aktionen bedienen. Grenzen und Optionen werden sowohl im Manifest als auch im aktuellen HA-Zustand geprüft.
- Persistente HA-Mitteilungen über die bestehende Benutzerverbindung empfangen. Das Entfernen einer bestimmten Meldung ist separat freizugeben und wirkt in Home Assistant. Es gibt keine Sammelaktion.
- Optionaler lokaler Speicher für numerischen Anzeigestand je Gerät, Benutzer und Veröffentlichung. Neue Aufbereitung für den Zeitpunkt des letzten Zustandswechsels. Bis zu 384 Entitätszuordnungen.
- Bestehende Dashboards benötigen keine Umstellung. Vor dem Update die App sichern.

# 2.9.0

- Zwei neue Direktabos für Wetterentitäten liefern bis zu sieben Tage und die nächsten 23 Stunden. Unter **Entitäten & Aktionen → Aufbereitung** die benötigte Auswahl aktivieren.
- Die Tagesdetails teilen sich die Aktualisierungen mit der bisherigen Dreitagesansicht. Die Stundenwerte laufen unabhängig davon über dieselbe Benutzerverbindung. Fehlende Prognosen bleiben offen.
- Bestehende Dashboards benötigen keine Umstellung. Vor dem Update die App sichern.

# 2.8.0

- Tagesverbrauch und stündliche Leistungswerte lassen sich jetzt über die Recorder-Statistik von Home Assistant abfragen. Die optionale Zuordnung `energy_history` ist für jedes Dashboard verfügbar.
- Der Client fordert nur die konfigurierte Auswahl über die bestehende Verbindung an. Raumverläufe und Energiestatistik können parallel eintreffen. Lücken bleiben sichtbar.
- Keine neue Datenbank oder zusätzliche Verbindung. Vor dem Update die App sichern.

# 2.7.0

- Langer Druck auf ein Element kann direkt ein To-do anlegen. Unter **Bearbeiten → Einstellungen** je Dashboard aktivieren und die Dauer von 1.500 bis 5.000 ms einstellen. Standard sind 2.000 ms. Bestehende Dashboards bleiben zunächst unverändert.
- Eine goldene Kontur kündigt die Meldung an. Nach dem Speichern erscheint die Aufgabennummer. Die Meldung enthält das Element, zugeordnete Entitäten und ausgewählte Zustände. Die letzten fünf Bedienereignisse und Fehler lassen sich optional ergänzen.
- Die Funktion nutzt die bestehende Verbindung, Anmeldung und To-do-Liste. Keine Datenbankmigration. Vor dem Update die App sichern, nach dem Aktivieren die Anzeige neu laden.

# 2.6.0

- Geschützte Alarmsteuerung für Alarmanlagen der Domain alarm_control_panel. Im Editor lassen sich Zuhause, Abwesend, Nacht, Urlaub und Entschärfen separat freigeben. Die Anlage muss den jeweiligen Modus unterstützen.
- Nur HTTPS und die Rolle Steuern erlauben die Bedienung. Die Host-Seite bestätigt die Aktion und nimmt bei Bedarf einen Zahlen- oder Textcode entgegen. Die Dashboard-Dateien erhalten weder den Code noch die Bestätigungskennung.
- Ohne Freigabe bleibt die bisherige Anzeige erhalten. Keine neuen Netzwerkdienste, zusätzlichen Verbindungen oder Änderungen an der Datenbank. Die App vor dem Update sichern.

# 2.5.0

- Eigene To-dos je Dashboard. Der Meldelink öffnet ein Formular für unterwegs, der optionale Tablet-Link blendet „Problem melden“ ein. Die normale Dashboard-Adresse bleibt unverändert.
- Die Verwaltung zeigt offene Aufgaben, Prioritäten und den Dashboard-Stand zur Meldung. Suche, Status, Lösung, Wiederöffnung und „Für Codex kopieren“ unterstützen die spätere Bearbeitung.
- Die vorhandene Dashboard-Anmeldung reicht zum Melden. Nur Administratoren verwalten die Liste. Die Home-Assistant-To-do-Entitäten bleiben unabhängig.
- Vor dem Update die App sichern. Das neue SQLite-Schema 4 wird automatisch eingerichtet. Für die Rückkehr zu 2.4.0 die vorherige Sicherung verwenden.

# 2.4.0

- Direktabos für alle Dashboards. Im Editor unter **Entitäten & Aktionen** sind für Wetterentitäten die drei Folgetage und für To-do-Listen die ersten zehn offenen Aufgabentitel wählbar.
- Identische Abos teilen sich pro Verbindung eine Quelle. Die App prüft die Leserechte des angemeldeten Benutzers und liefert nur die aufbereiteten Änderungen. Es sind keine zusätzlichen Helfer, WebSockets oder periodischen Abfragen erforderlich.
- Vor der Aktualisierung die App sichern. Bestehende Dashboards benötigen keine neuen Freigaben.

# 2.3.0

- Optionale Mediensteuerung für Sonos und HomePods über die vorhandene Dashboard-Verbindung. Räume, Gruppen und Quellen werden je Dashboard freigegeben. Die Wiedergabe beginnt erst nach ausdrücklicher Auswahl.
- Apple-Music-Suche über Sonos Web Bridge. Mit der Bridge ab v0.2.21 können persönliche Treffer nach der ersten Antwort ergänzt werden. Bei großen Mediatheken ist der Index anfangs unvollständig.
- Temperatur, Feuchte und Heizverlauf für freigegebene Räume auf Anforderung laden. Das Limit für Entitätszuordnungen pro Dashboard steigt von 256 auf 272.
- Vor der Aktualisierung die App sichern. Nach dem Update die geöffnete Dashboard-Seite vollständig neu laden. Vorhandene Anzeigen benötigen keine neuen Freigaben.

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
