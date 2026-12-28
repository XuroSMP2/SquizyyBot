"""Startet Web-Panel und Bot in einem Prozess: python -m app"""

import asyncio
import logging
import signal

import discord

from . import db, env
from .bot import SquizyyBot
from .web.server import start_web


async def main() -> None:
    discord.utils.setup_logging()
    token, guild_id, password = env.get("DISCORD_TOKEN"), env.get("GUILD_ID"), env.get("PANEL_PASSWORD")
    if not token or not guild_id.isdigit():
        raise SystemExit("DISCORD_TOKEN und GUILD_ID (Zahl) müssen gesetzt sein.")
    if len(password) < 12:
        raise SystemExit("PANEL_PASSWORD muss mindestens 12 Zeichen haben.")
    db.conn()
    bot = SquizyyBot(int(guild_id))
    runner = await start_web(bot, password, int(env.get("PORT") or 8080))
    loop = asyncio.get_running_loop()
    try:  # Railway beendet mit SIGTERM
        loop.add_signal_handler(signal.SIGTERM, lambda: asyncio.create_task(bot.close()))
    except NotImplementedError:  # Windows
        pass
    try:
        async with bot:
            await bot.start(token)
    except discord.PrivilegedIntentsRequired:
        logging.critical("Im Developer Portal 'Server Members Intent' und 'Message Content Intent' aktivieren!")
        raise SystemExit(1)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
