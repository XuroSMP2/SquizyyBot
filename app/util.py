import logging

import discord

from . import settings

log = logging.getLogger("squizyy")
PURPLE = discord.Color(0x9146FF)

# Rollen mit diesen Rechten werden nie automatisch oder per Knopf vergeben.
DANGEROUS = discord.Permissions(
    administrator=True, manage_guild=True, manage_roles=True, manage_channels=True,
    manage_messages=True, manage_webhooks=True, manage_nicknames=True, manage_threads=True,
    manage_expressions=True, manage_events=True, kick_members=True, ban_members=True,
    moderate_members=True, mention_everyone=True, view_audit_log=True, mute_members=True,
    deafen_members=True, move_members=True,
)


def embed(title: str, text: str = "") -> discord.Embed:
    return discord.Embed(title=title[:256], description=text[:4096] or None, color=PURPLE)


def channel(guild: discord.Guild, key: str):
    return guild.get_channel(settings.get(key) or 0)


def role(guild: discord.Guild, key: str):
    return guild.get_role(settings.get(key) or 0)


def safe_role(r: discord.Role | None) -> bool:
    """Darf der Bot diese Rolle gefahrlos selbstständig vergeben?"""
    return bool(r and r.is_assignable() and not (r.permissions.value & DANGEROUS.value))


async def send(guild: discord.Guild, key: str, *args, **kwargs):
    """Sendet in den konfigurierten Kanal; Fehler werden nur geloggt."""
    ch = channel(guild, key)
    if ch is None:
        return None
    try:
        return await ch.send(*args, **kwargs)
    except discord.HTTPException:
        log.exception("Senden in %s fehlgeschlagen", key)
        return None
