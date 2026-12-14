"""The chat UI: small "cards" (bold title, a rule, ``▸`` lines), as plain text or as an Anarchy embed.

Every builder returns keyword arguments for ``ctx.reply(...)`` / ``messages.send(...)``. Text is limited to the
2000 characters Anarchy allows. The bot only ever says "Now playing" for a track that is really playing.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from AnarchyBot import Embed

from anarchy_musicbot.models import Track
from anarchy_musicbot.text import clip, fmt_duration, plural

if TYPE_CHECKING:
    from AnarchyBot import LiveRoom

__all__ = ["NEXT_SHOWN", "PER_PAGE", "UI", "Card"]

NEXT_SHOWN: Final = 3
PER_PAGE: Final = 5
_RULE: Final = "────────────────────"
_LIMIT: Final = 2000
_COLOR: Final = "#5865F2"


@dataclass(slots=True)
class Card:
    title: str
    lines: list[str] = field(default_factory=list)
    footer: str | None = None
    link: str | None = None
    """An https address the card points to: the title becomes a link (embed) or a ``Link:`` line (text)."""


class UI:
    def __init__(self, prefix: str = "!", mode: str = "text") -> None:
        self.prefix = prefix
        self.mode = mode

    # ---------------------------------------------------------------------------- rendering
    def render(self, card: Card) -> dict[str, Any]:
        if self.mode == "embed":
            body = "\n".join(f"▸ {line}" for line in card.lines) or None
            return {
                "embed": Embed(
                    title=clip(card.title, 256),
                    description=clip_text(body, 2000) if body else None,
                    url=card.link,
                    color=_COLOR,
                ).set_footer(clip(card.footer, 200) if card.footer else None)
            }
        parts = [f"**{card.title}**", _RULE, *(f"▸ {line}" for line in card.lines)]
        if card.link:
            parts.append(f"▸ Link: {card.link}")
        if card.footer:
            parts.append(card.footer)
        return {"content": clip_text("\n".join(parts), _LIMIT)}

    def say(self, text: str) -> dict[str, Any]:
        """A one-line answer (no card)."""
        return {"content": clip_text(text, _LIMIT)}

    def cmd(self, text: str) -> str:
        return f"{self.prefix}{text}"

    def controls(self, *names: str) -> str:
        return "Controls: " + " · ".join(self.cmd(n) for n in names)

    # ------------------------------------------------------------------------------ cards
    def now_playing(
        self,
        track: Track,
        *,
        elapsed: float | None = None,
        paused: bool = False,
        loop: str = "off",
        upcoming: Sequence[Track] = (),
        controls: bool = True,
    ) -> dict[str, Any]:
        length = fmt_duration(track.duration)
        lines = [track_line(track)]
        if track.channel:
            lines.append(f"Channel: {track.channel}")
        lines.append(
            f"Length: {fmt_duration(elapsed)} / {length}" if elapsed is not None else f"Length: {length}"
        )
        lines.append(f"Requested by: {track.requested_by}")
        if loop != "off":
            lines.append(f"Loop: {loop}")
        lines.append(self._next(upcoming))
        if controls:
            first = "resume" if paused else "pause"
            lines.append(self.controls(first, "skip", "loop", "shuffle", "stop"))
        else:
            lines.append("Only leaders, curators and DJs can use the controls.")
        return self.render(Card("Paused" if paused else "Now playing", lines, link=track.url))

    def queued(
        self, track: Track, position: int, *, playing: Track | None, upcoming: Sequence[Track]
    ) -> dict[str, Any]:
        """``position`` is 1-based among the waiting tracks (1 = next up)."""
        lines = [
            track_line(track),
            f"Length: {fmt_duration(track.duration)} · Requested by: {track.requested_by}",
        ]
        if playing is not None:
            lines.append(f"Now playing: {playing.title}")
            lines.append(f"Position: {position} in the queue")
        else:
            lines.append("Starting in a few seconds…")
        if upcoming:
            lines.append(self._next(upcoming))
        return self.render(
            Card(f"Queued #{position}" if playing is not None else "Queued", lines, link=track.url)
        )

    def queue(
        self,
        current: Track | None,
        waiting: Sequence[Track],
        page: int,
        *,
        loop: str,
        paused: bool,
        controls: bool,
    ) -> dict[str, Any]:
        if current is None and not waiting:
            return self.render(
                Card(
                    "Queue",
                    ["Nothing is playing and the queue is empty."],
                    f"▸ Add a song: {self.cmd('play <song>')}",
                )
            )
        pages = max(1, -(-len(waiting) // PER_PAGE))
        page = min(max(1, page), pages)
        lines: list[str] = []
        if current is not None:
            lines.append(
                f"{'Paused' if paused else 'Now'}: {current.title} · {fmt_duration(current.duration)}"
            )
        else:
            lines.append("Nothing is playing.")
        start = (page - 1) * PER_PAGE
        for number, track in enumerate(waiting[start : start + PER_PAGE], start + 1):
            lines.append(
                f"{number}. {clip(track.title, 70)} · {fmt_duration(track.duration)} · {track.requested_by}"
            )
        if not waiting:
            lines.append("The queue is empty.")
        if loop != "off":
            lines.append(f"Loop: {loop}")
        total = sum(t.duration or 0 for t in waiting)
        lines.append(
            f"Waiting: {plural(len(waiting), 'track')} · {fmt_duration(total)} · page {page}/{pages}"
        )
        footer_bits = [self.cmd(f"queue {page + 1}")] if page < pages else []
        if controls:
            footer_bits += [self.cmd("remove <n>"), self.cmd("clear")]
        return self.render(
            Card("Queue", lines, "▸ Controls: " + " · ".join(footer_bits) if footer_bits else None)
        )

    def results(self, query: str, tracks: Sequence[Track], *, in_room: bool) -> dict[str, Any]:
        lines = [
            f"{n}. {clip(t.title, 70)} · {clip(t.channel or '-', 30)} · {fmt_duration(t.duration)}"
            for n, t in enumerate(tracks, 1)
        ]
        lines.append(f"Add one with: {self.cmd('play 1')}")
        if not in_room:
            lines.append(f"I am not in a voice room yet. Ask a leader to run {self.cmd('join')} first.")
        return self.render(Card(f'Results for "{clip(query, 40)}"', lines))

    def sound(self, volume: int, muted: bool, *, controls: bool) -> dict[str, Any]:
        lines = [f"Music volume: {volume}%{' (muted)' if muted else ''}"]
        if controls:
            lines.append(self.controls("volume <0-100>", "volumeup", "volumedown", "mute"))
        return self.render(Card("Sound", lines))

    def rooms(self, rooms: Sequence[LiveRoom], joined: set[str]) -> dict[str, Any]:
        lines = []
        for n, room in enumerate(rooms, 1):
            kind = room.channel_type or "room"
            here = " · I am here" if room.thread_id in joined else ""
            lines.append(
                f"{n}. {clip(room.title or 'Untitled', 50)} (id {room.thread_id}, {kind}, "
                f"{room.participant_count} listening){here}"
            )
        lines.append(f"Use {self.cmd('join <number>')} to make me join one.")
        return self.render(Card(f"Live rooms ({len(rooms)})", lines))

    # ----------------------------------------------------------------------------- helpers
    def _next(self, upcoming: Sequence[Track], *, total: int | None = None) -> str:
        if not upcoming:
            return "Next: Nothing queued"
        shown = [f"{n}. {clip(t.title, 40)}" for n, t in enumerate(upcoming[:NEXT_SHOWN], 1)]
        extra = (total if total is not None else len(upcoming)) - len(shown)
        return "Next: " + " / ".join(shown) + (f" +{extra} more" if extra > 0 else "")


def track_line(track: Track) -> str:
    return clip(track.title, 120)


def clip_text(text: str, limit: int) -> str:
    """Clip multi-line text without collapsing its line breaks."""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
