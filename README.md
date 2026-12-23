# Bechara Wallpanel

Home-Assistant-App für individuell geschriebene HTML-Dashboards. Die Administration läuft in Home Assistant. Jedes Tablet öffnet direkt seine eigene Dashboard-URL. Die App bringt einen Editor, eine isolierte Vorschau, einen SQLite-Speicher und das austauschbare Beispiel **Zuhause** für 1280 × 800 mit.

Ab Version 2.1.0 unterstützen alle veröffentlichten Dashboards [externe HTTPS-Seiten per Iframe](docs/client.md#externe-https-seiten). Vor dem Update bestehende Einbettungen prüfen, denn bisher blockierte Seiten können beim nächsten Laden Verbindungen aufbauen. Die [Sandbox und Zielserverregeln](docs/security.md#externe-https-seiten) gelten weiterhin. Der [Startvergleich](docs/iframe-performance.md) misst den Betrieb bei geschlossener Netzwerkkachel.

Ab 2.2.0 hat jedes Dashboard einen eigenen Reiter [Dokumentation](docs/dashboard-documentation.md). Dort finden Administratoren und Codex Hinweise zu Integrationen, Abhängigkeiten und geprüften Lösungen. Vor dem Update wegen des neuen SQLite-Schemas die App sichern.

Ab 2.5.0 können Nutzer über einen [Meldelink für ihr Dashboard](docs/todos.md) Probleme vom Handy oder Tablet aus erfassen. Administratoren und Codex können die Aufgaben später gezielt bearbeiten. Vor dem Update die App einschließlich der Datenbank sichern.

## Installation unter Home Assistant OS

Vorausgesetzt sind Supervisor, eine unterstützte Core-Version mit PKCE, Ingress-Benutzer-ID und gefiltertem `subscribe_entities` sowie amd64 oder aarch64. Getesteter Versionsstand und Grenzen stehen im [Prüfbericht](docs/review.md).

1. [Repository in Home Assistant hinzufügen](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FMephistoJB%2FBechara-wallpanel) oder unter **Einstellungen → Apps → App-Store → ⋮ → Repositories** die URL `https://github.com/MephistoJB/Bechara-wallpanel` eintragen.
2. **Bechara Wallpanel** aus diesem Repository installieren. Der Supervisor baut das Image und lädt dafür das Basisimage und Python-Wheels. Für den laufenden Betrieb genügen Home Assistant und das lokale Netz. Beim Wechsel von einer lokalen Installation zuerst [Daten sichern und übertragen](docs/operations.md#wechsel-von-der-lokalen-installation).
3. [Optionen](wallpanel/DOCS.md) prüfen, **Beim Booten starten** und **Watchdog** einschalten und die App starten. Unter **Benutzeroberfläche öffnen → Dashboards → Basis-URL** die gemeinsame, vom Tablet erreichbare Adresse einmal speichern. Optional die Seitenleiste aktivieren. Keine Ingress-Sitzungsadresse als Lesezeichen verwenden.
4. Eine Anzeige im Editor **veröffentlichen** und bei Bedarf **aktivieren**. **URL kopieren** liefert die vollständige Adresse. Weitere Dashboards benötigen keine neuen App-Optionen, DNS-Einträge, Proxyregeln oder Neustarts.

### Beispiel für den Direktzugriff

Bei ausdrücklich aktiviertem HTTP im vertrauenswürdigen LAN ergibt die Basis `http://homeassistant:9128` für die jeweiligen IDs diese Links.

- `http://homeassistant:9128/dashboard/fire/`
- `http://homeassistant:9128/dashboard/schlafzimmer/`
- `http://homeassistant:9128/dashboard/kueche/`

Für HTTPS beispielsweise `https://panel.example.org` als Basis eintragen. Der vorhandene Proxy muss alle Routen einschließlich `/frame/`, Host mit externem Port und WebSocket-Upgrade samt Subprotokoll erhalten. `ha_internal` bezeichnet Core im App-Netz. Die HA-Anmeldung unter `ha_url` benötigt einen separaten Hostnamen. Interne Dateipfade vertraulich behandeln. Siehe [Sicherheitskonzept](docs/security.md).

**Update von 1.x** – [Sicherung und Migration](docs/operations.md#update-von-1x-auf-20) beachten. Alte Tabs vor dem Update schließen. Die erste konfigurierte Adresse wird automatisch zur Basis. Dateien, Rechte und Versionen bleiben erhalten. Nur die Host-Seite hält die Verbindung. Das Dashboard läuft isoliert und verwendet weiterhin die Wallpanel-API. Der [Performancevergleich](docs/architecture-benchmark.md) zeigt die Kosten der Sandbox.

## Ein Dashboard im eigenen Thread erstellen

Jede Anzeige hat einen eigenen Ordner unter [dashboards/](dashboards/). Für einen neuen Thread genügt der Auftrag „Erstelle nach dashboards/AGENTS.md ein Küchen-Dashboard mit Raumklima und Beleuchtung.“ Die [Dashboard-Anleitung](dashboards/AGENTS.md) enthält den vollständigen Ablauf vom leeren Ordner bis zur geprüften ZIP-Datei. Die [lokale Referenz](dashboards/fire/) verwendet Beispieldaten.

## Benutzung

- [Dashboards erstellen, Berechtigungen vergeben und Assets verwalten](docs/admin.md)
- [HTML-Beispiel, JavaScript-API, Fully Kiosk Browser und Kompatibilität](docs/client.md)
- [Manifest, Transformationen, HA-Aktionen und WebSocket-Protokoll](docs/stream.md)
- [Sicherung, Import, Betrieb und Updates](docs/operations.md)
- [Architektur und Sicherheitsgrenzen](docs/security.md)
- [Benchmarkverfahren](docs/benchmark.md) und [Prüfbericht](docs/review.md)

## Entwicklung

Python 3.13, Node.js, Chrome und uv auf dem Entwicklungsrechner verwenden. Laufzeitabhängigkeiten und Entwicklungshilfen getrennt installieren.

```sh
uv venv --python 3.13
uv pip install -r wallpanel/requirements.txt pytest pytest-asyncio playwright ruff
CHROME=chrome .venv/bin/python -m pytest -q
node --test tests/client.test.cjs
npm install --prefix generated/compat eslint@9 eslint-plugin-compat@6.2.1
node tests/webview.cjs
.venv/bin/ruff check tests tools wallpanel
.venv/bin/python tools/benchmark.py --channel chrome
```

Ohne `CHROME` überspringt pytest den Editor-Browsertest. Der Python-Testserver simuliert nur die HA-Gegenseite. Die Testdatenbank ist flüchtig. CodeMirror ist samt MIT-Lizenz unter `wallpanel/admin/` gebündelt. Die ausgelieferten Dashboards benötigen keine npm-Pakete und keinen JavaScript-Build.

Änderungen an der App in separaten Commits dokumentieren und bei einem Release die Version in `wallpanel/config.yaml` sowie das Changelog aktualisieren. Der [Projektauftrag](Projektauftrag.md) und die [Arbeitsregeln](AGENTS.md) beschreiben die Abnahmekriterien.
