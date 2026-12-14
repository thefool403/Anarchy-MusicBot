"""Rooms: list, join, leave."""

from __future__ import annotations

from typing import TYPE_CHECKING

from AnarchyBot.commands import CommandContext, Cooldown
from AnarchyBot.exceptions import AnarchyError

from anarchy_musicbot.commands.common import reply, require_control
from anarchy_musicbot.text import plural

if TYPE_CHECKING:
    from anarchy_musicbot.bot import MusicBot

__all__ = ["register"]


def register(bot: MusicBot) -> None:
    client, ui = bot.client, bot.ui
    ctl = Cooldown(1, 5.0)

    async def rooms_or_error(ctx: CommandContext) -> list | None:  # type: ignore[type-arg]
        try:
            return await bot.live_rooms()
        except AnarchyError:
            await reply(ctx, ui.say("I could not reach the live rooms right now. Try again in a moment."))
            return None

    @client.command("rooms", description="List the community's live rooms", cooldown=ctl)
    async def rooms(ctx: CommandContext) -> None:
        found = await rooms_or_error(ctx)
        if found is None:
            return
        if not found:
            await reply(ctx, ui.say("No live rooms are open right now."))
            return
        await reply(ctx, ui.rooms(found, set(bot.active_rooms())))

    @client.command(
        "join", description="Make the bot join a live room", usage="!join [number | room id]", cooldown=ctl
    )
    async def join(ctx: CommandContext, which: str = "") -> None:
        if not await require_control(bot, ctx):
            return
        found = await rooms_or_error(ctx)
        if found is None:
            return
        if not found:
            await reply(ctx, ui.say("No live rooms are open right now."))
            return
        which = which.strip()
        chosen = None
        if not which:
            chosen = next((r for r in found if r.thread_id == ctx.thread_id), None)
            if chosen is None and len(found) == 1:
                chosen = found[0]
        elif which.isascii() and which.isdigit():
            if len(which) <= 3:  # a position in the !rooms list
                number = int(which)
                chosen = found[number - 1] if 1 <= number <= len(found) else None
            else:  # a room id
                chosen = next((r for r in found if r.thread_id == which), None)
        if chosen is None:
            await reply(
                ctx, ui.say(f"Which room? Use {ui.cmd('rooms')} to see them, then {ui.cmd('join <number>')}.")
            )
            return
        title = chosen.title or f"room {chosen.thread_id}"
        active = bot.active_rooms()
        if chosen.thread_id in active:
            await reply(ctx, ui.say(f"I am already in {title}."))
            return
        if len(active) >= bot.settings.max_rooms:
            await reply(
                ctx, ui.say(f"I am already in as many rooms as I may be in ({bot.settings.max_rooms}).")
            )
            return
        await reply(
            ctx,
            ui.say(
                f"Joining {title}… I will tell you when I am ready (I only speak after the room says so)."
            ),
        )
        bot.start_join(chosen.thread_id, title, ctx.thread_id)

    @client.command(
        "leave",
        aliases=["salirsala"],
        description="Make the bot leave the room (clears the queue)",
        cooldown=ctl,
    )
    async def leave(ctx: CommandContext) -> None:
        room = bot.room_for(ctx.thread_id)
        if room is None:
            await reply(
                ctx,
                ui.say(
                    f"I am not in a live room. Ask a leader to run {ui.cmd('join')} (see {ui.cmd('rooms')})."
                ),
            )
            return
        if not await require_control(bot, ctx):
            return
        title = room.title
        count = await room.close(clear=True, leave=True)
        await reply(ctx, ui.say(f"I left {title} and cleared the queue ({plural(count, 'track')})."))
