"""Small text helpers shared by commands and cards."""

from __future__ import annotations

import re
from typing import Final

__all__ = [
    "MAX_QUERY",
    "clean_query",
    "clip",
    "fmt_duration",
    "looks_like_link",
    "parse_index",
    "parse_volume",
    "plural",
    "printable",
]

MAX_QUERY: Final = 80

# What counts as a link: a scheme, "www.", or a word ending in a common domain suffix.
_LINK: Final = re.compile(
    r"(?:[a-z][a-z0-9+.-]*://)|(?:^|\s)www\.|(?:\w\.(?:com|net|org|io|me|app|gg|ly|co|tv|fm)\b)",
    re.IGNORECASE,
)
_CONTROL: Final = re.compile(r"[\x00-\x1f\x7f]")


def looks_like_link(text: str) -> bool:
    return _LINK.search(text) is not None


def clean_query(text: str) -> str:
    """Control characters removed, whitespace folded, clipped to :data:`MAX_QUERY`."""
    return " ".join(_CONTROL.sub(" ", text).split())[:MAX_QUERY]


def printable(text: str | None, limit: int = 60) -> str:
    """A name or title from outside, made safe for a terminal: no control characters, shortened."""
    cleaned = "".join(ch for ch in (text or "") if ch.isprintable()).strip()
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"


def clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: max(1, limit - 1)].rstrip() + "…"


def fmt_duration(seconds: float | int | None) -> str:
    """``m:ss`` or ``h:mm:ss``; ``live``/unknown length shows as ``?:??``."""
    if seconds is None or seconds < 0:
        return "?:??"
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def plural(count: int, one: str, many: str | None = None) -> str:
    return f"{count} {one if count == 1 else (many or one + 's')}"


def parse_index(text: str, *, maximum: int = 99) -> int | None:
    """A 1-based number typed by a person ("3"), or ``None`` if it is not one."""
    text = text.strip()
    if text.isascii() and text.isdigit() and len(text) <= len(str(maximum)):
        value = int(text)
        return value if 1 <= value <= maximum else None
    return None


def parse_volume(text: str) -> int | None:
    """``"40"`` or ``"40%"`` -> 40; anything outside 0-100 or not a number -> ``None``."""
    text = text.strip().removesuffix("%").strip()
    if text.isascii() and text.isdigit() and len(text) <= 3:
        value = int(text)
        return value if 0 <= value <= 100 else None
    return None
