"""Selbst wählbare Rollen per Auswahlmenü."""

import discord
from discord.ext import commands

from .. import settings, util


def choices(guild: discord.Guild) -> list[discord.Role]:
    roles = (guild.get_role(i) for i in settings.get("selfroles"))
    return [r for r in roles if util.safe_role(r)][:25]


class RoleMenu(discord.ui.View):
    """Öffnet für jede Person ein Menü mit ihren aktuellen Rollen vorausgewählt."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Rollen wählen", emoji="🎭", style=discord.ButtonStyle.primary, custom_id="roles:open")
    async def open(self, interaction: discord.Interaction, _):
        roles = choices(interaction.guild)
        if not roles:
            await interaction.response.send_message("Es sind keine Rollen wählbar.", ephemeral=True)
            return
        view = discord.ui.View(timeout=180)
        menu = discord.ui.Select(
            min_values=0, max_values=len(roles), placeholder="Deine Rollen",
            options=[discord.SelectOption(label=r.name, value=str(r.id), default=r in interaction.user.roles)
                     for r in roles])

        async def chosen(i: discord.Interaction):
            await i.response.defer()
            wanted = {int(v) for v in menu.values}
            current = choices(i.guild)  # Konfiguration kann sich geändert haben
            add = [r for r in current if r.id in wanted and r not in i.user.roles]
            remove = [r for r in current if r.id not in wanted and r in i.user.roles]
            if add:
                await i.user.add_roles(*add, reason="Selbst gewählt")
            if remove:
                await i.user.remove_roles(*remove, reason="Selbst abgewählt")
            await i.edit_original_response(content="✅ Rollen aktualisiert.", view=None)

        menu.callback = chosen
        view.add_item(menu)
        await interaction.response.send_message(view=view, ephemeral=True)


class Roles(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(RoleMenu())

    async def post_panel(self) -> bool:
        names = "\n".join(f"• {r.mention}" for r in choices(self.bot.guild))
        e = util.embed("🎭 Rollen", f"Hol dir die Rollen, die zu dir passen.\n\n{names}")
        return bool(await util.send(self.bot.guild, "selfrole_channel", embed=e, view=RoleMenu()))


async def setup(bot):
    await bot.add_cog(Roles(bot))
