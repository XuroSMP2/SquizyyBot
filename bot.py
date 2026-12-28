"""Community-Bot für den Discord-Server von xCrazySquizyy."""

import json
import logging
import os
import time
from datetime import timedelta
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")
CONFIG = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
STATE_FILE = BASE / "state.json"

TWITCH_LOGIN = CONFIG["twitch_login"].lower()
TWITCH_URL = f"https://www.twitch.tv/{TWITCH_LOGIN}"
NAME = CONFIG["streamer_name"]
PURPLE = discord.Color(0x9146FF)

log = logging.getLogger("squizyy-bot")


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict) -> None:
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(STATE_FILE)


class Twitch:
    """Kleiner Client für die Twitch-Helix-API (App Access Token)."""

    def __init__(self, client_id: str, client_secret: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.token: str | None = None
        self.expires = 0.0
        self.session: aiohttp.ClientSession | None = None

    async def _refresh_token(self) -> None:
        data = {
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "grant_type": "client_credentials",
        }
        async with self.session.post("https://id.twitch.tv/oauth2/token", data=data) as r:
            r.raise_for_status()
            body = await r.json()
        self.token = body["access_token"]
        self.expires = time.time() + body["expires_in"] - 60

    async def get_stream(self, login: str) -> dict | None:
        """Gibt die Stream-Daten zurück oder None, wenn der Kanal offline ist."""
        if self.session is None:
            self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
        for attempt in range(2):
            if self.token is None or time.time() >= self.expires:
                await self._refresh_token()
            headers = {"Client-Id": self.client_id, "Authorization": f"Bearer {self.token}"}
            async with self.session.get(
                "https://api.twitch.tv/helix/streams",
                params={"user_login": login},
                headers=headers,
            ) as r:
                if r.status == 401 and attempt == 0:
                    self.token = None  # Token ungültig geworden: einmal neu holen
                    continue
                r.raise_for_status()
                data = (await r.json())["data"]
                return data[0] if data else None
        return None

    async def close(self) -> None:
        if self.session:
            await self.session.close()


def stream_embed(stream: dict) -> discord.Embed:
    embed = discord.Embed(
        title=stream.get("title") or f"{NAME} ist live!",
        url=TWITCH_URL,
        color=PURPLE,
    )
    embed.set_author(name=f"{NAME} ist jetzt live auf Twitch", url=TWITCH_URL)
    embed.add_field(name="Spiel", value=stream.get("game_name") or "Unbekannt")
    embed.add_field(name="Zuschauer", value=str(stream.get("viewer_count", 0)))
    thumb = stream.get("thumbnail_url")
    if thumb:
        thumb = thumb.replace("{width}", "1280").replace("{height}", "720")
        embed.set_image(url=f"{thumb}?t={int(time.time())}")  # Cache umgehen
    return embed


def rules_embed() -> discord.Embed:
    text = "\n".join(f"**{i}.** {rule}" for i, rule in enumerate(CONFIG["rules"], 1))
    return discord.Embed(title="📜 Server-Regeln", description=text, color=PURPLE)


class WatchButton(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Button(label="Zum Stream", url=TWITCH_URL, emoji="🔴"))


class RoleView(discord.ui.View):
    """Button, mit dem sich Mitglieder die Live-Ping-Rolle holen. Übersteht Neustarts."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Live-Ping an/aus",
        emoji="🔔",
        style=discord.ButtonStyle.primary,
        custom_id="squizyy:liveping",
    )
    async def toggle(self, interaction: discord.Interaction, _: discord.ui.Button):
        cfg = load_state().get(str(interaction.guild_id), {})
        role = interaction.guild.get_role(cfg.get("ping_role", 0))
        if role is None:
            await interaction.response.send_message(
                "Die Rolle fehlt. Ein Admin muss `/setup` ausführen.", ephemeral=True
            )
            return
        try:
            if role in interaction.user.roles:
                await interaction.user.remove_roles(role)
                msg = "Du bekommst keine Live-Pings mehr."
            else:
                await interaction.user.add_roles(role)
                msg = "Du wirst jetzt gepingt, wenn der Stream startet. 🎉"
        except discord.Forbidden:
            msg = "Ich darf die Rolle nicht vergeben. Meine Bot-Rolle muss über ihr stehen."
        await interaction.response.send_message(msg, ephemeral=True)


class SquizyyBot(commands.Bot):
    def __init__(self, twitch: Twitch):
        intents = discord.Intents.default()
        intents.members = True  # für Willkommensnachrichten
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        self.twitch = twitch

    async def setup_hook(self) -> None:
        self.add_view(RoleView())
        guild_id = os.getenv("GUILD_ID")
        if guild_id:  # sofort sichtbar auf deinem Server
            guild = discord.Object(id=int(guild_id))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()
        self.check_live.start()

    async def on_ready(self) -> None:
        log.info("Eingeloggt als %s", self.user)

    async def on_member_join(self, member: discord.Member) -> None:
        cfg = load_state().get(str(member.guild.id), {})
        channel = member.guild.get_channel(cfg.get("welcome_channel", 0))
        if channel is None:
            return
        rules = member.guild.get_channel(cfg.get("rules_channel", 0))
        text = CONFIG["welcome_message"].format(
            user=member.mention,
            streamer=NAME,
            rules=rules.mention if rules else "die Regeln",
        )
        try:
            await channel.send(text, allowed_mentions=discord.AllowedMentions(users=[member]))
        except discord.HTTPException:
            log.exception("Willkommensnachricht fehlgeschlagen")

    @tasks.loop(seconds=60)
    async def check_live(self) -> None:
        try:
            stream = await self.twitch.get_stream(TWITCH_LOGIN)
            if stream:
                await self.announce(stream)
        except Exception:  # Die Schleife darf nie sterben
            log.exception("Twitch-Abfrage fehlgeschlagen")

    @check_live.before_loop
    async def before_check(self) -> None:
        await self.wait_until_ready()

    async def announce(self, stream: dict) -> None:
        """Postet jeden Stream genau einmal pro Server."""
        state = load_state()
        for guild in self.guilds:
            cfg = state.get(str(guild.id))
            if not cfg or cfg.get("last_stream") == stream["id"]:
                continue
            channel = guild.get_channel(cfg.get("live_channel", 0))
            if channel is None:
                continue
            role = guild.get_role(cfg.get("ping_role", 0))
            content = f"{role.mention if role else ''} **{NAME}** ist live! {TWITCH_URL}".strip()
            try:
                await channel.send(
                    content,
                    embed=stream_embed(stream),
                    view=WatchButton(),
                    allowed_mentions=discord.AllowedMentions(roles=[role] if role else False),
                )
            except discord.HTTPException:
                log.exception("Live-Nachricht auf %s fehlgeschlagen", guild.name)
                continue
            cfg["last_stream"] = stream["id"]
            save_state(state)

    async def close(self) -> None:
        self.check_live.cancel()
        await self.twitch.close()
        await super().close()


bot = SquizyyBot(Twitch(os.getenv("TWITCH_CLIENT_ID", ""), os.getenv("TWITCH_CLIENT_SECRET", "")))


# ---------- Befehle für alle ----------

@bot.tree.command(description="Link zum Twitch-Kanal")
async def twitch(interaction: discord.Interaction):
    await interaction.response.send_message(f"💜 {TWITCH_URL}", view=WatchButton())


@bot.tree.command(description="Ist der Stream gerade live?")
async def live(interaction: discord.Interaction):
    await interaction.response.defer()
    try:
        stream = await bot.twitch.get_stream(TWITCH_LOGIN)
    except Exception:
        log.exception("Twitch-Abfrage fehlgeschlagen")
        await interaction.followup.send("Twitch ist gerade nicht erreichbar.")
        return
    if stream:
        await interaction.followup.send(embed=stream_embed(stream), view=WatchButton())
    else:
        await interaction.followup.send(f"{NAME} ist gerade offline. 😴")


@bot.tree.command(description="Alle Social-Media-Links")
async def socials(interaction: discord.Interaction):
    lines = [f"**{k}:** {v}" for k, v in CONFIG["socials"].items() if v]
    embed = discord.Embed(
        title=f"{NAME} im Netz", description="\n".join(lines) or "Noch keine Links.", color=PURPLE
    )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(description="Zeigt die Server-Regeln")
async def regeln(interaction: discord.Interaction):
    await interaction.response.send_message(embed=rules_embed(), ephemeral=True)


# ---------- Einrichtung und Moderation ----------

@bot.tree.command(description="Richtet Kanäle, Rolle und Panels ein")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def setup(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild
    state = load_state()
    cfg = state.setdefault(str(guild.id), {})
    read_only = {
        guild.default_role: discord.PermissionOverwrite(send_messages=False),
        guild.me: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, embed_links=True
        ),
    }
    try:
        role = guild.get_role(cfg.get("ping_role", 0)) or discord.utils.get(
            guild.roles, name="Live-Ping"
        )
        if role is None:
            role = await guild.create_role(name="Live-Ping", color=PURPLE)
        cfg["ping_role"] = role.id

        channels = {}
        for key, name in CONFIG["channels"].items():
            channel = guild.get_channel(cfg.get(f"{key}_channel", 0)) or discord.utils.get(
                guild.text_channels, name=name
            )
            if channel is None:
                channel = await guild.create_text_channel(name, overwrites=read_only)
            cfg[f"{key}_channel"] = channel.id
            channels[key] = channel
            save_state(state)

        # Panels nur einmal posten, auch wenn /setup erneut läuft
        if cfg.get("panel_channel") != channels["rules"].id:
            await channels["rules"].send(embed=rules_embed())
            await channels["rules"].send(
                "Klick auf den Button, um bei jedem Stream benachrichtigt zu werden:",
                view=RoleView(),
            )
            cfg["panel_channel"] = channels["rules"].id
            save_state(state)
    except discord.Forbidden:
        await interaction.followup.send(
            "Mir fehlen Rechte. Prüfe die Berechtigungen der Bot-Rolle und starte `/setup` erneut."
        )
        return
    mentions = ", ".join(c.mention for c in channels.values())
    await interaction.followup.send(f"✅ Fertig! Kanäle: {mentions}, Rolle: {role.mention}")


@bot.tree.command(description="Löscht die letzten Nachrichten in diesem Kanal")
@app_commands.guild_only()
@app_commands.default_permissions(manage_messages=True)
@app_commands.describe(anzahl="1 bis 100")
async def clear(interaction: discord.Interaction, anzahl: app_commands.Range[int, 1, 100]):
    await interaction.response.defer(ephemeral=True)
    try:
        deleted = await interaction.channel.purge(limit=anzahl)
    except discord.HTTPException:
        await interaction.followup.send("Löschen fehlgeschlagen. Fehlen mir Rechte?")
        return
    await interaction.followup.send(f"🧹 {len(deleted)} Nachrichten gelöscht.")


@bot.tree.command(description="Schaltet ein Mitglied vorübergehend stumm")
@app_commands.guild_only()
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(mitglied="Wen?", minuten="1 Minute bis 28 Tage", grund="Warum?")
async def timeout(
    interaction: discord.Interaction,
    mitglied: discord.Member,
    minuten: app_commands.Range[int, 1, 40320],
    grund: str = "Kein Grund angegeben",
):
    # Niemand darf Gleich- oder Höhergestellte stummschalten
    is_owner = interaction.user.id == interaction.guild.owner_id
    if not is_owner and mitglied.top_role >= interaction.user.top_role:
        await interaction.response.send_message(
            "Diese Person steht nicht unter dir.", ephemeral=True
        )
        return
    try:
        await mitglied.timeout(timedelta(minutes=minuten), reason=f"{interaction.user}: {grund}")
    except discord.HTTPException:
        await interaction.response.send_message(
            "Das geht nicht (Admin oder Rolle über meiner?).", ephemeral=True
        )
        return
    await interaction.response.send_message(
        f"🔇 {mitglied.mention} für {minuten} Min. stumm. Grund: {grund}", ephemeral=True
    )


def main() -> None:
    missing = [
        k for k in ("DISCORD_TOKEN", "TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET") if not os.getenv(k)
    ]
    if missing:
        raise SystemExit(f"Fehlt in der .env: {', '.join(missing)}")
    bot.run(os.environ["DISCORD_TOKEN"], root_logger=True)


if __name__ == "__main__":
    main()
