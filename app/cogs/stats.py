"""Sprachkanäle, deren Namen Statistiken anzeigen. Discord erlaubt nur 2 Umbenennungen je 10 Minuten."""

from discord.ext import commands, tasks

from .. import settings, util


def names(guild) -> dict[str, str]:
    """Aktuelle Kanalnamen, Schlüssel = Einstellung des Kanals."""
    bots = sum(m.bot for m in guild.members)
    values = {"members": (guild.member_count or 0) - bots, "bots": bots,
              "boosts": guild.premium_subscription_count or 0}
    result = {f"stat_{k}_channel": settings.get(f"stat_{k}_name").replace("{count}", str(v))[:100]
              for k, v in values.items()}
    result["mc_voice_channel"] = "『⛏️』Online: 0"
    return result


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
        for key, name in names(guild).items():
            if key == "mc_voice_channel":
                continue  # aktualisiert das Minecraft-Modul
            ch = util.channel(guild, key)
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
