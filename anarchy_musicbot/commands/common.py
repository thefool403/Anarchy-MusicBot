"""Checks every command shares: which room, and may this person do that."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from AnarchyBot.commands import CommandContext

from anarchy_musicbot.access import refusal_text

if TYPE_CHECKING:
    from anarchy_musicbot.bot import MusicBot
    from anarchy_musicbot.room import RoomPlayer

__all__ = ["controller", "need_room", "nickname", "reply", "require_control", "role_name"]

NOT_IN_ROOM = "I am not in a live room. Ask a leader to run {join} (see {rooms})."


def nickname(ctx: CommandContext) -> str:
    return ctx.author.nickname or "someone"


def role_name(role: int | None) -> str:
    return {100: "Agent", 101: "leader", 102: "curator"}.get(role, "member") if role is not None else "member"


async def reply(ctx: CommandContext, message: dict[str, Any]) -> None:
    await ctx.reply(message.get("content"), embed=message.get("embed"))


async def need_room(bot: MusicBot, ctx: CommandContext) -> RoomPlayer | None:
    """The room this chat controls, or an answer explaining there is none."""
    room = bot.room_for(ctx.thread_id)
    if room is None:
        await reply(ctx, bot.ui.say(NOT_IN_ROOM.format(join=bot.ui.cmd("join"), rooms=bot.ui.cmd("rooms"))))
    return room


def controller(bot: MusicBot, ctx: CommandContext, *, requester_uid: str | None = None) -> bool:
    """May this person use the sensitive controls here? (the rule lives in ``access.py``)."""
    return bot.access.can_control(ctx.thread_id, ctx.author.uid, ctx.author.role, requester_uid=requester_uid)


async def require_control(bot: MusicBot, ctx: CommandContext, *, requester_uid: str | None = None) -> bool:
    if controller(bot, ctx, requester_uid=requester_uid):
        return True
    await reply(ctx, bot.ui.say(refusal_text(bot.access.mode(ctx.thread_id))))
    return False
