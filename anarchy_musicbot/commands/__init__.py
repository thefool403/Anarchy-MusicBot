"""Chat commands. ``register_all`` attaches every one of them to the bot's client."""

from __future__ import annotations

from typing import TYPE_CHECKING

from anarchy_musicbot.commands import admin, playback, rooms

if TYPE_CHECKING:
    from anarchy_musicbot.bot import MusicBot

__all__ = ["register_all"]


def register_all(bot: MusicBot) -> None:
    rooms.register(bot)
    playback.register(bot)
    admin.register(bot)
