# Community-Bot für xCrazySquizyy

## Funktionen
- Live-Benachrichtigung mit Vorschaubild und Ping (Prüfung alle 60 Sekunden)
- Willkommensnachricht für neue Mitglieder
- Button, mit dem man sich die Rolle "Live-Ping" holt oder abgibt
- Befehle: /live /twitch /socials /regeln
- Moderation: /clear /timeout
- /setup legt Rolle, Kanäle und Regel-Nachricht an

## Einrichtung

### 1. Discord-Bot anlegen
1. https://discord.com/developers/applications öffnen, "New Application".
2. Unter "Bot": Token erzeugen und kopieren. **Server Members Intent** einschalten.
3. Unter "OAuth2 > URL Generator": Scopes `bot` und `applications.commands`.
4. Rechte: View Channels, Send Messages, Embed Links, Read Message History,
   Manage Channels, Manage Roles, Manage Messages, Moderate Members,
   Mention Everyone (nötig, um die Live-Ping-Rolle zu pingen).
5. Den erzeugten Link öffnen und den Bot auf den Server einladen.

### 2. Twitch-Zugang anlegen
1. https://dev.twitch.tv/console/apps öffnen (Twitch-Konto mit aktivierter 2FA).
2. "Register Your Application", Redirect-URL `http://localhost`, Client Type "Confidential".
3. Client-ID kopieren und ein Client Secret erzeugen.

### 3. Starten (Python 3.10 oder neuer)
1. `.env.example` in `.env` umbenennen und ausfüllen.
2. `pip install -r requirements.txt`
3. `python bot.py`
4. Auf dem Server einmal `/setup` ausführen.

## Anpassen
In `config.json`: Twitch-Name, Regeln, Willkommenstext, Kanalnamen, Social-Links
(leere Links werden ausgeblendet). Danach den Bot neu starten.

## Gut zu wissen
- Der Bot läuft nur, solange `python bot.py` läuft. Für 24/7: eigener Server,
  Raspberry Pi oder ein Bot-Hoster.
- Vorhandene Kanäle mit gleichem Namen nutzt /setup mit, ohne ihre Rechte zu ändern.
- `.env` niemals weitergeben oder hochladen. `state.json` speichert die IDs; nicht löschen.
