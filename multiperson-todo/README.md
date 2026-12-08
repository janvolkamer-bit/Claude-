# Multiperson ToDo

Eine gemeinsame ToDo-Liste für mehrere Personen.

- **Am Laptop** läuft bei jeder Person eine kleine lokale App (Python, keine Installation nötig), die sich im Browser öffnet.
- **Am Handy** bearbeitet man die Aufgaben direkt im Google Sheet (Google-Sheets-App).
- **Die Daten** liegen nur an einer Stelle: im Google Sheet. Die Laptop-App gleicht sich alle 20 Sekunden ab.

```
 Laptop Anna ─┐                     ┌─ Handy (Google-Sheets-App)
 Laptop Ben  ─┼─ Apps-Script ── Google Sheet "Aufgaben"
 Laptop Jan  ─┘   (Web-App, mit Schlüssel)
```

## Wie Konflikte behandelt werden

- Jede Aufgabe ist eine Zeile mit fester **ID**. Änderungen an verschiedenen Aufgaben stören sich nie.
- Jede Zeile hat **„Geändert am“** und **„Geändert von“**. Änderungen im Sheet (auch am Handy) stempelt das Skript automatisch.
- Ändern zwei Leute dieselbe Aufgabe, **gewinnt die neuere Änderung** (ganze Zeile).
- **Offline** merkt sich die Laptop-App Änderungen in `data/cache.json` und schickt sie nach, sobald wieder Internet da ist. Die App zeigt oben an, wie viele Änderungen noch ausstehen.
- Gelöscht wird „weich“: die Spalte **Gelöscht** wird angehakt, die Zeile bleibt im Sheet stehen (so geht nichts versehentlich verloren). Am Handy kann man eine Zeile auch ganz löschen.

## 1. Google Sheet einrichten (einmal, eine Person)

1. Neues Google Sheet anlegen, z.B. „Multiperson ToDo“.
2. Im Sheet: **Erweiterungen → Apps Script**. Den Inhalt von [`apps_script/Code.gs`](apps_script/Code.gs) komplett in `Code.gs` einfügen und speichern.
3. Oben in der Funktionsauswahl **`setup`** wählen und **Ausführen**. Zugriff erlauben.
   Danach steht unter **Ausführungsprotokoll** der **geheime Schlüssel**. Kopieren.
4. **Bereitstellen → Neue Bereitstellung → Typ: Web-App**
   - Ausführen als: **Ich**
   - Zugriff: **Jeder** (geschützt durch den geheimen Schlüssel)
   - **Bereitstellen** und die **Web-App-URL** (endet auf `/exec`) kopieren.
5. Das Sheet mit allen Mitspielern teilen (Bearbeiter), damit sie es am Handy öffnen können.

> Wenn du `Code.gs` später änderst: **Bereitstellen → Bereitstellungen verwalten → Bearbeiten → Version: Neu**, sonst läuft die alte Version weiter.

## 2. Laptop-App einrichten (jede Person)

Voraussetzung: Python 3.9 oder neuer (`python3 --version`). Auf dem Mac ist es meist schon da, unter Windows von python.org installieren.

1. Diesen Ordner herunterladen (oder `git clone`).
2. `config.example.json` nach **`config.json`** kopieren und ausfüllen:
   ```json
   {
     "name": "Jan",
     "script_url": "https://script.google.com/macros/s/.../exec",
     "secret": "der Schlüssel aus Schritt 1.3"
   }
   ```
3. Starten:
   - Mac: Doppelklick auf `start.command` (beim ersten Mal ggf. Rechtsklick → Öffnen)
   - Windows: Doppelklick auf `start.bat`
   - oder im Terminal: `python3 todo_app.py`

Der Browser öffnet sich auf `http://127.0.0.1:8765`. Die App ist nur auf diesem Rechner erreichbar.

Ohne `config.json` läuft die App nur lokal (zum Ausprobieren). Änderungen werden dann gesendet, sobald ein Sheet eingetragen ist.

## 3. Am Handy

Google-Sheets-App öffnen, Sheet „Multiperson ToDo“ → Blatt **Aufgaben**.
Neue Aufgabe = neue Zeile mit Titel (ID und Zeitstempel kommen automatisch). Erledigt = Haken setzen.

## Entwicklung

```bash
python3 -m unittest discover tests
```

Dateien:

| Datei | Zweck |
|---|---|
| `todo_app.py` | Lokaler Server, Offline-Puffer, Abgleich mit dem Sheet |
| `static/index.html` | Oberfläche im Browser |
| `apps_script/Code.gs` | Backend im Google Sheet (Web-App + Stempel bei Handy-Änderungen) |
| `tests/test_app.py` | Tests mit einem nachgebauten Sheet |
