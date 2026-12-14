"""One joined live room: its queue, its player loop, its volume, and what to do when the room changes.

Built on the SDK's ``PlaybackQueue`` and ``PlaylistRunner``. The queue is edited only through the SDK's public
methods (``clear`` + ``enqueue`` for reorderings), all in one synchronous step, so the event loop never sees a
half-edited queue.
"""

from __future__ import annotations

import logging
import math
import random
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from AnarchyBot.live import (
    AudioSource,
    AudioSourceError,
    LiveRoomSession,
    LoopMode,
    PlaybackQueue,
    PlaybackResult,
    PlaybackState,
    PlaylistRunner,
    QueueItem,
    RoomState,
    Transition,
)

from anarchy_musicbot.audio import VolumeSource
from anarchy_musicbot.models import MusicItem, Track
from anarchy_musicbot.sources.base import SourceError
from anarchy_musicbot.text import fmt_duration

if TYPE_CHECKING:
    from anarchy_musicbot.bot import MusicBot

__all__ = ["RoomPlayer"]

_LOG: Final = logging.getLogger("anarchy_musicbot.room")
_MAX_FAILURES: Final = 3
_CONNECTING: Final = frozenset({RoomState.JOINING, RoomState.CONNECTING, RoomState.WAITING_READY})
_WAS_AUDIBLE: Final = frozenset({RoomState.READY, RoomState.PLAYING})
LOOP_ORDER: Final[tuple[LoopMode, ...]] = ("off", "track", "queue")


class RoomPlayer:
    def __init__(self, bot: MusicBot, session: LiveRoomSession, announce_thread: str, title: str) -> None:
        self.bot = bot
        self.session = session
        self.room_id = session.thread_id
        self.announce_thread = announce_thread
        self.title = title
        self.queue = PlaybackQueue(max_size=bot.settings.max_queue)
        self.volume = bot.store.volumes.get(self.room_id, bot.settings.default_volume)
        self.muted = False
        self.tracks_played = 0
        self._playing: MusicItem | None = None  # set once audio really flows
        self._inner: AudioSource | None = None
        self._failures = 0
        self._suspended = False
        self._closed = False
        self.runner = PlaylistRunner(
            self.queue,
            session,
            on_start=self._on_start,
            on_end=self._on_end,
            on_error=self._on_error,
        )
        self._unsubscribe = session.add_state_listener(self._on_transition)
        self.runner.start()

    # ------------------------------------------------------------------------ inspection
    def gain(self) -> float:
        return 0.0 if self.muted else self.volume / 100

    @property
    def current(self) -> Track | None:
        """The track being played or loaded right now."""
        item = self.runner.current
        return item.track if isinstance(item, MusicItem) else None

    @property
    def is_playing_audio(self) -> bool:
        return self._playing is not None

    @property
    def paused(self) -> bool:
        player = self.session.player
        return player is not None and player.state is PlaybackState.PAUSED

    @property
    def elapsed(self) -> float | None:
        position = getattr(self._inner, "position", None)
        return float(position) if isinstance(position, (int, float)) and self._playing else None

    @property
    def loop(self) -> LoopMode:
        return self.queue.loop

    @property
    def waiting(self) -> list[Track]:
        return [item.track for item in self._items() if item.track is not None]

    def _items(self) -> list[MusicItem]:
        return [item for item in self.queue.items if isinstance(item, MusicItem)]

    @property
    def busy(self) -> bool:
        return self.runner.current is not None or len(self.queue) > 0

    # --------------------------------------------------------------------------- queue
    def _make_item(self, track: Track) -> MusicItem:
        async def open_source() -> AudioSource:
            inner = await self.bot.open_track(track, self.session)
            self._inner = inner
            return VolumeSource(inner, self.gain)

        return MusicItem(open=open_source, title=track.title, track=track)

    def add(self, track: Track, *, front: bool = False) -> int:
        """Queue ``track``. Returns its 1-based place among the waiting tracks, or 0 if it starts right away.

        Raises ``PlaylistFullError`` when the queue is full.
        """
        starts_now = not self.busy
        item = self._make_item(track)
        if front and len(self.queue):
            if len(self.queue) >= self.queue.max_size:
                self.queue.enqueue(item)  # raises PlaylistFullError with the SDK's message
            self._replace([item, *self.queue.items])
            return 1
        position = self.queue.enqueue(item)
        return 0 if starts_now else position

    def _replace(self, items: Sequence[QueueItem]) -> None:
        self.queue.clear()
        for item in items[: self.queue.max_size]:
            self.queue.enqueue(item)

    def shuffle(self) -> int:
        items = list(self.queue.items)
        random.shuffle(items)
        self._replace(items)
        return len(items)

    def move(self, source: int, target: int) -> Track | None:
        items = list(self.queue.items)
        if not (1 <= source <= len(items) and 1 <= target <= len(items)):
            return None
        item = items.pop(source - 1)
        items.insert(target - 1, item)
        self._replace(items)
        return item.track if isinstance(item, MusicItem) else None

    def item_at(self, number: int) -> MusicItem | None:
        items = self._items()
        return items[number - 1] if 1 <= number <= len(items) else None

    def remove(self, item: MusicItem) -> bool:
        return self.queue.remove(item.item_id)

    def clear(self) -> int:
        return self.queue.clear()

    def cycle_loop(self, mode: str | None = None) -> LoopMode:
        if mode in LOOP_ORDER:
            self.queue.loop = mode
        else:
            self.queue.loop = LOOP_ORDER[(LOOP_ORDER.index(self.queue.loop) + 1) % len(LOOP_ORDER)]
        return self.queue.loop

    # ------------------------------------------------------------------------- playback
    async def skip(self) -> Track | None:
        skipped = self.current
        await self.runner.skip()
        return skipped

    async def stop(self) -> int:
        dropped = await self.runner.clear(stop_current=True)
        return dropped

    def pause(self) -> bool:
        if not self.is_playing_audio or self.paused:
            return False
        self.session.pause()
        return True

    def resume(self) -> bool:
        if not self.paused:
            return False
        self.session.resume()
        return True

    def set_volume(self, volume: int) -> None:
        self.volume = max(0, min(100, volume))
        self.bot.store.set_volume(self.room_id, self.volume)

    # ------------------------------------------------------------------------ callbacks
    async def _on_start(self, item: QueueItem) -> None:
        if not isinstance(item, MusicItem) or item.track is None:
            return
        self._playing = item
        self._failures = 0
        self.tracks_played += 1
        self.bot.tracks_played += 1
        self.bot.note(
            "play",
            item.track.title,
            f"{fmt_duration(item.track.duration)} - requested by {item.track.requested_by or 'someone'}",
        )
        await self.bot.post(
            self.announce_thread,
            self.bot.ui.now_playing(item.track, elapsed=0, loop=self.loop, upcoming=self.waiting[:3]),
        )

    def _on_end(self, item: QueueItem, result: PlaybackResult) -> None:
        self._playing = None
        self._inner = None

    async def _on_error(self, item: QueueItem, exc: BaseException) -> None:
        self._playing = None
        self._inner = None
        if self._closed:
            return
        self._failures += 1
        reason = (
            str(exc) if isinstance(exc, (SourceError, AudioSourceError)) else "the audio could not be played"
        )
        self.bot.note("fail", item.title or "a track", reason)
        if self._failures >= _MAX_FAILURES:
            dropped = self.queue.clear()
            self._failures = 0
            await self.bot.post(
                self.announce_thread,
                self.bot.ui.say(
                    f"I could not play {item.title or 'that track'}: {reason}. Several tracks failed in a row, "
                    f"so I cleared the queue ({dropped} track(s)). Try again later."
                ),
            )
            return
        await self.bot.post(
            self.announce_thread,
            self.bot.ui.say(f"I could not play {item.title or 'that track'}: {reason}. Skipping it."),
        )

    # ------------------------------------------------------------ room state changes
    def _on_transition(self, transition: Transition) -> None:
        old, new = transition.old, transition.new
        if self._closed:
            return
        if old in _WAS_AUDIBLE and new in _CONNECTING:
            self._suspend()
            self.bot.spawn(
                self.bot.post(
                    self.announce_thread,
                    self.bot.ui.say(f"I lost the connection to {self.title}; reconnecting."),
                )
            )
        elif new is RoomState.READY and self._suspended:
            self.bot.spawn(self._resume_after_reconnect())
        elif new is RoomState.KICKED:
            self._suspend()
            minutes = max(1, math.ceil(self.session.rejoin_available_in / 60))
            self.bot.spawn(
                self.bot.post(
                    self.announce_thread,
                    self.bot.ui.say(
                        f"The host removed me from {self.title}. I will not rejoin by myself; a leader can ask "
                        f"me back with {self.bot.ui.cmd('join')} in about {minutes} minute(s). The queue is kept."
                    ),
                )
            )
        elif new is RoomState.ENDED:
            self.bot.spawn(self._dispose(f"{self.title} ended. I left the room.", keep_queue=False))
        elif new is RoomState.FAILED:
            self.bot.spawn(self._dispose(f"I could not join (or stay in) {self.title}.", keep_queue=True))

    def _suspend(self) -> None:
        """Stop the player loop but keep the queue; the track that was playing starts over after a reconnect."""
        if self._suspended:
            return
        self._suspended = True
        interrupted = self.runner.current
        self.bot.spawn(self._stop_runner(interrupted))

    async def _stop_runner(self, interrupted: QueueItem | None) -> None:
        await self.runner.stop()
        self._playing = None
        if interrupted is not None and not self._closed:
            self._replace([interrupted, *self.queue.items])

    async def _resume_after_reconnect(self) -> None:
        if self._closed or not self._suspended:
            return
        self._suspended = False
        self.runner.start()
        await self.bot.post(self.announce_thread, self.bot.ui.say(f"I am back in {self.title}."))

    async def _dispose(self, message: str, *, keep_queue: bool) -> None:
        tracks = self.waiting
        interrupted = self.current
        await self.close(clear=not keep_queue, leave=False)
        if keep_queue:
            self.bot.parked[self.room_id] = ([interrupted] if interrupted else []) + tracks
        await self.bot.post(self.announce_thread, self.bot.ui.say(message))

    # --------------------------------------------------------------------------- close
    async def close(self, *, clear: bool = True, leave: bool = True) -> int:
        """Stop playing and forget this room. Returns how many tracks were in the queue."""
        if self._closed:
            return 0
        self._closed = True
        count = len(self.queue) + (1 if self.runner.current is not None else 0)
        self._unsubscribe()
        await self.runner.stop()
        if clear:
            self.queue.clear()
        self.bot.rooms.pop(self.room_id, None)
        if leave:
            await self.bot.manager.leave(self.room_id)
        return count
