"""NexoSMP-Bereich: Infos und Live-Status."""

import re
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks
from mcstatus import JavaServer

from .. import db, settings, util

# Java-Namen; ein führender Punkt kennzeichnet Bedrock-Spieler (Floodgate).
MC_NAME = re.compile(r"\.?[A-Za-z0-9_]{3,16}")


async def status() -> dict | None:
    """None = keine Adresse eingetragen."""
    address = settings.get("mc_address")
    if not address:
        return None
    try:
        server = await JavaServer.async_lookup(address, timeout=5)
        s = await server.async_status()
    except Exception:  # offline, Zeitüberschreitung, unbekannter Name
        return {"online": False}
    names = [p.name for p in (s.players.sample or []) if MC_NAME.fullmatch(p.name)]
    return {"online": True, "players": s.players.online, "max": s.players.max,
            "version": s.version.name, "names": names, "ping": round(s.latency)}


def status_embed(s: dict | None) -> discord.Embed:
    name = settings.get("mc_name")
    if s is None:
        return util.embed(f"⛏️ {name}", "Die Serveradresse ist noch nicht eingetragen.")
    if not s["online"]:
        e = util.embed(f"🔴 {name} ist offline")
    else:
        e = util.embed(f"🟢 {name} ist online")
        e.add_field(name="Spieler", value=f"{s['players']}/{s['max']}")
        e.add_field(name="Version", value=s["version"][:100] or "?")
        e.add_field(name="Ping", value=f"{s['ping']} ms")
        if s["names"]:
            e.add_field(name="Online", value=discord.utils.escape_markdown(", ".join(s["names"]))[:1024],
                        inline=False)
    e.add_field(name="Adresse", value=f"`{settings.get('mc_address')}`", inline=False)
    e.set_footer(text=time.strftime("Stand: %H:%M UTC", time.gmtime()))
    return e


def info_embed() -> discord.Embed:
    e = util.embed(f"⛏️ {settings.get('mc_name')}", settings.get("mc_description"))
    e.add_field(name="Java", value=f"`{settings.get('mc_address') or 'folgt'}`")
    if settings.get("mc_bedrock"):
        e.add_field(name="Bedrock", value=f"`{settings.get('mc_bedrock')}`")
    if settings.get("mc_version"):
        e.add_field(name="Version", value=settings.get("mc_version"))
    rules = "\n".join(f"• {r}" for r in settings.lines("mc_rules"))
    if rules:
        e.add_field(name="Regeln", value=rules[:1024], inline=False)
    return e


class Minecraft(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.ticks = 0

    async def cog_load(self):
        self.update.start()

    async def cog_unload(self):
        self.update.cancel()

    @tasks.loop(minutes=2)
    async def update(self):
        try:
            await self.refresh(rename=self.ticks % 5 == 0)  # Umbenennen: nur alle 10 Minuten
        except Exception:
            util.log.exception("Minecraft-Status fehlgeschlagen")
        self.ticks += 1

    @update.before_loop
    async def before(self):
        await self.bot.wait_until_ready()

    async def refresh(self, rename: bool):
        guild = self.bot.guild
        if not guild:
            return
        await self.remove_old_button(guild)
        if not settings.get("mc_address"):
            return
        s = await status()
        if ch := util.channel(guild, "mc_status_channel"):
            saved = db.kv_get("mc_status_message") or [0, 0]
            try:
                if saved[0] != ch.id:
                    raise LookupError
                await ch.get_partial_message(saved[1]).edit(embed=status_embed(s))
            except (LookupError, discord.NotFound):
                msg = await ch.send(embed=status_embed(s))
                db.kv_set("mc_status_message", [ch.id, msg.id])
        voice = util.channel(guild, "mc_voice_channel")
        if voice and rename:
            name = f"『⛏️』Online: {s['players']}" if s["online"] else "『⛏️』Server offline"
            if voice.name != name:
                await voice.edit(name=name)

    async def remove_old_button(self, guild):
        """Einmalig: den Whitelist-Knopf aus früher geposteten Infos entfernen."""
        ch = util.channel(guild, "mc_info_channel")
        if ch is None or db.kv_get("whitelist_button_removed"):
            return
        async for message in ch.history(limit=50):
            if message.author == guild.me and any(
                    getattr(c, "custom_id", None) == "mc:apply"
                    for row in message.components for c in getattr(row, "children", [])):
                await message.edit(view=None)
        db.kv_set("whitelist_button_removed", True)

    async def post_info(self) -> bool:
        return bool(await util.send(self.bot.guild, "mc_info_channel", embed=info_embed()))

    group = app_commands.Group(name="mc", description="NexoSMP")

    @group.command(name="info", description="Infos zum Minecraft-Server")
    async def info(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=info_embed())

    @group.command(name="status", description="Ist der Server online?")
    async def status_command(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await interaction.followup.send(embed=status_embed(await status()))

    @group.command(name="ip", description="Serveradresse")
    async def ip(self, interaction: discord.Interaction):
        text = f"Java: `{settings.get('mc_address') or 'folgt'}`"
        if settings.get("mc_bedrock"):
            text += f"\nBedrock: `{settings.get('mc_bedrock')}`"
        await interaction.response.send_message(text)


async def setup(bot):
    await bot.add_cog(Minecraft(bot))
