# Bechara Wallpanel

Home-Assistant-App für individuell geschriebene HTML-Dashboards. Die Administration läuft in Home Assistant. Jedes Tablet öffnet direkt seine eigene Dashboard-URL. Die App bringt einen Editor, eine isolierte Vorschau, einen SQLite-Speicher und das austauschbare Beispiel **Zuhause** für 1280 × 800 mit.

## Installation unter Home Assistant OS

Vorausgesetzt sind Supervisor, eine unterstützte Core-Version mit PKCE, Ingress-Benutzer-ID und gefiltertem `subscribe_entities` sowie amd64 oder aarch64. Getesteter Versionsstand und Grenzen stehen im [Prüfbericht](docs/review.md).

1. Für eine lokale Installation den **Inhalt** von `wallpanel/` vollständig in einen eigenen Ordner `/addons/bechara_wallpanel/` kopieren, etwa über die Samba-Freigabe `addons`. Der Ordner enthält unmittelbar `config.yaml` und `Dockerfile`. Das Projektverzeichnis mit lokalen Entwicklungsdateien bleibt auf dem Entwicklungsrechner.
2. Unter Einstellungen → Apps den Store öffnen und über das Menü neu laden. Unter den lokalen Apps Bechara Wallpanel installieren. Der Supervisor baut das Image und lädt dafür das Basisimage und Python-Wheels. Für den laufenden Betrieb genügen Home Assistant und das lokale Netz.
3. Alternativ unterstützt die Wurzel mit `repository.yaml` den Import als App-Repository, sobald der Quellstand in einem für den Supervisor lesbaren Git-Repository liegt. Ein leeres privates GitHub-Repository reicht dafür nicht.
4. Über **Benutzeroberfläche öffnen** gelangst du nach dem Start in die Verwaltung. Optional die Seitenleiste aktivieren. Der Supervisor stellt diese Verknüpfung über Ingress bereit. Niemals eine URL mit einem Ingress-Sitzungspfad als Lesezeichen speichern.
5. [Optionen](wallpanel/DOCS.md) prüfen, **Beim Booten starten** und **Watchdog** einschalten. Eine neue Dashboard-ID kann ohne Neubau angelegt werden. Eine zusätzliche Host-Zuordnung erfordert das Speichern der App-Optionen und einen App-Neustart.

### Beispiel für einen vorhandenen TLS-Proxy

```yaml
ha_internal: http://homeassistant:8123
ha_url: https://ha.example.org
allow_http: false
session_days: 90
dashboards:
  - id: fire
    origin: https://wohnzimmer.example.org
  - id: kitchen
    origin: https://kueche.example.org
```

Die Adressen sind Beispiele. `ha_internal` ist die Basis von Core im App-Netz, `ha_url` die im Browser erreichbare HA-Anmeldung. Alle Adressen ohne Pfad und ohne Zugangsdaten eintragen. Der Proxy muss den externen Host mit ggf. abweichendem Port erhalten und WebSocket-Upgrade erlauben. Die öffentliche URL lautet dann etwa `https://wohnzimmer.example.org/dashboard/fire/`. Ohne Zuordnung bleibt das Dashboard gesperrt. Details zu HTTP und zum sicheren Proxybetrieb stehen im [Sicherheitskonzept](docs/security.md).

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
.venv/bin/ruff check tests tools wallpanel
.venv/bin/python tools/benchmark.py --channel chrome
```

Ohne `CHROME` überspringt pytest den Editor-Browsertest. Der Python-Testserver simuliert nur die HA-Gegenseite. Die Testdatenbank ist flüchtig. CodeMirror ist samt MIT-Lizenz unter `wallpanel/admin/` gebündelt. Die ausgelieferten Dashboards benötigen keine npm-Pakete und keinen JavaScript-Build.

Änderungen an der App in separaten Commits dokumentieren und bei einem Release die Version in `wallpanel/config.yaml` sowie das Changelog aktualisieren. Der [Projektauftrag](Projektauftrag.md) und die [Arbeitsregeln](AGENTS.md) beschreiben die Abnahmekriterien.
