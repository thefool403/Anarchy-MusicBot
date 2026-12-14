"""Plain data: a track, and the queue item that carries it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from AnarchyBot.live import QueueItem

__all__ = ["MusicItem", "Track"]


@dataclass(frozen=True, slots=True)
class Track:
    """One playable thing. ``ref`` is a YouTube video id or a local file stem; never a URL or a path."""

    source: Literal["youtube", "local"]
    ref: str
    title: str
    channel: str | None = None
    duration: int | None = None  # seconds; None when unknown
    requested_by: str = "someone"
    requested_uid: str | None = None

    @property
    def url(self) -> str | None:
        """A link to show in chat (never opened by the bot)."""
        return f"https://www.youtube.com/watch?v={self.ref}" if self.source == "youtube" else None

    def to_json(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "ref": self.ref,
            "title": self.title,
            "channel": self.channel,
            "duration": self.duration,
        }

    @classmethod
    def from_json(cls, data: Any, *, requested_by: str = "playlist", uid: str | None = None) -> Track | None:
        """Parse a stored track; anything malformed gives ``None`` (a hand-edited file cannot crash us)."""
        if not isinstance(data, dict):
            return None
        source, ref, title = data.get("source"), data.get("ref"), data.get("title")
        if source not in ("youtube", "local") or not isinstance(ref, str) or not isinstance(title, str):
            return None
        channel, duration = data.get("channel"), data.get("duration")
        return cls(
            source=source,
            ref=ref,
            title=title,
            channel=channel if isinstance(channel, str) else None,
            duration=duration if isinstance(duration, int) and not isinstance(duration, bool) else None,
            requested_by=requested_by,
            requested_uid=uid,
        )


@dataclass(frozen=True, slots=True)
class MusicItem(QueueItem):
    """A :class:`QueueItem` of the SDK that remembers which :class:`Track` it plays."""

    track: Track | None = None
