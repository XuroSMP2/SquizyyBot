"""Alle im Panel einstellbaren Werte. Ein neuer Eintrag hier erscheint automatisch im Panel.

Feld: (Schlüssel, Beschriftung, Typ, Standardwert)
Typen: text, textarea, int, bool, channel, voice, category, role, roles
"""

from . import db

SECTIONS: dict[str, tuple[str, list[tuple]]] = {
    "allgemein": ("Allgemein", [
        ("streamer_name", "Name des Streamers", "text", "xCrazySquizyy"),
        ("welcome_channel", "Willkommens-Kanal", "channel", 0),
        ("welcome_message", "Willkommenstext ({user}, {streamer}, {server})", "textarea",
         "Willkommen {user} in der Community von {streamer}! 💜"),
        ("leave_message", "Abschiedstext ({name}), leer = aus", "text", ""),
        ("rules_channel", "Regel-Kanal", "channel", 0),
        ("rules", "Server-Regeln (eine pro Zeile)", "textarea",
         "Behandle alle respektvoll.\nKein Spam und keine Eigenwerbung.\n"
         "Keine NSFW-, Gewalt- oder Hassinhalte.\nDie Anweisungen der Mods gelten."),
        ("socials", "Social Links (Name = URL, eine pro Zeile)", "textarea",
         "Twitch = https://www.twitch.tv/xcrazysquizyy"),
        ("suggest_channel", "Vorschlags-Kanal", "channel", 0),
    ]),
    "twitch": ("Twitch", [
        ("twitch_enabled", "Live-Benachrichtigung aktiv", "bool", True),
        ("twitch_login", "Twitch-Name", "text", "xcrazysquizyy"),
        ("live_channel", "Ankündigungs-Kanal", "channel", 0),
        ("live_role", "Ping-Rolle", "role", 0),
        ("live_message", "Text ({streamer}, {url})", "text", "**{streamer}** ist live! {url}"),
    ]),
    "minecraft": ("NexoSMP", [
        ("mc_name", "Servername", "text", "NexoSMP"),
        ("mc_address", "Java-Adresse (z. B. play.example.de)", "text", ""),
        ("mc_bedrock", "Bedrock-Adresse und Port (optional)", "text", ""),
        ("mc_version", "Version", "text", ""),
        ("mc_description", "Beschreibung", "textarea", "Das SMP der Community."),
        ("mc_rules", "SMP-Regeln (eine pro Zeile)", "textarea",
         "Kein Griefing.\nKein Stehlen.\nKeine Hacks oder X-Ray.\nFarmen nur ohne Serverlags."),
        ("mc_info_channel", "Info-Kanal", "channel", 0),
        ("mc_status_channel", "Live-Status-Kanal", "channel", 0),
        ("mc_voice_channel", "Spielerzahl-Sprachkanal", "voice", 0),
        ("mc_whitelist", "Whitelist-Anträge aktiv", "bool", True),
        ("mc_review_channel", "Anträge prüfen in (nur Team!)", "channel", 0),
        ("mc_player_role", "Rolle nach Annahme", "role", 0),
    ]),
    "tickets": ("Tickets", [
        ("ticket_channel", "Kanal für das Ticket-Panel", "channel", 0),
        ("ticket_category", "Kategorie für neue Tickets", "category", 0),
        ("ticket_staff", "Team-Rollen", "roles", []),
        ("ticket_types", "Ticket-Arten (Emoji | Name | Beschreibung)", "textarea",
         "❓ | Allgemeine Frage | Du brauchst Hilfe\n⛏️ | NexoSMP | Probleme auf dem Server\n"
         "🚨 | Melden | Jemanden melden\n📨 | Bewerbung | Für das Team bewerben"),
        ("ticket_text", "Text im Ticket-Panel", "textarea", "Wähle aus, wobei wir dir helfen sollen."),
        ("ticket_max", "Offene Tickets pro Person", "int", 2),
    ]),
    "rollen": ("Rollen-Automatik", [
        ("auto_role", "Rolle für neue Mitglieder", "role", 0),
        ("selfrole_channel", "Kanal für Rollen-Auswahl", "channel", 0),
        ("selfroles", "Selbst wählbare Rollen", "roles", []),
    ]),
    "geburtstage": ("Geburtstage", [
        ("birthday_channel", "Glückwunsch-Kanal", "channel", 0),
        ("birthday_role", "Geburtstagsrolle (für einen Tag)", "role", 0),
        ("birthday_hour", "Uhrzeit (0-23, deutsche Zeit)", "int", 9),
        ("birthday_message", "Text ({user}, {age})", "text", "🎂 Alles Gute zum Geburtstag, {user}! {age}"),
    ]),
    "stats": ("Stats-Kanäle", [
        ("stats_enabled", "Stats aktualisieren", "bool", True),
        ("stat_members_channel", "Kanal: Mitglieder", "voice", 0),
        ("stat_members_name", "Name ({count})", "text", "『👥』Mitglieder: {count}"),
        ("stat_bots_channel", "Kanal: Bots", "voice", 0),
        ("stat_bots_name", "Name ({count})", "text", "『🤖』Bots: {count}"),
        ("stat_boosts_channel", "Kanal: Boosts", "voice", 0),
        ("stat_boosts_name", "Name ({count})", "text", "『💎』Boosts: {count}"),
    ]),
    "level": ("Level-System", [
        ("level_enabled", "XP für Nachrichten", "bool", True),
        ("level_announce", "Level-Aufstiege melden", "bool", True),
        ("level_roles", "Level-Rollen (Level = Rollenname)", "textarea", ""),
    ]),
    "moderation": ("Moderation & Logs", [
        ("log_channel", "Log-Kanal (nur Team!)", "channel", 0),
        ("mod_roles", "Rollen, die AutoMod ignoriert", "roles", []),
        ("automod_invites", "Discord-Einladungen löschen", "bool", True),
        ("automod_words", "Verbotene Wörter (eins pro Zeile)", "textarea", ""),
    ]),
}

FIELDS = {f[0]: f for _, fields in SECTIONS.values() for f in fields}


def get(key: str):
    return db.kv_get(f"s:{key}", FIELDS[key][3])


def set(key: str, value) -> None:
    if key not in FIELDS:
        raise KeyError(key)
    db.kv_set(f"s:{key}", value)


def lines(key: str) -> list[str]:
    return [ln.strip() for ln in get(key).splitlines() if ln.strip()]
