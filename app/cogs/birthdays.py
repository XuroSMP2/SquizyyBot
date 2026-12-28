"""Geburtstage eintragen und automatisch gratulieren."""

import calendar
from datetime import date, datetime
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import db, settings, util

TZ = ZoneInfo("Europe/Berlin")


def today() -> date:
    return datetime.now(TZ).date()


def occurrence(day: int, month: int, year: int) -> date:
    """29.02. wird in Nicht-Schaltjahren am 28.02. gefeiert."""
    if month == 2 and day == 29 and not calendar.isleap(year):
        day = 28
    return date(year, month, day)


def next_date(day: int, month: int, ref: date) -> date:
    d = occurrence(day, month, ref.year)
    return d if d >= ref else occurrence(day, month, ref.year + 1)


def save(user_id: int, day: int, month: int, year: int | None) -> str | None:
    """Speichert; gibt bei ungültigem Datum eine Fehlermeldung zurück."""
    try:
        date(year or 2000, month, day)
    except ValueError:
        return "Dieses Datum gibt es nicht."
    if year and not 1900 <= year <= today().year - 13:
        return "Bitte ein gültiges Geburtsjahr angeben (mindestens 13 Jahre) oder weglassen."
    db.run("INSERT OR REPLACE INTO birthdays VALUES (?,?,?,?)", user_id, day, month, year)
    return None


class Birthdays(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.daily.start()

    async def cog_unload(self):
        self.daily.cancel()

    @tasks.loop(minutes=10)
    async def daily(self):
        try:
            now = datetime.now(TZ)
            if self.bot.guild and now.hour >= settings.get("birthday_hour"):
                await self.celebrate(now.date())
        except Exception:
            util.log.exception("Geburtstage fehlgeschlagen")

    @daily.before_loop
    async def before(self):
        await self.bot.wait_until_ready()

    async def celebrate(self, day: date):
        if db.kv_get("birthday_run") == day.isoformat():
            return
        guild = self.bot.guild
        r = util.role(guild, "birthday_role")
        for user_id in db.kv_get("birthday_holders", []):  # Rolle von gestern entfernen
            member = guild.get_member(user_id)
            if member and r and r in member.roles:
                try:
                    await member.remove_roles(r)
                except discord.HTTPException:
                    pass
        holders = []
        for row in db.all("SELECT * FROM birthdays"):
            member = guild.get_member(row["user_id"])
            if not member or occurrence(row["day"], row["month"], day.year) != day:
                continue
            age = f"Du wirst {day.year - row['year']}!" if row["year"] else ""
            text = settings.get("birthday_message").replace("{user}", member.mention).replace("{age}", age)
            await util.send(guild, "birthday_channel", text[:2000],
                            allowed_mentions=discord.AllowedMentions(users=[member]))
            if util.safe_role(r):
                try:
                    await member.add_roles(r, reason="Geburtstag")
                    holders.append(member.id)
                except discord.HTTPException:
                    pass
        db.kv_set("birthday_holders", holders)
        db.kv_set("birthday_run", day.isoformat())

    group = app_commands.Group(name="geburtstag", description="Geburtstage", guild_only=True)

    @group.command(name="eintragen", description="Trage deinen Geburtstag ein")
    async def add(self, interaction: discord.Interaction, tag: app_commands.Range[int, 1, 31],
                  monat: app_commands.Range[int, 1, 12], jahr: int | None = None):
        error = save(interaction.user.id, tag, monat, jahr)
        await interaction.response.send_message(error or f"🎂 Gespeichert: {tag:02d}.{monat:02d}.",
                                                ephemeral=True)

    @group.command(name="löschen", description="Lösche deinen Geburtstag")
    async def remove(self, interaction: discord.Interaction):
        db.run("DELETE FROM birthdays WHERE user_id=?", interaction.user.id)
        await interaction.response.send_message("Gelöscht.", ephemeral=True)

    @group.command(name="liste", description="Die nächsten Geburtstage")
    async def listing(self, interaction: discord.Interaction):
        ref = today()
        upcoming = sorted((next_date(r["day"], r["month"], ref), r["user_id"])
                          for r in db.all("SELECT * FROM birthdays"))[:10]
        text = "\n".join(f"**{d:%d.%m.}** <@{uid}>" for d, uid in upcoming)
        await interaction.response.send_message(
            embed=util.embed("🎂 Nächste Geburtstage", text or "Noch keine eingetragen."))


async def setup(bot):
    await bot.add_cog(Birthdays(bot))
