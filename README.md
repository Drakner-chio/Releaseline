# Releaseline

Eine Seite für alle WoW-Addons eines GitHub-Kontos: Wo steht jedes Addon auf GitHub und auf
CurseForge, was ist noch nicht released, welche Nummer kommt als Nächstes – und ein Knopf,
der den Release-Workflow des Addons startet. Einmal am Tag prüft sie außerdem die Addons, von
denen deine Addons abhängen, und lässt deren Tests laufen.

Läuft als Docker-Container, gedacht für Unraid.

## Was sie zeigt

Jedes Repository des Kontos mit einer `.toc`, in der `X-Curse-Project-ID` steht, taucht
automatisch auf. Pro Addon:

- **GitHub-Release, CurseForge-Datei, Changelog-Version** nebeneinander
- **Noch nicht released:** Commits seit dem letzten Tag, die Addon-Dateien ändern
  (was `.pkgmeta` unter `ignore` hat, `docs`, `.github` usw. zählt nicht)
- **Vertippte Nummern:** ein neueres Release mit kleinerer Nummer (z. B. 0.4.2 nach 1.11.0)
- **Fehlt auf CurseForge:** auf GitHub released, auf CurseForge nach 30 Minuten nicht sichtbar
  (in Prüfung oder abgelehnt)
- **Changelog:** kein Eintrag für neuen Code, kein Abschnitt für die letzte Version,
  Changelog weiter als das letzte Release
- **Fehlgeschlagene Release-Läufe**
- **Vorschlag für die nächste Nummer** (aus dem Changelog, sonst +1)

## Release per Knopf

Startet den `release.yml`-Workflow des Addons mit der eingegebenen Version, genau wie
*Actions → Release → Run workflow*. Vorher wird geprüft:

- Format `1.2.3` oder `1.2.3-beta2`, größer als die letzte Version, noch nicht vergeben
- passt zum Changelog, es gibt überhaupt neuen Code, kein großer Sprung (vertippt?)
- es läuft nicht schon ein Release

Bei Warnungen fragt sie nach, bei Fehlern startet nichts.

## Täglicher Abhängigkeits-Check

Aus `## Dependencies`/`## OptionalDeps` der TOC und den CurseForge-Relationen in `.pkgmeta`
werden die Abhängigkeiten gelesen. Für bekannte Projekte (Shortest Path Forever, RestedXP,
QuestieDB, GatherMate2, GatherLite, Pawn, Naowh Forever, EllesmereUI, ElvUI, …) und für deine
eigenen Addons wird die Quelle geholt, die neueste Version ausgecheckt und dann:

- **was sich seit dem letzten Check geändert hat** (neue Version, neueste Commits)
- **die Tests jedes Addons** (`tests/run.lua`, `tests/run_tests.py`, für Gatherline zusätzlich
  die Wegsuche gegen die echten Karten von Shortest Path Forever)
- **kopierte Dateien:** Dateien mit `(commit abc1234)` im Kopf, die aus einer Abhängigkeit
  stammen (Gatherlines `Routing/*.lua`) – hat sich das Original seitdem geändert?

Neue Probleme gehen optional an einen Discord-Kanal (jedes nur einmal, bis es weg ist).

## Einrichten auf Unraid

1. **GitHub-Token** anlegen: GitHub → Settings → Developer settings → Fine-grained tokens.
   Repository access: *All repositories*. Rechte: **Contents: Read**, **Actions: Read and write**,
   Metadata: Read.
2. **CurseForge**: nichts nötig. Der Stand kommt über den freien Dienst CFWidget
   (api.cfwidget.com). Ein CurseForge-Core-API-Schlüssel geht auch, gibt es aber nur auf Antrag.
3. Vorlage auf den Server holen: in Unraid das Terminal öffnen und

   ```
   wget -O /boot/config/plugins/dockerMan/templates-user/my-Releaseline.xml https://raw.githubusercontent.com/Drakner-chio/Releaseline/main/unraid/my-Releaseline.xml
   ```

   Danach unter Docker → Add Container → Template „Releaseline“ auswählen, Token, Schlüssel und
   ein Passwort eintragen, Apply.
4. Seite öffnen: `http://<unraid>:8790/`

| Variable | Bedeutung |
|---|---|
| `GITHUB_OWNER` | Konto mit den Addons (Standard `Drakner-chio`) |
| `GITHUB_TOKEN` | siehe oben |
| `CF_API_KEY` | optional, CurseForge-Core-API-Schlüssel (nicht der Upload-Token der Workflows) |
| `PASSWORD` | Passwort für die Seite (Benutzername egal) |
| `DISCORD_WEBHOOK` | optional, für Meldungen |
| `PUBLIC_URL` | optional, Link in den Discord-Meldungen |
| `CHECK_HOUR` | Stunde des täglichen Checks (Standard 6, `-1` = nur per Knopf) |
| `REFRESH_MINUTES` | wie oft GitHub/CurseForge abgefragt werden (Standard 15) |

## Feineinstellungen: `/data/config.json`

Optional, z. B.:

```json
{
  "skip": ["RackDeck"],
  "catalog": { "tomtom": "https://github.com/…/TomTom.git" },
  "extras": {
    "Gatherline": {
      "tests": [["luajit", "tests/walk_spec.lua", "{dep:shortestpathforever}"]],
      "copies": [{ "files": "Routing/*.lua", "dep": "shortestpathforever", "upstream": "Routing" }]
    }
  }
}
```

`{dep:name}` wird durch den Pfad der ausgecheckten Abhängigkeit ersetzt.

## Entwickeln

```
python -m unittest discover -s tests
DATA_DIR=/tmp/rl GITHUB_TOKEN=… python -m app.server
```

Keine Python-Pakete nötig; im Container kommen git, Lua 5.1, LuaJIT und lupa für die Addon-Tests dazu.
