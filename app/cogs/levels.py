"""XP für Nachrichten, Rang, Rangliste, Level-Rollen."""

import random
import time

import discord
from discord import app_commands
from discord.ext import commands

from .. import db, settings, util


def level_of(xp: int) -> tuple[int, int, int]:
    """(Level, XP im Level, XP bis zum nächsten)"""
    level = 0
    while xp >= (need := 5 * level * level + 50 * level + 100):
        xp -= need
        level += 1
    return level, xp, need


class Levels(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.cooldown: dict[int, float] = {}

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or not settings.get("level_enabled"):
            return
        uid, now = message.author.id, time.monotonic()
        if now - self.cooldown.get(uid, -60) < 60:
            return
        self.cooldown[uid] = now
        row = db.one("SELECT xp FROM xp WHERE user_id=?", uid)
        old = row["xp"] if row else 0
        new = old + random.randint(15, 25)
        db.run("INSERT OR REPLACE INTO xp VALUES (?,?)", uid, new)
        level = level_of(new)[0]
        if level == level_of(old)[0]:
            return
        if settings.get("level_announce"):
            await message.channel.send(f"🎉 {message.author.mention} ist jetzt Level **{level}**!",
                                       allowed_mentions=discord.AllowedMentions(users=[message.author]))
        for line in settings.lines("level_roles"):
            need, _, name = line.partition("=")
            if need.strip().isdigit() and int(need) <= level:
                r = discord.utils.get(message.guild.roles, name=name.strip())
                if util.safe_role(r) and r not in message.author.roles:
                    await message.author.add_roles(r, reason=f"Level {level}")

    @app_commands.command(description="Dein Level")
    async def rang(self, interaction: discord.Interaction, mitglied: discord.Member | None = None):
        m = mitglied or interaction.user
        row = db.one("SELECT xp FROM xp WHERE user_id=?", m.id)
        level, have, need = level_of(row["xp"] if row else 0)
        await interaction.response.send_message(f"**{discord.utils.escape_markdown(m.display_name)}**: "
                                                f"Level {level} ({have}/{need} XP)")

    @app_commands.command(description="Die aktivsten Mitglieder")
    async def rangliste(self, interaction: discord.Interaction):
        rows = db.all("SELECT * FROM xp ORDER BY xp DESC LIMIT 10")
        text = "\n".join(f"**{i}.** <@{r['user_id']}> – Level {level_of(r['xp'])[0]}"
                         for i, r in enumerate(rows, 1))
        await interaction.response.send_message(embed=util.embed("🏆 Rangliste", text or "Noch leer."))


async def setup(bot):
    await bot.add_cog(Levels(bot))
