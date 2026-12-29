"""/setup: legt Kategorien, Kanäle und Rollen an und trägt sie in die Einstellungen ein."""

import asyncio

import discord
from discord import app_commands
from discord.ext import commands

from .. import db, settings, util
from . import stats
from .birthdays import post_panel as post_birthday_panel
from .general import rules_embed

# Sichtbarkeit: "lesen" = nur Bot schreibt, "chat"/"voice" = alle, "team" = nur Team
# Eintrag: (Name, früherer Name, Art, Einstellung). Frühere Namen werden beim Ergänzen umbenannt.
def ch(emoji, name, kind="chat", key=None, old=None):
    return (f"『{emoji}』{name}", old or name, kind, key)


PLAN = [
    ("『📌』Information", "📌 Info", None, [
        ch("👋", "willkommen", "lesen", "welcome_channel"), ch("📜", "regeln", "lesen", "rules_channel"),
        ch("🔴", "live-benachrichtigung", "lesen", "live_channel", "live-ankündigungen"),
        ch("🎭", "rollen", "lesen", "selfrole_channel"),
        ch("🎂", "geburtstage", "lesen", "birthday_channel"),
        ch("💡", "vorschläge", "lesen", "suggest_channel")]),
    ("『💬』Community", "💬 Community", None, [
        ch("💬", "chat"), ch("🎬", "clips-und-bilder"), ch("🤖", "bot-befehle"),
        ch("🔊", "Lounge", "voice"), ch("🎮", "Zocken", "voice")]),
    ("『⛏️』NexoSMP", "⛏️ NexoSMP", None, [
        ch("ℹ️", "smp-info", "lesen", "mc_info_channel"), ch("📢", "smp-ankündigungen", "lesen"),
        ch("📡", "smp-status", "lesen", "mc_status_channel"), ch("⛏️", "smp-chat"),
        ch("🖼️", "smp-bilder"), ch("📍", "koordinaten"), ch("🔊", "SMP Talk", "voice")]),
    ("『🎫』Support", "🎫 Support", None, [ch("🎫", "support", "lesen", "ticket_channel")]),
    ("『🎟️』Tickets", "🎟️ Tickets", "ticket_category", []),
    ("『🛠️』Team", "🛠️ Team", None, [
        ch("📋", "mod-log", "team", "log_channel")]),
]

# Stats: ohne Kategorie, dadurch stehen sie ganz oben
STATS = ["stat_members_channel", "stat_bots_channel", "stat_boosts_channel", "mc_voice_channel"]

# Reihenfolge = Rangfolge: Neue Rollen landen jeweils unter den zuvor angelegten
ROLES = [  # (Name, früherer Name, Farbe, Einstellung)
    ("👑 Streamer", "Streamer", 0x9146FF, None),
    ("🛡️ Team", "Team", 0xE74C3C, None),
    ("⚔️ Moderator", "Moderator", 0x00AD03, None),
    ("✂️ Editor", "Editor", 0x1ABC9C, None),
    ("💎 VIP", "VIP", 0xE005B9, None),
    ("🌟 Founder", "Founder", 0xE67E22, None),
    ("⭐ Subscriber", "Subscriber", 0x8205B4, None),
    ("🎨 Artist", "Artist", 0x1E69FF, None),
    ("💜 Follower", "Follower", 0xB98AFF, None),
    ("🔔 Live-Ping", "Live-Ping", 0x9146FF, "live_role"),
    ("🎂 Geburtstagskind", "Geburtstagskind", 0xF1C40F, "birthday_role"),
]


def by_name(pool, name: str, gone: set[int]):
    """Gerade Gelöschtes kann noch kurz im Cache stehen und darf nicht wiederverwendet werden."""
    return next((x for x in pool if x.name.lower() == name.lower() and x.id not in gone), None)


async def rename(obj, old: str, new: str) -> None:
    """Nur unsere früheren Standardnamen umbenennen, selbst gewählte Namen bleiben."""
    if obj.name.lower() == old.lower() and obj.name != new:
        try:
            await obj.edit(name=new)
        except discord.HTTPException:
            util.log.warning("Konnte %s nicht umbenennen", obj.name)


HOISTED = {"👑 Streamer", "🛡️ Team", "⚔️ Moderator", "💎 VIP", "⭐ Subscriber"}


async def role_for(guild, name, old, color, key, gone) -> discord.Role:
    r = (util.role(guild, key) if key else None) or by_name(guild.roles, name, gone) \
        or by_name(guild.roles, old, gone)
    if r is None:
        r = await guild.create_role(name=name, color=discord.Color(color), hoist=name in HOISTED,
                                    permissions=discord.Permissions.none())
    else:
        await rename(r, old, name)
    if key:
        settings.set(key, r.id)
    return r


async def run_setup(guild: discord.Guild, gone: set[int] = frozenset()) -> int:
    """Kann mehrfach laufen: Vorhandenes wird wiederverwendet."""
    roles = {old: await role_for(guild, name, old, color, key, gone)
             for name, old, color, key in ROLES}
    staff = [roles["Team"].id, roles["Moderator"].id]
    for key in ("ticket_staff", "mod_roles"):
        current = settings.get(key)
        # Leer oder noch der alte Standard (nur Team): Moderator dazunehmen
        if not current or current == staff[:1]:
            settings.set(key, staff)
    if not settings.get("selfroles"):
        settings.set("selfroles", [settings.get("live_role")])

    P = discord.PermissionOverwrite
    me = P(view_channel=True, send_messages=True, embed_links=True, connect=True)
    rights = {
        "lesen": {guild.default_role: P(send_messages=False), guild.me: me},
        "team": {guild.default_role: P(view_channel=False), roles["Team"]: P(view_channel=True),
                 roles["Moderator"]: P(view_channel=True), guild.me: me},
        "stat": {guild.default_role: P(connect=False), guild.me: me},
        "chat": {}, "voice": {},
    }
    created = await setup_stats(guild, rights["stat"], gone)

    for category_name, old_category, category_key, channels in PLAN:
        category = (util.channel(guild, category_key) if category_key else None) \
            or by_name(guild.categories, category_name, gone) \
            or by_name(guild.categories, old_category, gone)
        if category is None:
            category = await guild.create_category(category_name)
            created += 1
        else:
            await rename(category, old_category, category_name)
        if category_key:
            settings.set(category_key, category.id)
        for name, old, kind, key in channels:
            voice = kind == "voice"
            pool = guild.voice_channels if voice else guild.text_channels
            channel = (util.channel(guild, key) if key else None) or by_name(pool, name, gone) \
                or by_name(pool, old, gone)
            if channel is None:
                make = guild.create_voice_channel if voice else guild.create_text_channel
                channel = await make(name, category=category, overwrites=rights[kind])
                created += 1
            else:
                await rename(channel, old, name)
            if key:
                settings.set(key, channel.id)
    return created


async def setup_stats(guild, rights, gone: set[int]) -> int:
    created = 0
    names = stats.names(guild)
    for position, key in enumerate(STATS):
        channel = util.channel(guild, key)
        if channel is None:  # z. B. nach verlorener Datenbank am Namensanfang wiedererkennen
            prefix = names[key].split(":")[0]
            channel = next((c for c in guild.voice_channels
                            if c.name.startswith(prefix) and c.id not in gone), None)
        if channel is None:
            channel = await guild.create_voice_channel(names[key], overwrites=rights, position=position)
            created += 1
        else:
            await channel.edit(category=None, position=position)
        settings.set(key, channel.id)
    # Die frühere Stats-Kategorie entfernen, sobald nichts Fremdes mehr darin liegt
    old = by_name(guild.categories, "📊 Stats", gone)
    moved = {settings.get(k) for k in STATS}
    if old and all(c.id in moved for c in old.channels):
        await old.delete(reason="Stats stehen jetzt ganz oben")
    return created


async def post_panels(bot) -> None:
    """Regeln, SMP-Info, Ticket-, Rollen- und Geburtstags-Panel posten (je Kanal nur einmal)."""
    posted = db.kv_get("panels", {})

    async def rules():
        return bool(await util.send(bot.guild, "rules_channel", embed=rules_embed()))

    for key, post in (("rules_channel", rules),
                      ("mc_info_channel", bot.get_cog("Minecraft").post_info),
                      ("ticket_channel", bot.get_cog("Tickets").post_panel),
                      ("selfrole_channel", bot.get_cog("Roles").post_panel),
                      ("birthday_channel", lambda: post_birthday_panel(bot.guild))):
        if posted.get(key) != settings.get(key) and await post():
            posted[key] = settings.get(key)
            db.kv_set("panels", posted)


def blocked_roles(guild: discord.Guild) -> list[discord.Role]:
    """Rollen über dem Bot: Die kann er laut Discord nicht löschen."""
    return [r for r in guild.roles
            if not (r.is_default() or r.managed or r in guild.me.roles) and r >= guild.me.top_role]


async def wipe(guild: discord.Guild) -> tuple[list[str], set[int], list]:
    """Löscht alle Kanäle und Rollen. Gibt (nicht Löschbares, gelöschte IDs, Platzhalter) zurück."""
    kept, gone, placeholders = [], set(), []
    channels = list(guild.channels)
    if "COMMUNITY" in guild.features:
        # Community-Server brauchen Regel- und Update-Kanal: erst auf Platzhalter umhängen
        rules = await guild.create_text_channel("tmp-regeln")
        updates = await guild.create_text_channel("tmp-updates")
        placeholders = [rules, updates]
        await guild.edit(rules_channel=rules, public_updates_channel=updates)
    # Kategorien zuletzt, damit keine Kanäle lose herumhängen
    for ch in sorted(channels, key=lambda c: isinstance(c, discord.CategoryChannel)):
        try:
            await ch.delete(reason="/setup: Server zurücksetzen")
            gone.add(ch.id)
        except discord.NotFound:
            gone.add(ch.id)
        except discord.HTTPException:
            kept.append(f"#{ch.name}")
    for r in list(guild.roles):
        # Eigene Rollen des Bots bleiben, sonst verliert er mittendrin seine Rechte
        if r.is_default() or r.managed or r in guild.me.roles:
            continue
        try:
            await r.delete(reason="/setup: Server zurücksetzen")
            gone.add(r.id)
        except discord.NotFound:
            gone.add(r.id)
        except discord.HTTPException:
            kept.append(f"@{r.name}")
    return kept, gone, placeholders


async def replace_placeholders(guild: discord.Guild, placeholders: list) -> None:
    if not placeholders:
        return
    await guild.edit(rules_channel=util.channel(guild, "rules_channel"),
                     public_updates_channel=util.channel(guild, "log_channel"))
    for ch in placeholders:
        await ch.delete()


def forget_ids() -> None:
    """Gespeicherte Verweise auf Gelöschtes entfernen. Texte, XP und Geburtstage bleiben."""
    for key, field in settings.FIELDS.items():
        if field[2] in ("channel", "voice", "category", "role", "roles"):
            settings.set(key, field[3])
    for key, empty in (("panels", {}), ("mc_status_message", None), ("birthday_holders", [])):
        db.kv_set(key, empty)
    db.run("UPDATE tickets SET open=0")
    db.run("UPDATE giveaways SET done=1")


lock = asyncio.Lock()
SETTLE = 3


async def report(user, text: str) -> None:
    try:
        await user.send(text[:2000])
    except discord.HTTPException:
        util.log.warning("Setup-Ergebnis konnte nicht per DM gesendet werden: %s", text)


class WipeModal(discord.ui.Modal, title="ALLES löschen?"):
    confirm = discord.ui.TextInput(label="Zum Bestätigen Servernamen eintippen", max_length=100)

    def __init__(self, bot, guild: discord.Guild):
        super().__init__()
        self.bot = bot
        self.confirm.placeholder = guild.name[:100]

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if interaction.user.id != guild.owner_id:
            text = "Nur der Server-Inhaber darf das."
        elif self.confirm.value.strip() != guild.name.strip():
            text = "Der Servername stimmt nicht. Nichts wurde gelöscht."
        elif not guild.me.guild_permissions.administrator:
            text = "Dafür brauche ich die Berechtigung Administrator. Nichts wurde gelöscht."
        elif lock.locked():
            text = "Das läuft bereits."
        else:
            text = None
        if text:
            await interaction.response.send_message(text, ephemeral=True)
            return
        async with lock:
            # Sofort antworten: der aktuelle Kanal wird gleich gelöscht
            await interaction.response.send_message(
                "Ich setze den Server zurück. Du bekommst eine DM, wenn ich fertig bin.", ephemeral=True)
            try:
                kept, gone, placeholders = await wipe(guild)
                forget_ids()
                created = await run_setup(guild, gone)
                await asyncio.sleep(SETTLE)  # neue Kanäle müssen erst im Cache ankommen
                await replace_placeholders(guild, placeholders)
                await post_panels(self.bot)
            except Exception:
                util.log.exception("Zurücksetzen fehlgeschlagen")
                await report(interaction.user, "❌ Beim Zurücksetzen ist ein Fehler aufgetreten. "
                                               "Führe /setup erneut aus und wähle „Nur ergänzen“.")
                return
            text = f"✅ Fertig. {created} Kanäle/Kategorien neu angelegt."
            if kept:
                text += "\nNicht löschbar: " + ", ".join(kept)
            await report(interaction.user, text)


class SetupChoice(discord.ui.View):
    def __init__(self, bot):
        super().__init__(timeout=120)
        self.bot = bot

    @discord.ui.button(label="Nur ergänzen", style=discord.ButtonStyle.success)
    async def keep(self, interaction: discord.Interaction, _):
        if lock.locked():
            await interaction.response.send_message("Das läuft bereits.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with lock:
            try:
                created = await run_setup(interaction.guild)
                await asyncio.sleep(SETTLE)
                await post_panels(self.bot)
            except discord.Forbidden:
                await interaction.followup.send("Mir fehlen Rechte. Prüfe die Bot-Rolle.")
                return
        await interaction.followup.send(f"✅ Fertig ({created} Kanäle/Kategorien neu).")

    @discord.ui.button(label="Alles löschen und neu", style=discord.ButtonStyle.danger)
    async def reset(self, interaction: discord.Interaction, _):
        if interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message("Nur der Server-Inhaber darf das.", ephemeral=True)
            return
        await interaction.response.send_modal(WipeModal(self.bot, interaction.guild))


class Setup(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="setup", description="Server einrichten oder komplett neu aufsetzen")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def setup_command(self, interaction: discord.Interaction):
        warning = ""
        if blocked := blocked_roles(interaction.guild):
            names = ", ".join(r.name for r in blocked)[:600]
            warning = (f"\n\n⚠️ Diese Rollen stehen über mir und bleiben sonst erhalten: **{names}**. "
                       "Zieh meine Bot-Rolle vorher ganz nach oben.")
        await interaction.response.send_message(
            "**Wie soll ich einrichten?**\n"
            "🟢 **Nur ergänzen:** legt an, was fehlt.\n"
            "🔴 **Alles löschen und neu:** löscht **alle Kanäle samt Nachrichten und alle Rollen** "
            "unwiderruflich und baut den Server neu auf." + warning,
            view=SetupChoice(self.bot), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Setup(bot))
