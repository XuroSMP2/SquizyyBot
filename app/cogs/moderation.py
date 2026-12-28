"""Moderationsbefehle, AutoMod und Logs."""

import re
import time
from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from .. import db, settings, util

INVITE = re.compile(r"(discord\.gg|discord(app)?\.com/invite)/\S+", re.IGNORECASE)


def violates(text: str) -> str | None:
    if settings.get("automod_invites") and INVITE.search(text):
        return "Einladungslink"
    for word in settings.lines("automod_words"):
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text, re.IGNORECASE):
            return "verbotenes Wort"
    return None


def outranks(mod: discord.Member, target: discord.Member) -> bool:
    if target.id == mod.guild.owner_id or target.id == mod.id:
        return False
    return mod.id == mod.guild.owner_id or mod.top_role > target.top_role


class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.removed: set[int] = set()

    async def log(self, guild, title: str, text: str):
        await util.send(guild, "log_channel", embed=util.embed(title, text))

    async def automod(self, message: discord.Message):
        m = message.author
        if m.bot or not message.guild or not isinstance(m, discord.Member):
            return
        if m.guild_permissions.manage_messages or {r.id for r in m.roles} & {*settings.get("mod_roles")}:
            return
        if reason := violates(message.content):
            self.removed.add(message.id)
            try:
                await message.delete()
                await message.channel.send(f"{m.mention}, deine Nachricht wurde entfernt ({reason}).",
                                           delete_after=8,
                                           allowed_mentions=discord.AllowedMentions(users=[m]))
            except discord.HTTPException:
                return
            await self.log(message.guild, "🛡️ AutoMod", f"{m.mention}: {reason}\n{message.content[:900]}")

    @commands.Cog.listener()
    async def on_message(self, message):
        await self.automod(message)

    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        if before.content == after.content or after.author.bot or not after.guild:
            return
        await self.log(after.guild, "✏️ Nachricht bearbeitet",
                       f"{after.author.mention} in {after.channel.mention}\n"
                       f"**Vorher:** {before.content[:900]}\n**Nachher:** {after.content[:900]}")
        await self.automod(after)

    @commands.Cog.listener()
    async def on_message_delete(self, message):
        if message.id in self.removed:
            self.removed.discard(message.id)
            return
        if message.author.bot or not message.guild:
            return
        await self.log(message.guild, "🗑️ Nachricht gelöscht",
                       f"{message.author.mention} in {message.channel.mention}\n{message.content[:1500]}")

    @commands.Cog.listener()
    async def on_member_join(self, member):
        await self.log(member.guild, "➡️ Beigetreten",
                       f"{member.mention} (Konto seit {discord.utils.format_dt(member.created_at, 'R')})")

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        await self.log(member.guild, "⬅️ Verlassen", f"{member.mention} ({member})")

    async def act(self, interaction, target: discord.Member, title: str, reason: str, action):
        """Prüft die Rangfolge, führt aus, antwortet und loggt."""
        if not outranks(interaction.user, target):
            await interaction.response.send_message("Diese Person steht nicht unter dir.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            await action()
        except discord.HTTPException:
            await interaction.followup.send("Das geht nicht. Steht meine Rolle hoch genug?")
            return
        await interaction.followup.send(f"{title}: {target.mention}")
        await self.log(interaction.guild, title,
                       f"{target.mention} durch {interaction.user.mention}\nGrund: {reason}")

    @app_commands.command(description="Löscht die letzten Nachrichten")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    async def clear(self, interaction: discord.Interaction, anzahl: app_commands.Range[int, 1, 100]):
        await interaction.response.defer(ephemeral=True)
        deleted = await interaction.channel.purge(limit=anzahl)
        await interaction.followup.send(f"🧹 {len(deleted)} Nachrichten gelöscht.")

    @app_commands.command(description="Mitglied stummschalten")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    async def timeout(self, interaction: discord.Interaction, mitglied: discord.Member,
                      minuten: app_commands.Range[int, 1, 40320], grund: str = "-"):
        await self.act(interaction, mitglied, "🔇 Timeout", grund,
                       lambda: mitglied.timeout(timedelta(minutes=minuten), reason=grund))

    @app_commands.command(description="Mitglied kicken")
    @app_commands.guild_only()
    @app_commands.default_permissions(kick_members=True)
    async def kick(self, interaction: discord.Interaction, mitglied: discord.Member, grund: str = "-"):
        await self.act(interaction, mitglied, "👢 Kick", grund, lambda: mitglied.kick(reason=grund))

    @app_commands.command(description="Mitglied bannen")
    @app_commands.guild_only()
    @app_commands.default_permissions(ban_members=True)
    async def ban(self, interaction: discord.Interaction, mitglied: discord.Member, grund: str = "-"):
        await self.act(interaction, mitglied, "🔨 Ban", grund, lambda: mitglied.ban(reason=grund))

    @app_commands.command(description="Mitglied verwarnen")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    async def warn(self, interaction: discord.Interaction, mitglied: discord.Member,
                   grund: app_commands.Range[str, 1, 500]):
        async def action():
            db.run("INSERT INTO warnings (user_id, mod_id, reason, created) VALUES (?,?,?,?)",
                   mitglied.id, interaction.user.id, grund, int(time.time()))
            try:
                await mitglied.send(f"Du wurdest auf {interaction.guild.name} verwarnt: {grund}")
            except discord.HTTPException:
                pass

        await self.act(interaction, mitglied, "⚠️ Verwarnung", grund, action)

    @app_commands.command(description="Verwarnungen eines Mitglieds")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    async def warnungen(self, interaction: discord.Interaction, mitglied: discord.Member):
        rows = db.all("SELECT * FROM warnings WHERE user_id=? ORDER BY id DESC LIMIT 10", mitglied.id)
        text = "\n".join(f"<t:{r['created']}:d> {r['reason']}" for r in rows)
        await interaction.response.send_message(
            embed=util.embed(f"Verwarnungen: {mitglied.display_name}", text or "Keine."), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Moderation(bot))
