"""Live-Benachrichtigungen über die Twitch-Helix-API."""

import time

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import db, env, settings, util


class TwitchAPI:
    def __init__(self, client_id: str, client_secret: str):
        self.client_id, self.client_secret = client_id, client_secret
        self.token, self.expires, self.session = None, 0.0, None

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    async def get_stream(self, login: str) -> dict | None:
        if self.session is None:
            self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
        for attempt in range(2):
            if self.token is None or time.time() >= self.expires:
                async with self.session.post("https://id.twitch.tv/oauth2/token", data={
                    "client_id": self.client_id, "client_secret": self.client_secret,
                    "grant_type": "client_credentials",
                }) as r:
                    r.raise_for_status()
                    body = await r.json()
                self.token, self.expires = body["access_token"], time.time() + body["expires_in"] - 60
            async with self.session.get(
                "https://api.twitch.tv/helix/streams", params={"user_login": login},
                headers={"Client-Id": self.client_id, "Authorization": f"Bearer {self.token}"},
            ) as r:
                if r.status == 401 and attempt == 0:
                    self.token = None
                    continue
                r.raise_for_status()
                data = (await r.json())["data"]
                return data[0] if data else None
        return None

    async def close(self):
        if self.session:
            await self.session.close()


def url() -> str:
    return f"https://www.twitch.tv/{settings.get('twitch_login').lower()}"


def stream_embed(stream: dict) -> discord.Embed:
    e = util.embed(stream.get("title") or "Live!")
    e.url = url()
    e.set_author(name=f"{settings.get('streamer_name')} ist live auf Twitch", url=url())
    e.add_field(name="Spiel", value=stream.get("game_name") or "Unbekannt")
    e.add_field(name="Zuschauer", value=str(stream.get("viewer_count", 0)))
    if thumb := stream.get("thumbnail_url"):
        thumb = thumb.replace("{width}", "1280").replace("{height}", "720")
        e.set_image(url=f"{thumb}?t={int(time.time())}")
    return e


class WatchButton(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Button(label="Zum Stream", url=url(), emoji="🔴"))


class Twitch(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.api = TwitchAPI(env.get("TWITCH_CLIENT_ID"), env.get("TWITCH_CLIENT_SECRET"))
        self.status = None  # zuletzt gesetzter Bot-Status

    async def cog_load(self):
        if self.api.configured:
            self.check.start()
        else:
            util.log.warning("Twitch-Zugangsdaten fehlen: keine Live-Benachrichtigungen.")

    async def cog_unload(self):
        self.check.cancel()
        await self.api.close()

    @tasks.loop(seconds=60)
    async def check(self):
        try:
            if not self.bot.guild:
                return
            stream = await self.api.get_stream(settings.get("twitch_login").lower())
            await self.show_status(bool(stream))
            if stream and settings.get("twitch_enabled"):
                await self.announce(stream)
        except Exception:
            util.log.exception("Twitch-Abfrage fehlgeschlagen")

    @check.before_loop
    async def before(self):
        await self.bot.wait_until_ready()

    async def show_status(self, live: bool):
        """„Schaut zu: … ist LIVE“, solange der Stream läuft; sonst kein Status."""
        text = settings.get("live_status").replace("{streamer}", settings.get("streamer_name"))[:128]
        wanted = text if live else ""
        if wanted == self.status:
            return
        activity = discord.Activity(type=discord.ActivityType.watching, name=wanted) if wanted else None
        await self.bot.change_presence(activity=activity)
        self.status = wanted

    @commands.Cog.listener()
    async def on_ready(self):
        self.status = None  # nach neuer Verbindung erneut setzen

    async def announce(self, stream: dict):
        if db.kv_get("last_stream") == stream["id"]:
            return
        guild = self.bot.guild
        r = util.role(guild, "live_role")
        text = (settings.get("live_message").replace("{streamer}", settings.get("streamer_name"))
                .replace("{url}", url()))
        if r:
            text = f"{r.mention} {text}"
        sent = await util.send(guild, "live_channel", text[:2000], embed=stream_embed(stream),
                               view=WatchButton(),
                               allowed_mentions=discord.AllowedMentions(roles=[r] if r else False))
        if sent:
            db.kv_set("last_stream", stream["id"])

    @app_commands.command(description="Link zum Twitch-Kanal")
    async def twitch(self, interaction: discord.Interaction):
        await interaction.response.send_message(f"💜 {url()}", view=WatchButton())

    @app_commands.command(description="Ist der Stream gerade live?")
    async def live(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if not self.api.configured:
            await interaction.followup.send("Die Twitch-Anbindung ist nicht eingerichtet.")
            return
        try:
            stream = await self.api.get_stream(settings.get("twitch_login").lower())
        except Exception:
            util.log.exception("Twitch-Abfrage fehlgeschlagen")
            await interaction.followup.send("Twitch ist gerade nicht erreichbar.")
            return
        if stream:
            await interaction.followup.send(embed=stream_embed(stream), view=WatchButton())
        else:
            await interaction.followup.send(f"{settings.get('streamer_name')} ist gerade offline. 😴")


async def setup(bot):
    await bot.add_cog(Twitch(bot))
