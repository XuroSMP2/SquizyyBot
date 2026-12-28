# SquizyyBot

Discord-Bot für die Community von xCrazySquizyy, mit NexoSMP-Bereich und Web-Panel. Läuft auf Railway.

## Funktionen
- **Twitch:** Live-Benachrichtigung mit Ping-Rolle, `/live`, `/twitch`
- **NexoSMP:** `/mc info`, `/mc status`, `/mc ip`, automatischer Status, Spielerzahl-Kanal, Whitelist-Anträge (optional per RCON)
- **Tickets:** Auswahlmenü, private Kanäle, Übernehmen, Schließen mit Transkript im Log
- **Stats-Sprachkanäle:** Mitglieder, Bots, Boosts, SMP-Spieler, ohne Kategorie ganz oben
- **Geburtstage:** Panel mit Buttons und `/geburtstag`, Glückwunsch und Tagesrolle
- **Rollen:** Auto-Rolle, Rollen-Auswahl, Level-Rollen, Verwaltung im Panel
- **Level:** `/rang`, `/rangliste`
- **Moderation:** `/warn`, `/warnungen`, `/timeout`, `/kick`, `/ban`, `/clear`, AutoMod, Logs
- **Mehr:** Willkommen/Abschied, Verlosungen, Umfragen, Vorschläge, eigene `!befehle`, `/hilfe`
- **Web-Panel:** alle Einstellungen, Rollen, Tickets, Whitelist, Geburtstage, Verlosungen, Nachrichten

## 1. Discord
1. <https://discord.com/developers/applications> → **New Application** → **Bot** → Token kopieren.
2. Dort **Server Members Intent** und **Message Content Intent** einschalten.
3. **OAuth2 → URL Generator:** Scopes `bot` und `applications.commands`. Am einfachsten ist die
   Berechtigung *Administrator*. Sonst: View Channels, Send Messages, Embed Links, Attach Files,
   Read Message History, Add Reactions, Connect, Manage Channels, Manage Roles, Manage Messages,
   Kick Members, Ban Members, Moderate Members, Mention Everyone, Create Polls.
4. Bot einladen und in den Servereinstellungen seine Rolle **weit nach oben** ziehen.
5. Server-ID kopieren (Entwicklermodus an, Rechtsklick auf den Server).

## 2. Twitch
Unter <https://dev.twitch.tv/console/apps> eine App anlegen (Redirect `http://localhost`,
Typ *Confidential*), Client-ID und Secret kopieren.

## 3. Railway
1. <https://railway.com> → **New Project** → **Deploy from GitHub repo** → dieses Repo.
   Das `Dockerfile` wird automatisch benutzt.
2. **Volume** an den Service hängen, Mount-Pfad **`/data`**.
   Ohne Volume gehen bei jedem Deploy alle Einstellungen und Daten verloren.
3. Unter **Variables** eintragen:

   | Variable | Pflicht | Inhalt |
   |---|---|---|
   | `DISCORD_TOKEN` | ja | Bot-Token |
   | `GUILD_ID` | ja | Server-ID |
   | `PANEL_PASSWORD` | ja | mindestens 12 Zeichen, lang und zufällig |
   | `TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET` | für Live-Meldungen | |
   | `RCON_HOST`, `RCON_PORT`, `RCON_PASSWORD` | optional | Whitelist automatisch |

4. **Settings → Networking → Generate Domain.** Das ist die Adresse des Panels.
5. Optional unter **Settings → Deploy** den Healthcheck-Pfad `/health` setzen.
6. Nur **eine** Instanz laufen lassen.

## 4. Einrichten
Panel öffnen, anmelden, **Jetzt einrichten** klicken (oder `/setup` in Discord).
Danach unter **NexoSMP** die Serveradresse eintragen und bei Bedarf alles anpassen.
Teammitgliedern die Rolle **Team** geben. Damit sehen sie Tickets und Team-Kanäle. Für `/warn`, `/kick` usw.
braucht die Rolle zusätzlich die passenden Discord-Rechte (z. B. *Mitglieder moderieren*).

## Hinweise
- `/setup` bietet **Alles löschen und neu** an (nur Server-Inhaber, mit Eingabe des Servernamens).
  Das entfernt alle Kanäle, Nachrichten und Rollen **unwiderruflich**. Der Bot braucht dafür Administrator.
  Der Knopf „Jetzt einrichten“ im Panel löscht nichts.
- Stats-Kanäle und Spielerzahl aktualisieren sich alle 10 Minuten (Discord begrenzt Umbenennungen).
- Das Panel hat ein gemeinsames Passwort: Wer es kennt, kann den Bot steuern.
- RCON ist unverschlüsselt. Nutze ein eigenes Passwort und gib den Port nur frei, wenn nötig.

## Lokal starten
`cp .env.example .env`, ausfüllen, `pip install -r requirements.txt`, `python -m app`,
dann <http://localhost:8080>.
