"""NexoSMP-Bereich: Infos, Live-Status, Whitelist-Anträge (optional mit RCON)."""

import asyncio
import re
import struct
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks
from mcstatus import JavaServer

from .. import db, env, settings, util

# Java-Namen; ein führender Punkt kennzeichnet Bedrock-Spieler (Floodgate).
# Die strenge Prüfung verhindert auch, dass Befehle in die Konsole geschmuggelt werden.
MC_NAME = re.compile(r"\.?[A-Za-z0-9_]{3,16}")


async def rcon(command: str) -> str:
    host, password = env.get("RCON_HOST"), env.get("RCON_PASSWORD")
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(host, int(env.get("RCON_PORT") or 25575)), 10)

    async def packet(kind: int, body: str) -> tuple[int, str]:
        data = struct.pack("<ii", 1, kind) + body.encode() + b"\0\0"
        writer.write(struct.pack("<i", len(data)) + data)
        await writer.drain()
        size = struct.unpack("<i", await reader.readexactly(4))[0]
        reply = await reader.readexactly(size)
        return struct.unpack("<i", reply[:4])[0], reply[8:-2].decode(errors="replace")

    try:
        req_id, _ = await asyncio.wait_for(packet(3, password), 10)
        if req_id == -1:
            raise PermissionError("RCON-Passwort falsch")
        return (await asyncio.wait_for(packet(2, command), 10))[1]
    finally:
        writer.close()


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


class ApplyModal(discord.ui.Modal, title="Whitelist-Antrag"):
    mc_name = discord.ui.TextInput(label="Dein Minecraft-Name", min_length=3, max_length=17)

    async def on_submit(self, interaction: discord.Interaction):
        name = self.mc_name.value.strip()
        if not MC_NAME.fullmatch(name):
            await interaction.response.send_message("Das ist kein gültiger Minecraft-Name.", ephemeral=True)
            return
        if db.one("SELECT 1 FROM whitelist WHERE user_id=? AND status='offen'", interaction.user.id):
            await interaction.response.send_message("Dein Antrag wird noch geprüft.", ephemeral=True)
            return
        cur = db.run("INSERT INTO whitelist (user_id, mc_name, created) VALUES (?,?,?)",
                     interaction.user.id, name, int(time.time()))
        e = util.embed("📝 Whitelist-Antrag", f"{interaction.user.mention}\nMinecraft: `{name}`")
        e.set_footer(text=f"Antrag #{cur.lastrowid}")
        if await util.send(interaction.guild, "mc_review_channel", embed=e, view=ReviewView()) is None:
            db.run("DELETE FROM whitelist WHERE id=?", cur.lastrowid)
            await interaction.response.send_message("Anträge sind nicht eingerichtet.", ephemeral=True)
            return
        await interaction.response.send_message("Antrag eingereicht! ✅", ephemeral=True)


class ApplyView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Whitelist beantragen", emoji="⛏️", style=discord.ButtonStyle.success,
                       custom_id="mc:apply")
    async def apply(self, interaction: discord.Interaction, _):
        if not settings.get("mc_whitelist"):
            await interaction.response.send_message("Anträge sind gerade geschlossen.", ephemeral=True)
            return
        await interaction.response.send_modal(ApplyModal())


async def decide(guild: discord.Guild, request_id: int, accept: bool) -> str:
    """Wird von Discord-Knöpfen und vom Panel genutzt."""
    new = "angenommen" if accept else "abgelehnt"
    # Atomar, damit zwei Mods denselben Antrag nicht doppelt bearbeiten
    cur = db.run("UPDATE whitelist SET status=? WHERE id=? AND status='offen'", new, request_id)
    if cur.rowcount == 0:
        return "Dieser Antrag wurde schon bearbeitet."
    row = db.one("SELECT * FROM whitelist WHERE id=?", request_id)
    note = ""
    if accept and env.get("RCON_HOST"):
        try:
            reply = await rcon(f"whitelist add {row['mc_name']}")
            note = f" Server: {reply[:200]}"
        except Exception as error:
            util.log.warning("RCON fehlgeschlagen: %s", error)
            note = " ⚠️ RCON fehlgeschlagen, bitte manuell eintragen."
    elif accept:
        note = f" Bitte auf dem Server ausführen: `whitelist add {row['mc_name']}`"
    member = guild.get_member(row["user_id"])
    if member:
        r = util.role(guild, "mc_player_role")
        try:
            if accept and util.safe_role(r):
                await member.add_roles(r, reason="Whitelist angenommen")
            await member.send(f"Dein Whitelist-Antrag für {settings.get('mc_name')} wurde {new}.")
        except discord.HTTPException:
            pass  # DMs geschlossen
    return f"Antrag von `{row['mc_name']}` {new}.{note}"


class ReviewView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def handle(self, interaction: discord.Interaction, accept: bool):
        team = set(settings.get("mod_roles"))
        if not (interaction.user.guild_permissions.manage_roles
                or any(r.id in team for r in interaction.user.roles)):
            await interaction.response.send_message("Nur das Team darf das.", ephemeral=True)
            return
        await interaction.response.defer()
        footer = interaction.message.embeds[0].footer.text
        result = await decide(interaction.guild, int(footer.split("#")[1]), accept)
        await interaction.message.edit(content=f"{result} ({interaction.user.mention})", view=None)

    @discord.ui.button(label="Annehmen", style=discord.ButtonStyle.success, custom_id="mc:accept")
    async def accept(self, interaction, _):
        await self.handle(interaction, True)

    @discord.ui.button(label="Ablehnen", style=discord.ButtonStyle.danger, custom_id="mc:deny")
    async def deny(self, interaction, _):
        await self.handle(interaction, False)


class Minecraft(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.ticks = 0

    async def cog_load(self):
        self.bot.add_view(ApplyView())
        self.bot.add_view(ReviewView())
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
        if not guild or not settings.get("mc_address"):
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

    async def post_info(self) -> bool:
        view = ApplyView() if settings.get("mc_whitelist") else discord.utils.MISSING
        return bool(await util.send(self.bot.guild, "mc_info_channel", embed=info_embed(), view=view))

    group = app_commands.Group(name="mc", description="NexoSMP")

    @group.command(name="info", description="Infos zum Minecraft-Server")
    async def info(self, interaction: discord.Interaction):
        view = ApplyView() if settings.get("mc_whitelist") else discord.utils.MISSING
        await interaction.response.send_message(embed=info_embed(), view=view)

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
