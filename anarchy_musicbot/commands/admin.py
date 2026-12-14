"""DJs, playlists, help, status and whoami."""

from __future__ import annotations

import dataclasses
import logging
import time
from typing import TYPE_CHECKING, Final

from AnarchyBot import __version__ as sdk_version
from AnarchyBot.commands import CommandContext, Cooldown, RestText
from AnarchyBot.exceptions import AnarchyError
from AnarchyBot.live import PlaylistFullError

from anarchy_musicbot import OPEN_SOURCE_LINE, REPO_URL, __version__
from anarchy_musicbot.access import refusal_text
from anarchy_musicbot.commands.common import controller, need_room, nickname, reply, role_name
from anarchy_musicbot.commands.playback import resolve_track
from anarchy_musicbot.store import (
    MAX_DJS,
    MAX_PLAYLIST_TRACKS,
    MAX_PLAYLISTS,
    MODES,
    Playlist,
    normalize_playlist_name,
)
from anarchy_musicbot.text import clip, fmt_duration, plural
from anarchy_musicbot.ui import Card

if TYPE_CHECKING:
    from anarchy_musicbot.bot import MusicBot

__all__ = ["register"]

_LOG: Final = logging.getLogger("anarchy_musicbot.help")

MODE_HELP: Final = {
    "everyone": "everyone (leaders, curators, DJs and owners)",
    "dj": "dj (owners and the DJ list)",
    "admin": "admin (owners only)",
}
NOT_OWNER: Final = (
    "Only this bot's owners can do that. (Community leaders are not owners unless AGENT_IS_ADMIN is on "
    "or their uid is in ANARCHY_OWNER_IDS.)"
)


def register(bot: MusicBot) -> None:
    client, ui = bot.client, bot.ui
    ctl = Cooldown(1, 3.0)

    def is_owner(ctx: CommandContext) -> bool:
        return bot.access.is_owner(ctx.author.uid, ctx.author.role)

    # ------------------------------------------------------------------ who is around
    @client.on("message")
    def remember_people(event) -> None:  # type: ignore[no-untyped-def]
        author = event.message.author
        bot.see(event.thread_id, author.uid, author.nickname)

    # ----------------------------------------------------------------------- djs
    @client.group("djs", description="This chat's DJs and music mode", usage="!djs list|add|remove|mode")
    async def djs(ctx: CommandContext) -> None:
        await reply(
            ctx,
            ui.say(
                f"Usage: {ui.cmd('djs list')} · {ui.cmd('djs add <user>')} · {ui.cmd('djs remove <user>')} · {ui.cmd('djs mode [everyone|dj|admin]')}"
            ),
        )

    @djs.command("list", cooldown=ctl)
    async def djs_list(ctx: CommandContext) -> None:
        prefs = bot.store.prefs(ctx.thread_id)
        names = ", ".join(bot.names.get(uid, uid[:8]) for uid in prefs.djs) or "none"
        await reply(
            ctx,
            ui.render(
                Card("DJs in this chat", [f"Music controls: {MODE_HELP[prefs.mode]}", f"DJs: {names}"])
            ),
        )

    @djs.command("add", cooldown=ctl)
    async def djs_add(ctx: CommandContext, who: RestText = "") -> None:
        if not is_owner(ctx):
            await reply(ctx, ui.say(NOT_OWNER))
            return
        uid, error = bot.find_person(ctx.thread_id, who)
        if uid is None:
            await reply(ctx, ui.say(error or f"Usage: {ui.cmd('djs add <user>')}"))
            return
        name = bot.names.get(uid, who)
        if uid in bot.store.prefs(ctx.thread_id).djs:
            await reply(ctx, ui.say(f"{name} is already a DJ here."))
        elif bot.store.add_dj(ctx.thread_id, uid):
            await reply(ctx, ui.say(f"{name} is now a DJ in this chat."))
        else:
            await reply(ctx, ui.say(f"This chat has the most DJs it can have ({MAX_DJS}). Remove one first."))

    @djs.command("remove", cooldown=ctl)
    async def djs_remove(ctx: CommandContext, who: RestText = "") -> None:
        if not is_owner(ctx):
            await reply(ctx, ui.say(NOT_OWNER))
            return
        prefs = bot.store.prefs(ctx.thread_id)
        uid, error = bot.find_person(ctx.thread_id, who)
        if uid is None:  # a DJ who left the chat's seen list can still be removed by uid or by name
            uid = next(
                (
                    d
                    for d in prefs.djs
                    if d == who.strip() or bot.names.get(d, "").lower() == who.strip().lower()
                ),
                None,
            )
        if uid is None:
            await reply(ctx, ui.say(error or f"Usage: {ui.cmd('djs remove <user>')}"))
            return
        name = bot.names.get(uid, who)
        removed = bot.store.remove_dj(ctx.thread_id, uid)
        await reply(
            ctx,
            ui.say(
                f"{name} is no longer a DJ in this chat."
                if removed
                else f"{name} is not on this chat's DJ list."
            ),
        )

    @djs.command("mode", cooldown=ctl)
    async def djs_mode(ctx: CommandContext, mode: str = "") -> None:
        wanted = mode.strip().lower()
        if not wanted:
            await reply(
                ctx,
                ui.say(
                    f"Music controls in this chat: {MODE_HELP[bot.access.mode(ctx.thread_id)]}. Owners: {ui.cmd('djs mode everyone|dj|admin')}"
                ),
            )
            return
        if not is_owner(ctx):
            await reply(ctx, ui.say(NOT_OWNER))
            return
        if wanted not in MODES:
            await reply(ctx, ui.say(f"Usage: {ui.cmd('djs mode everyone|dj|admin')}"))
            return
        bot.store.set_mode(ctx.thread_id, wanted)  # type: ignore[arg-type]
        await reply(ctx, ui.say(f"Music controls in this chat are now: {MODE_HELP[wanted]}."))

    # ------------------------------------------------------------------- playlists
    @client.group(
        "playlist",
        aliases=["pl"],
        description="Bot-wide playlists",
        usage="!playlist create|list|add|view|play|delete",
    )
    async def playlist(ctx: CommandContext) -> None:
        await reply(
            ctx,
            ui.say(
                f"Usage: {ui.cmd('playlist create <name>')} · list · add <name> <song|number|current> · view <name> · play <name> · delete <name>"
            ),
        )

    def lookup(name: str) -> tuple[str | None, Playlist | None]:
        key = normalize_playlist_name(name)
        return key, (bot.store.playlists.get(key) if key else None)

    @playlist.command("create", cooldown=ctl)
    async def pl_create(ctx: CommandContext, name: str = "") -> None:
        key = normalize_playlist_name(name)
        if key is None:
            await reply(ctx, ui.say("A playlist name is one word: 1-32 letters, digits, _ or -."))
        elif key in bot.store.playlists:
            await reply(ctx, ui.say(f"A playlist called {key} already exists."))
        elif len(bot.store.playlists) >= MAX_PLAYLISTS:
            await reply(ctx, ui.say(f"This bot already has {MAX_PLAYLISTS} playlists."))
        else:
            bot.store.playlists[key] = Playlist(owner_uid=ctx.author.uid)
            bot.store.save()
            await reply(
                ctx, ui.say(f"Created playlist {key}. Add songs with {ui.cmd(f'playlist add {key} <song>')}.")
            )

    @playlist.command("list", cooldown=ctl)
    async def pl_list(ctx: CommandContext) -> None:
        if not bot.store.playlists:
            await reply(ctx, ui.say("There are no playlists yet."))
            return
        lines = [
            f"{name} ({plural(len(p.tracks), 'track')})" for name, p in list(bot.store.playlists.items())[:20]
        ]
        await reply(ctx, ui.render(Card(f"Playlists ({len(bot.store.playlists)})", lines)))

    def may_change(ctx: CommandContext, pl: Playlist) -> bool:
        return pl.owner_uid == ctx.author.uid or controller(bot, ctx)

    @playlist.command("add", cooldown=ctl)
    async def pl_add(ctx: CommandContext, name: str = "", what: RestText = "") -> None:
        key, pl = lookup(name)
        if pl is None or key is None:
            await reply(
                ctx,
                ui.say(
                    f"No playlist called {name or '?'}. Create it with {ui.cmd('playlist create <name>')}."
                ),
            )
            return
        if not may_change(ctx, pl):
            await reply(ctx, ui.say("Only the creator or staff can change that playlist."))
            return
        if len(pl.tracks) >= MAX_PLAYLIST_TRACKS:
            await reply(ctx, ui.say(f"That playlist is full ({MAX_PLAYLIST_TRACKS} tracks)."))
            return
        if what.strip().lower() == "current":
            room = bot.room_for(ctx.thread_id)
            if room is None or room.current is None:
                await reply(ctx, ui.say("Nothing is playing."))
                return
            track = room.current
        else:
            resolved = await resolve_track(bot, ctx, what)
            if resolved is None:
                return
            track = resolved
        pl.tracks.append(dataclasses.replace(track, requested_by="playlist", requested_uid=None))
        bot.store.save()
        await reply(ctx, ui.say(f"Added {track.title} to {key} ({plural(len(pl.tracks), 'track')})."))

    @playlist.command("view", cooldown=ctl)
    async def pl_view(ctx: CommandContext, name: str = "") -> None:
        key, pl = lookup(name)
        if pl is None or key is None:
            await reply(ctx, ui.say(f"No playlist called {name or '?'}."))
            return
        lines = [
            f"{n}. {clip(t.title, 70)} · {fmt_duration(t.duration)}" for n, t in enumerate(pl.tracks[:10], 1)
        ]
        if len(pl.tracks) > 10:
            lines.append(f"+{len(pl.tracks) - 10} more")
        await reply(
            ctx, ui.render(Card(f"Playlist {key} ({plural(len(pl.tracks), 'track')})", lines or ["Empty."]))
        )

    @playlist.command("play", cooldown=ctl)
    async def pl_play(ctx: CommandContext, name: str = "") -> None:
        key, pl = lookup(name)
        if pl is None or key is None:
            await reply(ctx, ui.say(f"No playlist called {name or '?'}."))
            return
        room = await need_room(bot, ctx)
        if room is None:
            return
        added = 0
        for track in pl.tracks:
            try:
                room.add(dataclasses.replace(track, requested_by=nickname(ctx), requested_uid=ctx.author.uid))
            except PlaylistFullError:
                break
            added += 1
        await reply(
            ctx,
            ui.say(f"Queued {added} track(s) from {key}." if added else f"Nothing was queued from {key}."),
        )

    @playlist.command("delete", cooldown=ctl)
    async def pl_delete(ctx: CommandContext, name: str = "") -> None:
        key, pl = lookup(name)
        if pl is None or key is None:
            await reply(ctx, ui.say(f"No playlist called {name or '?'}."))
            return
        if not may_change(ctx, pl):
            await reply(ctx, ui.say("Only the creator or staff can change that playlist."))
            return
        del bot.store.playlists[key]
        bot.store.save()
        await reply(ctx, ui.say(f"Deleted playlist {key}."))

    # ------------------------------------------------------------------------- info
    @client.command(
        "help",
        aliases=["h", "commands"],
        description="List the commands",
        usage="!help [command]",
        cooldown=ctl,
    )
    async def help_command(ctx: CommandContext, topic: str = "") -> None:
        c = ui.cmd
        if topic.strip():
            line = HELP_LINES.get(topic.strip().lower().removeprefix(ui.prefix))
            await reply(
                ctx,
                ui.say(
                    line.replace("!", ui.prefix)
                    if line
                    else f"I do not have a command called {topic}. Try {c('help')}."
                ),
            )
            return
        if (
            bot.settings.help_image and ui.prefix == "!"
        ):  # the picture shows "!", so only use it with that prefix
            image = await bot.help_image_url()
            if image is not None:
                try:
                    await ctx.reply(image=image)  # just the picture
                    return
                except AnarchyError as exc:
                    _LOG.warning("could not send the help picture: %s", type(exc).__name__)
        lines = [
            f"Play: {c('play <song>')} · {c('search <song>')} · {c('playnext <song>')}",
            f"Queue: {c('queue')} · {c('np')} · {c('remove <n>')} · {c('move <a> <b>')} · {c('clear')}",
            f"DJs (leaders, curators and listed DJs): {c('pause')} · {c('resume')} · {c('skip')} · {c('stop')} · {c('shuffle')} · {c('loop')}",
            f"Sound: {c('volume [0-100]')} · {c('volumeup')} · {c('volumedown')} · {c('mute')}",
            f"Rooms: {c('rooms')} · {c('join [n]')} · {c('leave')}",
            f"More: {c('playlist')} · {c('djs')} · {c('status')} · {c('whoami')} · {c('help <command>')}",
        ]
        await reply(ctx, ui.render(Card("Anarchy MusicBot", lines)))

    @client.command("status", description="Show how the bot is doing", cooldown=ctl)
    async def status(ctx: CommandContext) -> None:
        up = int(time.monotonic() - bot.started_at)
        days, rest = divmod(up, 86400)
        lines = [
            f"Uptime: {days}d {rest // 3600}h {rest % 3600 // 60}m",
            f"Rooms joined: {len(bot.active_rooms())} / {bot.settings.max_rooms}",
            f"Tracks played since start: {bot.tracks_played}",
            "Sources: " + ", ".join(s.name for s in bot.sources),
            f"Music controls here: {MODE_HELP[bot.access.mode(ctx.thread_id)]}",
            f"Version: {__version__} (AnarchyBot SDK {sdk_version})",
            f"{OPEN_SOURCE_LINE}: {REPO_URL}",
        ]
        await reply(ctx, ui.render(Card("Status", lines, link=REPO_URL)))

    @client.command("whoami", description="Show your uid and role", cooldown=ctl)
    async def whoami(ctx: CommandContext) -> None:
        author = ctx.author
        owner = "yes" if is_owner(ctx) else "no"
        lines = [
            f"Name: {nickname(ctx)}",
            f"Uid: {author.uid}",
            f"Role: {role_name(author.role)}",
            f"Bot owner: {owner}",
            f"Can control music here: {'yes' if controller(bot, ctx) else 'no'}",
        ]
        if owner == "no":
            lines.append(refusal_text(bot.access.mode(ctx.thread_id)))
        await reply(ctx, ui.render(Card("Who you are", lines)))


HELP_LINES: Final = {
    "play": "!play <song words | number> - search and queue a song. After !search you can use !play 3. Anyone can use it. Links are not played.",
    "playnext": "!playnext <song | number> - like !play, but the song plays next.",
    "search": "!search <song words> - show up to 8 results, then !play <number>.",
    "pause": "!pause - pause the music (DJs).",
    "resume": "!resume - continue the music (DJs).",
    "skip": "!skip - skip the current song (DJs, or the person who added it).",
    "stop": "!stop - stop and clear the queue; the bot stays in the room (DJs).",
    "queue": "!queue [page] - show the waiting songs, 5 per page.",
    "np": "!np - show the current song and how far it is.",
    "remove": "!remove <n> - remove waiting song n (DJs, or the person who added it).",
    "move": "!move <from> <to> - reorder the queue (DJs).",
    "clear": "!clear - remove all waiting songs (DJs).",
    "shuffle": "!shuffle - shuffle the waiting songs (DJs).",
    "loop": "!loop [off|track|queue] - repeat mode; no argument cycles through them (DJs).",
    "volume": "!volume [0-100] - show or set the volume. It never goes above the original loudness (DJs to set).",
    "mute": "!mute - mute or unmute the music (DJs).",
    "rooms": "!rooms - list the community's live rooms.",
    "join": "!join [number | room id] - make the bot join a live room (DJs). Without a number it joins the room you are typing in.",
    "leave": "!leave - leave the room and clear the queue (DJs).",
    "djs": "!djs list | add <user> | remove <user> | mode [everyone|dj|admin] - who may control the music in this chat (owners change it).",
    "playlist": "!playlist create|list|add|view|play|delete <name> - shared playlists.",
    "status": "!status - uptime, rooms and tracks played.",
    "whoami": "!whoami - your uid and role (the owner puts their uid in ANARCHY_OWNER_IDS).",
}
