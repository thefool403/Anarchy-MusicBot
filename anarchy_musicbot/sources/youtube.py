"""YouTube through yt-dlp: search by words, then stream one video's audio through yt-dlp into FFmpeg.

Opt-in (``YOUTUBE=true``) and terms-of-service sensitive: whoever runs the bot answers for what it plays.
Rules: only words are searched, a person's link is never opened, the video id is
checked before it is used, FFmpeg never opens a network address (it reads yt-dlp's output from a pipe), live
streams and over-long tracks are refused.
"""

from __future__ import annotations

import asyncio
import logging
import re
import sys
import time
from typing import TYPE_CHECKING, Any, Final

from AnarchyBot.live import AudioSourceError, FFmpegNotFoundError

from anarchy_musicbot.audio import StreamSource
from anarchy_musicbot.models import Track
from anarchy_musicbot.sources.base import SourceError
from anarchy_musicbot.text import clip

if TYPE_CHECKING:
    from AnarchyBot.config import LiveConfig
    from AnarchyBot.live import AudioSource, LiveRoomSession

__all__ = ["YouTubeSource"]

_LOG: Final = logging.getLogger("anarchy_musicbot.youtube")
_VIDEO_ID: Final = re.compile(r"^[A-Za-z0-9_-]{11}$")
_SEARCH_TIMEOUT: Final = 25.0
_RESOLVE_TIMEOUT: Final = 30.0
_REST_AFTER_BLOCK: Final = 120.0
_NOT_PLAYABLE: Final = frozenset({"is_live", "is_upcoming", "post_live"})


def _base_options() -> dict[str, Any]:
    return {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 10,
        "retries": 0,
        "cachedir": False,
        "ignoreconfig": True,
        # YouTube needs a JavaScript runtime to unscramble stream links. Use whichever one is installed.
        "js_runtimes": {"deno": {}, "node": {}, "bun": {}},
        "logger": _SilentLogger(),
    }


class _SilentLogger:
    """yt-dlp logs URLs; keep its output out of our logs."""

    def debug(self, msg: str) -> None: ...
    def info(self, msg: str) -> None: ...
    def warning(self, msg: str) -> None: ...
    def error(self, msg: str) -> None: ...


def _reason(exc: BaseException) -> str:
    text = str(exc).lower()
    if "does not pass filter" in text:
        return "it is a live stream or longer than the track limit"
    if "sign in" in text or "confirm you" in text or "bot" in text:
        return "the video site asked for a verification from this server"
    if "429" in text or "too many requests" in text or "rate" in text:
        return "the video site is rate limiting this server"
    if "private" in text or "unavailable" in text or "removed" in text or "not available" in text:
        return "that video is not available"
    if "network" in text or "resolve" in text or "timed out" in text or "connection" in text:
        return "the video site could not be reached"
    return "the video site did not give a playable stream"


def _download_args(video_id: str, max_seconds: int) -> list[str]:
    """yt-dlp as the downloader: it prints one song's audio to stdout (the id was checked; no shell is used).

    yt-dlp handles the video site's chunked downloads and its changes, which handing FFmpeg a bare link does not.
    """
    return [
        sys.executable,
        "-m",
        "yt_dlp",
        "--ignore-config",
        "--quiet",
        "--no-warnings",
        "--no-progress",
        "--no-playlist",
        "--no-cache-dir",
        "--socket-timeout",
        "10",
        "--retries",
        "2",
        "--js-runtimes",
        "deno",
        "--js-runtimes",
        "node",
        "--js-runtimes",
        "bun",
        "--match-filters",
        f"!is_live & duration <=? {max_seconds}",
        "-f",
        "bestaudio[protocol=https]/bestaudio[protocol^=http]",
        "-o",
        "-",
        "--",
        f"https://www.youtube.com/watch?v={video_id}",
    ]


class YouTubeSource:
    name = "youtube"

    def __init__(self, live: LiveConfig, *, max_seconds: int) -> None:
        self._live = live
        self._max_seconds = max_seconds
        self._busy = asyncio.Semaphore(3)
        self._rest_until = 0.0

    # ----------------------------------------------------------------------------- search
    async def search(self, query: str, limit: int) -> list[Track]:
        self._check_rest()
        options = {**_base_options(), "extract_flat": True}
        try:
            info = await self._run(self._extract, f"ytsearch{limit + 3}:{query}", options, _SEARCH_TIMEOUT)
        except SourceError:
            raise
        entries = info.get("entries") if isinstance(info, dict) else None
        tracks: list[Track] = []
        for entry in entries or []:
            track = self._track_from(entry)
            if track is not None:
                tracks.append(track)
            if len(tracks) >= limit:
                break
        return tracks

    @staticmethod
    def _track_from(entry: Any) -> Track | None:
        if not isinstance(entry, dict):
            return None
        video_id, title = entry.get("id"), entry.get("title")
        if not isinstance(video_id, str) or not _VIDEO_ID.fullmatch(video_id) or not isinstance(title, str):
            return None
        if entry.get("live_status") in _NOT_PLAYABLE or entry.get("is_live"):
            return None
        duration = entry.get("duration")
        channel = entry.get("channel") or entry.get("uploader")
        return Track(
            source="youtube",
            ref=video_id,
            title=clip(title, 200),
            channel=clip(channel, 100) if isinstance(channel, str) else None,
            duration=int(duration)
            if isinstance(duration, (int, float)) and not isinstance(duration, bool)
            else None,
        )

    # ------------------------------------------------------------------------------- open
    async def open(self, track: Track, session: LiveRoomSession) -> AudioSource:
        if not _VIDEO_ID.fullmatch(track.ref):
            raise SourceError("that track id is not valid")
        self._check_rest()
        if track.duration is not None and track.duration > self._max_seconds:
            raise SourceError("it is longer than the track limit")
        stream = StreamSource(
            _download_args(track.ref, self._max_seconds),
            ffmpeg_path=self._live.ffmpeg_path,
            sample_rate=self._live.sample_rate,
            channels=self._live.channels,
            frame_ms=self._live.frame_ms,
            max_seconds=self._max_seconds,
        )
        try:
            async with self._busy:
                await stream.start()
        except FFmpegNotFoundError:
            raise SourceError("audio decoding (ffmpeg) is not installed on this bot") from None
        except AudioSourceError as exc:
            said = stream.upstream_error.strip()
            reason = _reason(Exception(said)) if said else str(exc)
            if "verification" in reason or "rate limiting" in reason:
                self._rest_until = time.monotonic() + _REST_AFTER_BLOCK
            _LOG.warning(
                "youtube download failed: %s", clip(said.splitlines()[-1], 160) if said else str(exc)
            )
            raise SourceError(reason) from None
        except OSError:
            raise SourceError("audio decoding could not start") from None
        return stream

    # ---------------------------------------------------------------------------- internals
    def _check_rest(self) -> None:
        if time.monotonic() < self._rest_until:
            raise SourceError("the video site is resting after a block; try again in a few minutes")

    @staticmethod
    def _extract(target: str, options: dict[str, Any]) -> Any:
        import yt_dlp

        with yt_dlp.YoutubeDL(options) as ydl:
            return ydl.extract_info(target, download=False)

    async def _run(self, func: Any, target: str, options: dict[str, Any], limit: float) -> Any:
        try:
            async with asyncio.timeout(limit), self._busy:
                return await asyncio.to_thread(func, target, options)
        except TimeoutError:
            raise SourceError("the video site did not answer in time") from None
        except ImportError:
            raise SourceError("yt-dlp is not installed (pip install yt-dlp)") from None
        except Exception as exc:
            reason = _reason(exc)
            if "verification" in reason or "rate limiting" in reason:
                self._rest_until = time.monotonic() + _REST_AFTER_BLOCK
            _LOG.warning("youtube request failed: %s", type(exc).__name__)
            raise SourceError(reason) from None
