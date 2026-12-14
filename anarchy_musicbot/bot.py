"""``MusicBot``: the one object that ties settings, saved state, sources and joined rooms together."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import OrderedDict
from collections.abc import Callable, Coroutine
from importlib import resources
from typing import TYPE_CHECKING, Any, Final

from AnarchyBot import LiveRoom
from AnarchyBot.exceptions import AnarchyError, MissingDependencyError
from AnarchyBot.live import (
    RejoinCooldownError,
    RoomInterruptedError,
    RoomLimitError,
    RoomReadyTimeoutError,
)

from anarchy_musicbot.access import Access
from anarchy_musicbot.config import Settings
from anarchy_musicbot.models import Track
from anarchy_musicbot.room import RoomPlayer
from anarchy_musicbot.sources.base import MusicSource, SourceError
from anarchy_musicbot.store import Store
from anarchy_musicbot.ui import UI

if TYPE_CHECKING:
    from AnarchyBot import AsyncAnarchyClient
    from AnarchyBot.live import AudioSource, LiveRoomManager, LiveRoomSession

__all__ = ["RIGHTS_NOTE", "MusicBot"]

_LOG: Final = logging.getLogger("anarchy_musicbot")
_HELP_RETRY_SECONDS: Final = 300.0
RIGHTS_NOTE: Final = (
    "Reminder: whoever runs this bot is responsible for holding the rights to anything played here."
)
_RESULT_TTL: Final = 600.0
_MAX_REMEMBERED: Final = 500
_ROOMS_CACHE_S: Final = 5.0


def _no_note(kind: str, title: str, detail: str) -> None:
    """The default terminal hook: say nothing (tests, and runs without a console)."""


class MusicBot:
    def __init__(
        self,
        client: AsyncAnarchyClient,
        manager: LiveRoomManager,
        settings: Settings,
        store: Store,
        sources: list[MusicSource],
    ) -> None:
        self.client = client
        self.manager = manager
        self.settings = settings
        self.store = store
        self.sources = sources
        self.access = Access(settings, store)
        self.ui = UI(settings.prefix, settings.ui_mode)
        self.rooms: dict[str, RoomPlayer] = {}
        self.parked: dict[str, list[Track]] = {}  # queue of a room we lost; restored on the next join
        self.tracks_played = 0
        self._help_image: str | None = None  # the uploaded help picture's address on the Anarchy server
        self._help_failed_at = float("-inf")
        self._help_lock = asyncio.Lock()
        self.note: Callable[[str, str, str], None] = _no_note  # (kind, title, detail) for the terminal
        self.started_at = time.monotonic()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._results: OrderedDict[tuple[str, str], tuple[float, list[Track]]] = OrderedDict()
        self._rooms_cache: tuple[float, list[LiveRoom]] | None = None
        self.names: OrderedDict[str, str] = OrderedDict()  # uid -> nickname of people who wrote to us
        self.chat_people: dict[str, set[str]] = {}  # chat id -> uids seen there

    # ------------------------------------------------------------------------ helpers
    def spawn(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        """Run background work with a strong reference and logged failures."""
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and (exc := task.exception()) is not None:
            _LOG.warning("background task failed: %s", type(exc).__name__)

    async def post(self, thread_id: str, message: dict[str, Any]) -> None:
        """Send a card or line to a chat. Never raises: a failed announcement must not break playback."""
        try:
            await self.client.messages.send(thread_id, message.get("content"), embed=message.get("embed"))
        except AnarchyError as exc:
            _LOG.warning("could not post to a chat: %s", type(exc).__name__)

    async def help_image_url(self) -> str | None:
        """The help picture, uploaded to Anarchy once and reused. ``None`` when it cannot be uploaded right now."""
        if self._help_image is not None:
            return self._help_image
        if time.monotonic() - self._help_failed_at < _HELP_RETRY_SECONDS:
            return None
        async with self._help_lock:
            if self._help_image is None:
                try:
                    data = resources.files("anarchy_musicbot").joinpath("assets/help.webp").read_bytes()
                    self._help_image = (await self.client.media.upload(data)).url
                except (
                    AnarchyError,
                    OSError,
                ) as exc:  # media uploads are rate limited; the text help still works
                    self._help_failed_at = time.monotonic()
                    _LOG.warning("could not upload the help picture: %s", type(exc).__name__)
        return self._help_image

    # ------------------------------------------------------------------- people seen
    def see(self, chat_id: str, uid: str, nickname: str | None) -> None:
        self.names[uid] = nickname or self.names.get(uid, "someone")
        self.names.move_to_end(uid)
        while len(self.names) > 2000:
            self.names.popitem(last=False)
        self.chat_people.setdefault(chat_id, set()).add(uid)

    def find_person(self, chat_id: str, who: str) -> tuple[str | None, str | None]:
        """Resolve a typed name or uid among people seen in this chat -> ``(uid, error)``."""
        here = self.chat_people.get(chat_id, set())
        who = who.strip().lstrip("@")
        if who in here:
            return who, None
        matches = [uid for uid in here if self.names.get(uid, "").lower() == who.lower()]
        if len(matches) == 1:
            return matches[0], None
        if len(matches) > 1:
            return (
                None,
                f"More than one person here is called {who}: use their uid (see {self.ui.cmd('whoami')}).",
            )
        return None, (
            f"I have not seen {who} in this chat yet. They must send me a command first "
            f"(for example {self.ui.cmd('whoami')})."
        )

    # ----------------------------------------------------------------------- sources
    async def search(self, query: str, limit: int) -> list[Track]:
        found: list[Track] = []
        failures: list[str] = []
        for source in self.sources:
            try:
                found += await source.search(query, limit - len(found))
            except SourceError as exc:
                failures.append(str(exc))
            if len(found) >= limit:
                break
        if not found and failures:
            raise SourceError(failures[0])
        return found[:limit]

    async def open_track(self, track: Track, session: LiveRoomSession) -> AudioSource:
        for source in self.sources:
            if source.name == track.source:
                return await source.open(track, session)
        raise SourceError("that music source is switched off")

    def remember_results(self, chat_id: str, uid: str, tracks: list[Track]) -> None:
        self._results[(chat_id, uid)] = (time.monotonic() + _RESULT_TTL, tracks)
        self._results.move_to_end((chat_id, uid))
        while len(self._results) > _MAX_REMEMBERED:
            self._results.popitem(last=False)

    def recall_results(self, chat_id: str, uid: str) -> list[Track]:
        entry = self._results.get((chat_id, uid))
        if entry is None or entry[0] < time.monotonic():
            self._results.pop((chat_id, uid), None)
            return []
        return entry[1]

    # ------------------------------------------------------------------------- rooms
    def active_rooms(self) -> dict[str, RoomPlayer]:
        """Rooms the bot is in right now. A room it was removed from stays in ``rooms`` only to keep its queue."""
        return {room_id: room for room_id, room in self.rooms.items() if room.session.is_active}

    def room_for(self, chat_id: str) -> RoomPlayer | None:
        """The room a chat controls: its own room, a room joined from it, or the only joined room."""
        rooms = self.active_rooms()
        if (room := rooms.get(chat_id)) is not None:
            return room
        for room in rooms.values():
            if room.announce_thread == chat_id:
                return room
        return next(iter(rooms.values())) if len(rooms) == 1 else None

    async def live_rooms(self) -> list[LiveRoom]:
        """The community's live rooms, in a stable order, cached for 5 s (Anarchy allows 1 call / 3 s)."""
        now = time.monotonic()
        if self._rooms_cache is not None and now - self._rooms_cache[0] < _ROOMS_CACHE_S:
            return self._rooms_cache[1]
        rooms = sorted(await self.manager.list_rooms(), key=lambda r: (len(r.thread_id), r.thread_id))
        self._rooms_cache = (now, rooms)
        return rooms

    def start_join(self, room_id: str, title: str, announce_thread: str) -> None:
        """Join in the background: ``room.ready`` takes seconds, and the chat gets its answer when it arrives."""
        self.spawn(self._join(room_id, title, announce_thread))

    async def _join(self, room_id: str, title: str, thread: str) -> None:
        say = self.ui.say
        try:
            session = await self.manager.join(room_id)
        except RejoinCooldownError as exc:
            minutes = max(1, math.ceil(exc.remaining / 60))
            await self.post(
                thread,
                say(f"I cannot join {title}: the host removed me, so I must wait about {minutes} minute(s)."),
            )
        except RoomLimitError:
            await self.post(
                thread,
                say(
                    f"I am already in as many rooms as I may be in ({self.settings.max_rooms}). Use {self.ui.cmd('leave')} in one first."
                ),
            )
        except RoomReadyTimeoutError:
            await self.post(
                thread,
                say(f"I connected to {title} but the room never said I could speak, so I left. Try again."),
            )
        except RoomInterruptedError:
            await self.post(
                thread, say(f"I could not stay in {title}: the room changed while I was joining.")
            )
        except MissingDependencyError as exc:
            _LOG.error("a required package is missing: %s", exc)
            await self.post(
                thread,
                say("This bot is missing a package it needs for live audio. The owner must install it."),
            )
        except AnarchyError as exc:
            _LOG.warning("join failed: %s", type(exc).__name__)
            await self.post(
                thread,
                say(f"I could not join {title} right now ({type(exc).__name__}). Try again in a minute."),
            )
        else:
            await self._joined(session, title, thread)

    async def _joined(self, session: LiveRoomSession, title: str, thread: str) -> None:
        room_id = session.thread_id
        existing = self.rooms.get(room_id)
        if existing is not None and existing.session is session:
            existing.announce_thread = thread  # a rejoin after a kick: its own handler says "I am back"
            return
        room = RoomPlayer(self, session, thread, title)
        self.rooms[room_id] = room
        restored = 0
        for track in self.parked.pop(room_id, []):
            try:
                room.add(track)
                restored += 1
            except Exception:  # queue full: drop the rest
                break
        hint = (
            f"Restored {restored} saved track(s); they start now."
            if restored
            else f"{self.ui.cmd('play <song>')} to start."
        )
        await self.post(thread, self.ui.say(f"I joined {title} and I am ready. {hint} {RIGHTS_NOTE}"))

    # ------------------------------------------------------------------------ shutdown
    async def shutdown(self) -> None:
        for room in list(self.rooms.values()):
            await room.close(clear=True, leave=False)
        await self.manager.shutdown()
        tasks = [t for t in self._tasks if not t.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
