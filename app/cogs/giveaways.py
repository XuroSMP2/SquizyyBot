"""Verlosungen mit Teilnahme-Button."""

import random
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import db, util


class JoinView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Teilnehmen", emoji="🎉", style=discord.ButtonStyle.success, custom_id="gw:join")
    async def join(self, interaction: discord.Interaction, _):
        row = db.one("SELECT * FROM giveaways WHERE message_id=? AND done=0", interaction.message.id)
        if not row:
            await interaction.response.send_message("Diese Verlosung ist beendet.", ephemeral=True)
            return
        cur = db.run("INSERT OR IGNORE INTO entries VALUES (?,?)", row["id"], interaction.user.id)
        await interaction.response.send_message(
            "Du bist dabei! 🍀" if cur.rowcount else "Du nimmst schon teil.", ephemeral=True)


async def start(channel, prize: str, minutes: int, winners: int):
    ends = int(time.time()) + minutes * 60
    e = util.embed(f"🎉 Verlosung: {prize}", f"Gewinner: **{winners}**\nEndet <t:{ends}:R>")
    msg = await channel.send(embed=e, view=JoinView())
    db.run("INSERT INTO giveaways (channel_id, message_id, prize, winners, ends) VALUES (?,?,?,?,?)",
           channel.id, msg.id, prize, winners, ends)


class Giveaways(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(JoinView())
        self.finish.start()

    async def cog_unload(self):
        self.finish.cancel()

    @tasks.loop(seconds=30)
    async def finish(self):
        guild = self.bot.guild
        if not guild:
            return
        for g in db.all("SELECT * FROM giveaways WHERE done=0 AND ends<=?", int(time.time())):
            db.run("UPDATE giveaways SET done=1 WHERE id=?", g["id"])
            users = [r["user_id"] for r in db.all("SELECT user_id FROM entries WHERE giveaway_id=?", g["id"])
                     if guild.get_member(r["user_id"])]
            won = random.SystemRandom().sample(users, min(g["winners"], len(users)))
            ch = guild.get_channel(g["channel_id"])
            if not ch:
                continue
            names = ", ".join(f"<@{u}>" for u in won)
            text = (f"🎉 Glückwunsch {names}! Gewonnen: **{g['prize']}**" if won
                    else f"Niemand hat bei **{g['prize']}** mitgemacht.")
            try:
                await ch.send(text, allowed_mentions=discord.AllowedMentions(
                    users=[discord.Object(u) for u in won]))
            except discord.HTTPException:
                util.log.exception("Gewinner konnten nicht gemeldet werden")

    @finish.before_loop
    async def before(self):
        await self.bot.wait_until_ready()

    @app_commands.command(description="Startet eine Verlosung")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def giveaway(self, interaction: discord.Interaction, preis: app_commands.Range[str, 1, 200],
                       minuten: app_commands.Range[int, 1, 43200],
                       gewinner: app_commands.Range[int, 1, 20] = 1):
        await interaction.response.defer(ephemeral=True)
        await start(interaction.channel, preis, minuten, gewinner)
        await interaction.followup.send("Verlosung gestartet.")


async def setup(bot):
    await bot.add_cog(Giveaways(bot))
