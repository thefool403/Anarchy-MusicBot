"""What a music source is. Errors raised here carry text that is safe to show in chat."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from AnarchyBot.live import AudioSource, LiveRoomSession

    from anarchy_musicbot.models import Track

__all__ = ["MusicSource", "SourceError"]


class SourceError(Exception):
    """A search or a track failed for a reason the chat may read (never contains URLs or secrets)."""


class MusicSource(Protocol):
    name: str

    async def search(self, query: str, limit: int) -> list[Track]:
        """Find tracks by words. Raises :class:`SourceError` when the source itself is unavailable."""
        ...

    async def open(self, track: Track, session: LiveRoomSession) -> AudioSource:
        """Prepare ``track`` for playback in the format of ``session``. Raises :class:`SourceError`."""
        ...
