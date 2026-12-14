"""Your own audio files: a folder whose file names become track names. Chat text is never a path."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Final

from AnarchyBot.live import AudioSourceError, FFmpegNotFoundError
from AnarchyBot.live.audio import DEFAULT_AUDIO_EXTENSIONS

from anarchy_musicbot.models import Track
from anarchy_musicbot.sources.base import SourceError

if TYPE_CHECKING:
    from AnarchyBot.live import AudioSource, LiveRoomSession

__all__ = ["LocalSource"]

_MAX_FILES: Final = 5000


class LocalSource:
    name = "local"

    def __init__(self, folder: Path) -> None:
        self._folder = folder.resolve()

    def _index(self) -> dict[str, Path]:
        """``stem (lower case) -> file``; rebuilt on each call so new files appear without a restart."""
        found: dict[str, Path] = {}
        for path in sorted(self._folder.iterdir()):
            if len(found) >= _MAX_FILES:
                break
            if path.is_file() and path.suffix.lower() in DEFAULT_AUDIO_EXTENSIONS:
                found.setdefault(path.stem.lower(), path)
        return found

    async def search(self, query: str, limit: int) -> list[Track]:
        words = query.lower().split()
        try:
            index = await asyncio.to_thread(self._index)
        except OSError:
            raise SourceError("the music folder could not be read") from None
        hits = [stem for stem in index if all(w in stem for w in words)] if words else []
        return [Track(source="local", ref=stem, title=index[stem].stem) for stem in hits[:limit]]

    async def open(self, track: Track, session: LiveRoomSession) -> AudioSource:
        index = await asyncio.to_thread(self._index)
        path = index.get(track.ref)
        if path is None:
            raise SourceError("that file is not in the music folder any more")
        try:
            return session.file_source(path, base_dir=self._folder)
        except FFmpegNotFoundError:
            raise SourceError("audio decoding (ffmpeg) is not installed on this bot") from None
        except AudioSourceError as exc:
            raise SourceError(str(exc)) from None
