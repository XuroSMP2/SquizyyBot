"""Willkommen, Infos, Umfragen, Vorschläge, eigene Befehle."""

from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from .. import db, settings, util


def rules_embed() -> discord.Embed:
    text = "\n".join(f"**{i}.** {r}" for i, r in enumerate(settings.lines("rules"), 1))
    return util.embed("📜 Server-Regeln", text)


class General(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        r = util.role(member.guild, "auto_role")
        if util.safe_role(r) and not member.bot:
            try:
                await member.add_roles(r, reason="Auto-Rolle")
            except discord.HTTPException:
                util.log.exception("Auto-Rolle fehlgeschlagen")
        text = (settings.get("welcome_message").replace("{user}", member.mention)
                .replace("{streamer}", settings.get("streamer_name"))
                .replace("{server}", member.guild.name))
        if text:
            e = util.embed("👋 Willkommen!", text)
            e.set_thumbnail(url=member.display_avatar.url)
            e.set_footer(text=f"Mitglied #{member.guild.member_count}")
            await util.send(member.guild, "welcome_channel", member.mention, embed=e,
                            allowed_mentions=discord.AllowedMentions(users=[member]))

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        db.run("DELETE FROM birthdays WHERE user_id=?", member.id)
        text = settings.get("leave_message").replace("{name}", discord.utils.escape_markdown(member.display_name))
        if text:
            await util.send(member.guild, "welcome_channel", text[:2000])

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """Eigene Befehle aus dem Panel: !name"""
        if message.author.bot or not message.guild or not message.content.startswith("!"):
            return
        parts = message.content[1:].split()
        row = db.one("SELECT response FROM commands WHERE name=?", parts[0].lower()) if parts else None
        if row:
            await message.channel.send(row["response"][:2000])

    @app_commands.command(description="Zeigt alle Befehle")
    async def hilfe(self, interaction: discord.Interaction):
        cmds = sorted(self.bot.tree.get_commands(), key=lambda c: c.name)
        text = "\n".join(f"**/{c.name}** – {getattr(c, 'description', '')}" for c in cmds)
        custom = ", ".join(f"!{r['name']}" for r in db.all("SELECT name FROM commands ORDER BY name"))
        if custom:
            text += f"\n\n**Eigene Befehle:** {custom}"
        await interaction.response.send_message(embed=util.embed("Befehle", text), ephemeral=True)

    @app_commands.command(description="Alle Social-Media-Links")
    async def socials(self, interaction: discord.Interaction):
        text = "\n".join(
            f"**{k.strip()}:** {v.strip()}"
            for k, sep, v in (ln.partition("=") for ln in settings.lines("socials")) if sep
        )
        await interaction.response.send_message(
            embed=util.embed(f"{settings.get('streamer_name')} im Netz", text or "Noch keine Links."))

    @app_commands.command(description="Zeigt die Server-Regeln")
    async def regeln(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=rules_embed(), ephemeral=True)

    @app_commands.command(description="Infos über den Server")
    async def serverinfo(self, interaction: discord.Interaction):
        g = interaction.guild
        e = util.embed(g.name)
        e.add_field(name="Mitglieder", value=str(g.member_count))
        e.add_field(name="Boosts", value=str(g.premium_subscription_count))
        e.add_field(name="Erstellt", value=discord.utils.format_dt(g.created_at, "D"))
        await interaction.response.send_message(embed=e)

    @app_commands.command(description="Infos über ein Mitglied")
    async def userinfo(self, interaction: discord.Interaction, mitglied: discord.Member | None = None):
        m = mitglied or interaction.user
        e = util.embed(m.display_name)
        e.set_thumbnail(url=m.display_avatar.url)
        if m.joined_at:
            e.add_field(name="Beigetreten", value=discord.utils.format_dt(m.joined_at, "D"))
        e.add_field(name="Konto seit", value=discord.utils.format_dt(m.created_at, "D"))
        e.add_field(name="Höchste Rolle", value=m.top_role.mention)
        await interaction.response.send_message(embed=e)

    @app_commands.command(description="Startet eine Umfrage")
    @app_commands.guild_only()
    @app_commands.describe(antworten="Mit ; trennen, z. B. Ja;Nein;Vielleicht", stunden="Laufzeit")
    async def umfrage(self, interaction: discord.Interaction, frage: app_commands.Range[str, 1, 300],
                      antworten: str, stunden: app_commands.Range[int, 1, 168] = 24):
        options = [a.strip()[:55] for a in antworten.split(";") if a.strip()]
        if not 2 <= len(options) <= 10:
            await interaction.response.send_message("Bitte 2 bis 10 Antworten.", ephemeral=True)
            return
        poll = discord.Poll(question=frage, duration=timedelta(hours=stunden))
        for o in options:
            poll.add_answer(text=o)
        await interaction.response.send_message(poll=poll)

    @app_commands.command(description="Reiche einen Vorschlag ein")
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 60)
    async def vorschlag(self, interaction: discord.Interaction, text: app_commands.Range[str, 5, 1500]):
        e = util.embed("💡 Vorschlag", text)
        e.set_author(name=interaction.user.display_name, icon_url=interaction.user.display_avatar.url)
        msg = await util.send(interaction.guild, "suggest_channel", embed=e)
        if msg is None:
            await interaction.response.send_message("Vorschläge sind nicht eingerichtet.", ephemeral=True)
            return
        await interaction.response.send_message("Danke für deinen Vorschlag!", ephemeral=True)
        for emoji in ("👍", "👎"):
            await msg.add_reaction(emoji)


async def setup(bot):
    await bot.add_cog(General(bot))
