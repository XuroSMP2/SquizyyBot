import discord
from discord import app_commands
from discord.ext import commands

from . import env
from .util import log

EXTENSIONS = ("general", "twitch", "minecraft", "tickets", "birthdays", "stats",
              "roles", "levels", "moderation", "giveaways", "setup")


class Tree(app_commands.CommandTree):
    async def on_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        log.error("Fehler in Befehl", exc_info=error)
        text = "Das hat nicht geklappt. Fehlen mir vielleicht Rechte?"
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)


class SquizyyBot(commands.Bot):
    def __init__(self, guild_id: int):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True  # AutoMod, Transkripte, !Befehle
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, help_command=None,
                         tree_cls=Tree, allowed_mentions=discord.AllowedMentions.none())
        self.guild_id = guild_id

    @property
    def guild(self) -> discord.Guild | None:
        return self.get_guild(self.guild_id)

    async def setup_hook(self) -> None:
        for name in EXTENSIONS:
            await self.load_extension(f"app.cogs.{name}")
        target = discord.Object(id=self.guild_id)
        self.tree.copy_global_to(guild=target)
        await self.tree.sync(guild=target)

    async def on_ready(self) -> None:
        log.info("Eingeloggt als %s", self.user)
        if self.guild is None:
            log.error("Der Bot ist nicht auf dem Server mit GUILD_ID=%s", env.get("GUILD_ID"))
