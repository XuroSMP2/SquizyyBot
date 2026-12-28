"""/setup: legt Kategorien, Kanäle und Rollen an und trägt sie in die Einstellungen ein."""

import asyncio

import discord
from discord import app_commands
from discord.ext import commands

from .. import db, settings, util
from .general import rules_embed

# Sichtbarkeit: "lesen" = nur Bot schreibt, "chat" = alle schreiben, "team" = nur Team,
# "stat" = sichtbar, aber nicht betretbar
PLAN = [
    ("📌 Info", None, [
        ("willkommen", "lesen", "welcome_channel"), ("regeln", "lesen", "rules_channel"),
        ("live-ankündigungen", "lesen", "live_channel"), ("rollen", "lesen", "selfrole_channel"),
        ("geburtstage", "chat", "birthday_channel"), ("vorschläge", "lesen", "suggest_channel")]),
    ("💬 Community", None, [
        ("chat", "chat", None), ("clips-und-bilder", "chat", None), ("bot-befehle", "chat", None),
        ("Lounge", "voice", None), ("Zocken", "voice", None)]),
    ("⛏️ NexoSMP", None, [
        ("smp-info", "lesen", "mc_info_channel"), ("smp-ankündigungen", "lesen", None),
        ("smp-status", "lesen", "mc_status_channel"),
        ("smp-chat", "chat", None), ("smp-bilder", "chat", None), ("koordinaten", "chat", None),
        ("SMP Talk", "voice", None), ("⛏️ Online: 0", "stat", "mc_voice_channel")]),
    ("🎫 Support", None, [("support", "lesen", "ticket_channel")]),
    ("🎟️ Tickets", "ticket_category", []),
    ("🛠️ Team", None, [
        ("mod-log", "team", "log_channel"), ("whitelist-anträge", "team", "mc_review_channel")]),
    ("📊 Stats", None, [
        ("👥 Mitglieder", "stat", "stat_members_channel"), ("🤖 Bots", "stat", "stat_bots_channel"),
        ("💎 Boosts", "stat", "stat_boosts_channel")]),
]


def by_name(pool, name: str, gone: set[int]):
    return next((x for x in pool if x.name == name and x.id not in gone), None)


async def role_for(guild, name: str, key: str | None = None, gone: set[int] = frozenset()) -> discord.Role:
    current = util.role(guild, key) if key else None
    r = current or by_name(guild.roles, name, gone)
    if r is None:
        r = await guild.create_role(name=name, permissions=discord.Permissions.none())
    if key:
        settings.set(key, r.id)
    return r


async def run_setup(guild: discord.Guild, gone: set[int] = frozenset()) -> int:
    """Kann mehrfach laufen: Vorhandenes wird wiederverwendet."""
    team = await role_for(guild, "Team", gone=gone)
    for key in ("ticket_staff", "mod_roles"):
        if not settings.get(key):
            settings.set(key, [team.id])
    await role_for(guild, "Live-Ping", "live_role", gone)
    await role_for(guild, "NexoSMP-Spieler", "mc_player_role", gone)
    await role_for(guild, "Geburtstagskind", "birthday_role", gone)
    if not settings.get("selfroles"):
        settings.set("selfroles", [settings.get("live_role")])

    P = discord.PermissionOverwrite
    me = P(view_channel=True, send_messages=True, embed_links=True, connect=True)
    rights = {
        "lesen": {guild.default_role: P(send_messages=False), guild.me: me},
        "team": {guild.default_role: P(view_channel=False), team: P(view_channel=True), guild.me: me},
        "stat": {guild.default_role: P(connect=False), guild.me: me},
        "chat": {}, "voice": {},
    }
    created = 0
    for category_name, category_key, channels in PLAN:
        category = (util.channel(guild, category_key) if category_key else None) \
            or by_name(guild.categories, category_name, gone)
        if category is None:
            category = await guild.create_category(category_name)
            created += 1
        if category_key:
            settings.set(category_key, category.id)
        for name, kind, key in channels:
            voice = kind in ("voice", "stat")
            pool = guild.voice_channels if voice else guild.text_channels
            ch = (util.channel(guild, key) if key else None) or by_name(pool, name, gone)
            if ch is None:
                make = guild.create_voice_channel if voice else guild.create_text_channel
                ch = await make(name, category=category, overwrites=rights[kind])
                created += 1
            if key:
                settings.set(key, ch.id)
    return created


async def post_panels(bot) -> None:
    """Regeln, SMP-Info, Ticket- und Rollen-Panel posten (je Kanal nur einmal)."""
    posted = db.kv_get("panels", {})

    async def rules():
        return bool(await util.send(bot.guild, "rules_channel", embed=rules_embed()))

    for key, post in (("rules_channel", rules),
                      ("mc_info_channel", bot.get_cog("Minecraft").post_info),
                      ("ticket_channel", bot.get_cog("Tickets").post_panel),
                      ("selfrole_channel", bot.get_cog("Roles").post_panel)):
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
