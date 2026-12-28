"""/setup: legt Kategorien, Kanäle und Rollen an und trägt sie in die Einstellungen ein."""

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
    ("⛏️ NexoSMP", None, [
        ("smp-info", "lesen", "mc_info_channel"), ("smp-status", "lesen", "mc_status_channel"),
        ("smp-chat", "chat", None), ("smp-bilder", "chat", None),
        ("SMP Talk", "voice", None), ("⛏️ Online: 0", "stat", "mc_voice_channel")]),
    ("🎫 Support", None, [("support", "lesen", "ticket_channel")]),
    ("🎟️ Tickets", "ticket_category", []),
    ("🛠️ Team", None, [
        ("mod-log", "team", "log_channel"), ("whitelist-anträge", "team", "mc_review_channel")]),
    ("📊 Stats", None, [
        ("👥 Mitglieder", "stat", "stat_members_channel"), ("🤖 Bots", "stat", "stat_bots_channel"),
        ("💎 Boosts", "stat", "stat_boosts_channel")]),
]


async def role_for(guild, name: str, key: str | None = None) -> discord.Role:
    current = util.role(guild, key) if key else None
    r = current or discord.utils.get(guild.roles, name=name)
    if r is None:
        r = await guild.create_role(name=name, permissions=discord.Permissions.none())
    if key:
        settings.set(key, r.id)
    return r


async def run_setup(guild: discord.Guild) -> int:
    """Kann mehrfach laufen: Vorhandenes wird wiederverwendet."""
    team = await role_for(guild, "Team")
    for key in ("ticket_staff", "mod_roles"):
        if not settings.get(key):
            settings.set(key, [team.id])
    await role_for(guild, "Live-Ping", "live_role")
    await role_for(guild, "NexoSMP-Spieler", "mc_player_role")
    await role_for(guild, "Geburtstagskind", "birthday_role")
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
            or discord.utils.get(guild.categories, name=category_name)
        if category is None:
            category = await guild.create_category(category_name)
            created += 1
        if category_key:
            settings.set(category_key, category.id)
        for name, kind, key in channels:
            voice = kind in ("voice", "stat")
            pool = guild.voice_channels if voice else guild.text_channels
            ch = (util.channel(guild, key) if key else None) or discord.utils.get(pool, name=name)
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


class Setup(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="setup", description="Richtet Kanäle, Rollen und Panels ein")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def setup_command(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            created = await run_setup(interaction.guild)
            await post_panels(self.bot)
        except discord.Forbidden:
            await interaction.followup.send("Mir fehlen Rechte. Prüfe die Bot-Rolle und starte neu.")
            return
        await interaction.followup.send(f"✅ Fertig ({created} Kanäle/Kategorien neu). "
                                        "Alles Weitere stellst du im Web-Panel ein.")


async def setup(bot):
    await bot.add_cog(Setup(bot))
