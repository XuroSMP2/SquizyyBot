"""Sprachkanäle, deren Namen Statistiken anzeigen. Discord erlaubt nur 2 Umbenennungen je 10 Minuten."""

from discord.ext import commands, tasks

from .. import settings, util


class Stats(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.update.start()

    async def cog_unload(self):
        self.update.cancel()

    @tasks.loop(minutes=10)
    async def update(self):
        guild = self.bot.guild
        if not guild or not settings.get("stats_enabled"):
            return
        bots = sum(m.bot for m in guild.members)
        values = {"members": guild.member_count - bots, "bots": bots,
                  "boosts": guild.premium_subscription_count}
        for key, value in values.items():
            ch = util.channel(guild, f"stat_{key}_channel")
            name = settings.get(f"stat_{key}_name").replace("{count}", str(value))[:100]
            if ch and name and ch.name != name:
                try:
                    await ch.edit(name=name)
                except Exception:
                    util.log.exception("Stats-Kanal %s fehlgeschlagen", key)

    @update.before_loop
    async def before(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Stats(bot))
