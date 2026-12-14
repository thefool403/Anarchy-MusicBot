"""Play, search, queue and sound commands."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from AnarchyBot.commands import CommandContext, Cooldown, RestText
from AnarchyBot.live import PlaylistFullError

from anarchy_musicbot.commands.common import (
    controller,
    need_room,
    nickname,
    reply,
    require_control,
)
from anarchy_musicbot.models import Track
from anarchy_musicbot.sources.base import SourceError
from anarchy_musicbot.text import clean_query, looks_like_link, parse_index, parse_volume, plural

if TYPE_CHECKING:
    from anarchy_musicbot.bot import MusicBot

__all__ = ["register", "resolve_track"]

_SEARCH_RESULTS = 8
_PLAY_LOOKS_AT = 5


async def resolve_track(bot: MusicBot, ctx: CommandContext, text: str) -> Track | None:
    """Turn what a person typed (a result number, or song words) into a track; answers the chat on failure."""
    ui = bot.ui
    query = clean_query(text)
    if not query:
        await reply(ctx, ui.say(f"Usage: {ui.cmd('play <song | number>')}"))
        return None
    picked = parse_index(query)
    if picked is not None:
        results = bot.recall_results(ctx.thread_id, ctx.author.uid)
        if not results:
            await reply(
                ctx,
                ui.say(
                    f"I have no recent search for that number. Run {ui.cmd('search <song>')} first, then {ui.cmd('play 1')}."
                ),
            )
            return None
        if picked > len(results):
            await reply(ctx, ui.say(f"That number is not in your last search (1-{len(results)})."))
            return None
        track = results[picked - 1]
    else:
        if looks_like_link(query):
            await reply(ctx, ui.say("I only play tracks I can search by name. I cannot play links."))
            return None
        try:
            found = await bot.search(query, _PLAY_LOOKS_AT)
        except SourceError as exc:
            await reply(ctx, ui.say(f"The music search could not answer right now ({exc}). Try again later."))
            return None
        if not found:
            await reply(ctx, ui.say(f'Nothing found for "{query}". Try other words.'))
            return None
        # Searches often put an hour-long mix first: take the first result that fits, refuse only if none does
        limit = bot.settings.max_track_seconds
        track = next((t for t in found if t.duration is None or t.duration <= limit), found[0])
    if track.duration is not None and track.duration > bot.settings.max_track_seconds:
        await reply(
            ctx,
            ui.say(
                f"{track.title} is longer than the {bot.settings.max_track_seconds // 60} minute track limit."
            ),
        )
        return None
    return dataclasses.replace(track, requested_by=nickname(ctx), requested_uid=ctx.author.uid)


def register(bot: MusicBot) -> None:
    client, ui = bot.client, bot.ui
    ctl = Cooldown(1, 2.0)
    slow = Cooldown(1, 3.0)

    async def add(ctx: CommandContext, text: str, *, front: bool) -> None:
        if not clean_query(
            text
        ):  # say how to use it before anything else, even when the bot is not in a room
            await reply(
                ctx,
                ui.say(
                    f"Tell me what to play: {ui.cmd('play <song>')}. "
                    f"Or {ui.cmd('search <song>')} first, then {ui.cmd('play 1')}."
                ),
            )
            return
        room = await need_room(bot, ctx)
        if room is None:
            return
        track = await resolve_track(bot, ctx, text)
        if track is None:
            return
        newest = room.waiting[-1] if room.waiting else None
        if (
            newest is not None
            and newest.ref == track.ref
            and newest.requested_uid == track.requested_uid
            and not front
        ):
            await reply(ctx, ui.say(f"{track.title} is already the newest track you added."))
            return
        try:
            position = room.add(track, front=front)
        except PlaylistFullError:
            await reply(ctx, ui.say("The queue is full. Wait for a track to finish."))
            return
        playing = room.current if position else None
        await reply(
            ctx, ui.queued(track, position, playing=playing, upcoming=room.waiting[:3] if position else [])
        )

    # ------------------------------------------------------------------ adding tracks
    @client.command(
        "play",
        aliases=["p"],
        description="Play a song by name, or a result number",
        usage="!play <song | number>",
        cooldown=slow,
    )
    async def play(ctx: CommandContext, query: RestText = "") -> None:
        await add(ctx, query, front=False)

    @client.command(
        "playnext",
        aliases=["pn"],
        description="Add a song to play next",
        usage="!playnext <song | number>",
        cooldown=slow,
    )
    async def playnext(ctx: CommandContext, query: RestText = "") -> None:
        await add(ctx, query, front=True)

    @client.command(
        "search",
        description="Search for songs (then use !play <number>)",
        usage="!search <song>",
        cooldown=slow,
    )
    async def search(ctx: CommandContext, query: RestText = "") -> None:
        text = clean_query(query)
        if not text:
            await reply(ctx, ui.say(f"Usage: {ui.cmd('search <song>')}"))
            return
        if looks_like_link(text):
            await reply(ctx, ui.say("I only play tracks I can search by name. I cannot play links."))
            return
        try:
            found = await bot.search(text, _SEARCH_RESULTS)
        except SourceError as exc:
            await reply(ctx, ui.say(f"The music search could not answer right now ({exc}). Try again later."))
            return
        if not found:
            await reply(ctx, ui.say(f'Nothing found for "{text}". Try other words.'))
            return
        bot.remember_results(ctx.thread_id, ctx.author.uid, found)
        await reply(ctx, ui.results(text, found, in_room=bot.room_for(ctx.thread_id) is not None))

    # ------------------------------------------------------------------ transport
    @client.command("pause", description="Pause the music", cooldown=ctl)
    async def pause(ctx: CommandContext) -> None:
        room = await need_room(bot, ctx)
        if room is None or not await require_control(bot, ctx):
            return
        if room.paused:
            await reply(ctx, ui.say(f"Already paused. Use {ui.cmd('resume')} to continue."))
            return
        await reply(ctx, ui.say("Paused." if room.pause() else "Nothing is playing."))

    @client.command("resume", aliases=["unpause"], description="Resume the music", cooldown=ctl)
    async def resume(ctx: CommandContext) -> None:
        room = await need_room(bot, ctx)
        if room is None or not await require_control(bot, ctx):
            return
        await reply(ctx, ui.say("Playing." if room.resume() else "Nothing is paused."))

    @client.command("skip", aliases=["s", "next"], description="Skip the current song", cooldown=ctl)
    async def skip(ctx: CommandContext) -> None:
        room = await need_room(bot, ctx)
        if room is None:
            return
        current = room.current
        if current is None or not room.is_playing_audio:
            await reply(ctx, ui.say("Nothing is playing."))
            return
        if not await require_control(bot, ctx, requester_uid=current.requested_uid):
            return
        skipped = await room.skip()
        await reply(ctx, ui.say(f"Skipped {skipped.title if skipped else 'the track'}."))

    @client.command("stop", description="Stop the music and clear the queue", cooldown=ctl)
    async def stop(ctx: CommandContext) -> None:
        room = await need_room(bot, ctx)
        if room is None or not await require_control(bot, ctx):
            return
        if not room.busy:
            await reply(ctx, ui.say("Nothing is playing."))
            return
        await room.stop()
        await reply(ctx, ui.say("Stopped and cleared the queue."))

    # ------------------------------------------------------------------ queue
    @client.command("nowplaying", aliases=["np"], description="Show the current song", cooldown=ctl)
    async def nowplaying(ctx: CommandContext) -> None:
        room = bot.room_for(ctx.thread_id)
        if room is None or room.current is None:
            await reply(ctx, ui.say("Nothing is playing."))
            return
        if not room.is_playing_audio:
            await reply(ctx, ui.say(f"Getting {room.current.title} ready…"))
            return
        await reply(
            ctx,
            ui.now_playing(
                room.current,
                elapsed=room.elapsed,
                paused=room.paused,
                loop=room.loop,
                upcoming=room.waiting[:3],
                controls=controller(bot, ctx),
            ),
        )

    @client.command(
        "queue", aliases=["q", "cola"], description="Show the queue", usage="!queue [page]", cooldown=ctl
    )
    async def queue(ctx: CommandContext, page: str = "1") -> None:
        room = bot.room_for(ctx.thread_id)
        if room is None:
            await reply(ctx, ui.say("The queue is empty."))
            return
        await reply(
            ctx,
            ui.queue(
                room.current if room.is_playing_audio else None,
                room.waiting,
                parse_index(page) or 1,
                loop=room.loop,
                paused=room.paused,
                controls=controller(bot, ctx),
            ),
        )

    @client.command(
        "remove", aliases=["rm"], description="Remove a waiting song", usage="!remove <n>", cooldown=ctl
    )
    async def remove(ctx: CommandContext, number: str = "") -> None:
        room = await need_room(bot, ctx)
        index = parse_index(number)
        if room is None:
            return
        if index is None:
            await reply(ctx, ui.say(f"Usage: {ui.cmd('remove <n>')} (see {ui.cmd('queue')})"))
            return
        item = room.item_at(index)
        if item is None or item.track is None:
            await reply(ctx, ui.say("That position is not in the queue."))
            return
        if not await require_control(bot, ctx, requester_uid=item.track.requested_uid):
            return
        room.remove(item)
        await reply(ctx, ui.say(f"Removed {item.track.title}."))

    @client.command("move", description="Move a waiting song", usage="!move <from> <to>", cooldown=ctl)
    async def move(ctx: CommandContext, source: str = "", target: str = "") -> None:
        room = await need_room(bot, ctx)
        if room is None or not await require_control(bot, ctx):
            return
        a, b = parse_index(source), parse_index(target)
        if a is None or b is None:
            await reply(ctx, ui.say(f"Usage: {ui.cmd('move <from> <to>')}"))
            return
        track = room.move(a, b)
        await reply(
            ctx,
            ui.say(
                f"Moved {track.title} to position {b}." if track else "That position is not in the queue."
            ),
        )

    @client.command("clear", description="Remove every waiting song", cooldown=ctl)
    async def clear(ctx: CommandContext) -> None:
        room = await need_room(bot, ctx)
        if room is None or not await require_control(bot, ctx):
            return
        if not room.waiting:
            await reply(ctx, ui.say("The queue is already empty."))
            return
        await reply(ctx, ui.say(f"Cleared {plural(room.clear(), 'waiting track')}."))

    @client.command("shuffle", description="Shuffle the waiting songs", cooldown=ctl)
    async def shuffle(ctx: CommandContext) -> None:
        room = await need_room(bot, ctx)
        if room is None or not await require_control(bot, ctx):
            return
        if len(room.waiting) < 2:
            await reply(ctx, ui.say("Shuffling needs at least two waiting tracks."))
            return
        await reply(ctx, ui.say(f"Shuffled {room.shuffle()} waiting tracks."))

    @client.command(
        "loop", description="Repeat: off, track or queue", usage="!loop [off|track|queue]", cooldown=ctl
    )
    async def loop(ctx: CommandContext, mode: str = "") -> None:
        room = await need_room(bot, ctx)
        if room is None or not await require_control(bot, ctx):
            return
        wanted = mode.strip().lower()
        if wanted and wanted not in ("off", "track", "queue"):
            await reply(ctx, ui.say(f"Usage: {ui.cmd('loop [off|track|queue]')}"))
            return
        await reply(ctx, ui.say(f"Loop is now {room.cycle_loop(wanted or None)}."))

    # ------------------------------------------------------------------ sound
    @client.command(
        "volume",
        aliases=["vol"],
        description="Show or set the volume (0-100)",
        usage="!volume [0-100]",
        cooldown=ctl,
    )
    async def volume(ctx: CommandContext, level: str = "") -> None:
        room = await need_room(bot, ctx)
        if room is None:
            return
        if not level.strip():
            await reply(ctx, ui.sound(room.volume, room.muted, controls=controller(bot, ctx)))
            return
        if not await require_control(bot, ctx):
            return
        value = parse_volume(level)
        if value is None:
            await reply(ctx, ui.say(f"Usage: {ui.cmd('volume [0-100]')}"))
            return
        room.set_volume(value)
        await reply(ctx, ui.say(f"Music volume set to {value}%."))

    async def step(ctx: CommandContext, delta: int) -> None:
        room = await need_room(bot, ctx)
        if room is None or not await require_control(bot, ctx):
            return
        room.set_volume(room.volume + delta)
        await reply(ctx, ui.say(f"Music volume set to {room.volume}%."))

    @client.command("volumeup", aliases=["vu"], description="Volume +10", cooldown=ctl)
    async def volumeup(ctx: CommandContext) -> None:
        await step(ctx, 10)

    @client.command("volumedown", aliases=["vd"], description="Volume -10", cooldown=ctl)
    async def volumedown(ctx: CommandContext) -> None:
        await step(ctx, -10)

    @client.command("mute", aliases=["muteaudio"], description="Mute or unmute the music", cooldown=ctl)
    async def mute(ctx: CommandContext) -> None:
        room = await need_room(bot, ctx)
        if room is None or not await require_control(bot, ctx):
            return
        room.muted = not room.muted
        await reply(ctx, ui.say("Music muted." if room.muted else "Music unmuted."))
