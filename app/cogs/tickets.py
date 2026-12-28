"""Ticketsystem: Auswahlmenü, privater Kanal, Übernehmen, Schließen mit Transkript."""

import asyncio
import io
import time

import discord
from discord.ext import commands

from .. import db, settings, util

lock = asyncio.Lock()


def kinds() -> list[tuple[str | None, str, str]]:
    result, seen = [], set()
    for line in settings.lines("ticket_types"):
        parts = [p.strip() for p in line.split("|")]
        emoji, name, desc = (parts + ["", ""])[:3] if len(parts) > 1 else ("", parts[0], "")
        if name and name[:80] not in seen:
            seen.add(name[:80])
            result.append((emoji or None, name[:80], desc[:100]))
    return result[:25]


def is_staff(member: discord.Member) -> bool:
    staff = set(settings.get("ticket_staff"))
    return member.guild_permissions.manage_channels or any(r.id in staff for r in member.roles)


class TicketModal(discord.ui.Modal):
    subject = discord.ui.TextInput(label="Worum geht es?", style=discord.TextStyle.paragraph, max_length=900)

    def __init__(self, kind: str):
        super().__init__(title=kind[:45])
        self.kind = kind

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(await open_ticket(interaction.user, self.kind, self.subject.value))


async def open_ticket(user: discord.Member, kind: str, subject: str) -> str:
    guild = user.guild
    async with lock:  # verhindert Doppel-Tickets durch schnelles Klicken
        count = 0
        for row in db.all("SELECT id, channel_id FROM tickets WHERE user_id=? AND open=1", user.id):
            if guild.get_channel(row["channel_id"]):
                count += 1
            else:  # Kanal wurde von Hand gelöscht
                db.run("UPDATE tickets SET open=0 WHERE id=?", row["id"])
        if count >= settings.get("ticket_max"):
            return "Du hast schon genug offene Tickets."
        member_rights = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, attach_files=True, read_message_history=True)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            user: member_rights,
            guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, attach_files=True, embed_links=True,
                read_message_history=True, manage_channels=True),
        }
        for role_id in settings.get("ticket_staff"):
            if r := guild.get_role(role_id):
                overwrites[r] = member_rights
        number = db.run("INSERT INTO tickets (user_id, kind, subject, created) VALUES (?,?,?,?)",
                        user.id, kind, subject, int(time.time())).lastrowid
        try:
            ch = await guild.create_text_channel(
                f"『🎫』ticket-{number:04d}", category=util.channel(guild, "ticket_category"),
                overwrites=overwrites, reason=f"Ticket von {user}")
        except discord.HTTPException:
            db.run("DELETE FROM tickets WHERE id=?", number)
            util.log.exception("Ticket-Kanal konnte nicht erstellt werden")
            return "Ich konnte den Kanal nicht erstellen. Bitte sag dem Team Bescheid."
        db.run("UPDATE tickets SET channel_id=? WHERE id=?", ch.id, number)
    e = util.embed(f"🎫 {kind} (#{number:04d})", subject)
    await ch.send(f"{user.mention}, das Team meldet sich bald.", embed=e, view=TicketControls(),
                  allowed_mentions=discord.AllowedMentions(users=[user]))
    return f"Dein Ticket: {ch.mention}"


async def close_ticket(guild: discord.Guild, ticket_id: int, closer: str) -> bool:
    cur = db.run("UPDATE tickets SET open=0 WHERE id=? AND open=1", ticket_id)
    if cur.rowcount == 0:
        return False
    row = db.one("SELECT * FROM tickets WHERE id=?", ticket_id)
    ch = guild.get_channel(row["channel_id"])
    if ch is None:
        return True
    try:
        text = [f"Ticket #{ticket_id:04d} – {row['kind']} – geschlossen von {closer}", ""]
        async for m in ch.history(limit=2000, oldest_first=True):
            files = " ".join(a.url for a in m.attachments)
            text.append(f"[{m.created_at:%d.%m.%Y %H:%M} UTC] {m.author}: {m.clean_content} {files}")
        data = "\n".join(text).encode()[:7_000_000]
        await util.send(guild, "log_channel",
                        embed=util.embed("🎫 Ticket geschlossen", f"#{ticket_id:04d} von <@{row['user_id']}>, "
                                         f"geschlossen von {discord.utils.escape_markdown(closer)}"),
                        file=discord.File(io.BytesIO(data), f"ticket-{ticket_id:04d}.txt"))
        await ch.delete(reason=f"Ticket geschlossen von {closer}")
    except discord.HTTPException:
        db.run("UPDATE tickets SET open=1 WHERE id=?", ticket_id)
        util.log.exception("Ticket konnte nicht geschlossen werden")
        return False
    return True


class TicketControls(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Übernehmen", emoji="🙋", style=discord.ButtonStyle.primary, custom_id="ticket:claim")
    async def claim(self, interaction: discord.Interaction, _):
        if not is_staff(interaction.user):
            await interaction.response.send_message("Nur das Team darf das.", ephemeral=True)
            return
        cur = db.run("UPDATE tickets SET claimed_by=? WHERE channel_id=? AND claimed_by IS NULL",
                     interaction.user.id, interaction.channel_id)
        text = (f"{interaction.user.mention} kümmert sich um dieses Ticket." if cur.rowcount
                else "Dieses Ticket ist schon übernommen.")
        await interaction.response.send_message(text, ephemeral=not cur.rowcount)

    @discord.ui.button(label="Schließen", emoji="🔒", style=discord.ButtonStyle.danger, custom_id="ticket:close")
    async def close(self, interaction: discord.Interaction, _):
        row = db.one("SELECT * FROM tickets WHERE channel_id=? AND open=1", interaction.channel_id)
        if not row or not (is_staff(interaction.user) or interaction.user.id == row["user_id"]):
            await interaction.response.send_message("Das darfst du nicht.", ephemeral=True)
            return
        await interaction.response.send_message("Ticket wird geschlossen …")
        if not await close_ticket(interaction.guild, row["id"], str(interaction.user)):
            await interaction.followup.send("Schließen fehlgeschlagen. Fehlen mir Rechte?")


class TicketSelect(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.menu = discord.ui.Select(
            custom_id="ticket:open", placeholder="Ticket-Art wählen …",
            options=[discord.SelectOption(label=n, value=n, description=d or None, emoji=e)
                     for e, n, d in kinds()] or [discord.SelectOption(label="Support")])
        self.menu.callback = self.chosen
        self.add_item(self.menu)

    async def chosen(self, interaction: discord.Interaction):
        await interaction.response.send_modal(TicketModal(interaction.data["values"][0]))


class Tickets(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(TicketSelect())
        self.bot.add_view(TicketControls())

    async def post_panel(self) -> bool:
        e = util.embed("🎫 Support", settings.get("ticket_text"))
        return bool(await util.send(self.bot.guild, "ticket_channel", embed=e, view=TicketSelect()))


async def setup(bot):
    await bot.add_cog(Tickets(bot))
