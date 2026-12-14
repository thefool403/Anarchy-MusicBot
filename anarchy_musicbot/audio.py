"""Audio plumbing the SDK does not ship: decode a remote stream through FFmpeg, and change the volume.

``StreamSource`` is an SDK ``AudioSource``: it yields 16-bit PCM frames in the room's format. The SDK's own
``FFmpegSource`` only opens local files, so this one runs a *downloader* (yt-dlp, see ``sources/youtube.py``)
and pipes what it prints into FFmpeg. FFmpeg never opens a network address itself, which also keeps working
when the video site only serves chunked downloads.
"""

from __future__ import annotations

import array
import asyncio
import contextlib
import logging
import subprocess
import sys
from collections.abc import Callable, Sequence
from typing import Final

from AnarchyBot.live import AudioFormatError, AudioFrame, AudioSource, AudioSourceError, find_ffmpeg
from AnarchyBot.live.ffmpeg import safe_child_env

__all__ = ["StreamSource", "VolumeSource", "stream_args"]

_LOG: Final = logging.getLogger("anarchy_musicbot.audio")
_CREATE_NO_WINDOW: Final = 0x08000000
_CHUNK: Final = 64 * 1024
_ERROR_TAIL: Final = 2000


def stream_args(ffmpeg: str, *, sample_rate: int, channels: int, max_seconds: int | None) -> list[str]:
    """The exact FFmpeg argument list (pure function; no shell). Input is only the pipe from the downloader."""
    args = [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-threads",
        "1",
        "-protocol_whitelist",
        "pipe",
    ]
    if max_seconds is not None:
        args += ["-t", str(max_seconds)]
    args += [
        "-i",
        "pipe:0",
        "-map",
        "0:a:0",
        "-vn",
        "-sn",
        "-dn",
        "-ac",
        str(channels),
        "-ar",
        str(sample_rate),
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "pipe:1",
    ]
    return args


async def _terminate(proc: asyncio.subprocess.Process) -> None:
    """Stop a child process (kill it if it will not stop) and read its output to the end so its pipes close."""
    if proc.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 2.0)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(proc.wait(), 2.0)
    for pipe in (proc.stdout, proc.stderr):
        if pipe is not None:  # else Windows warns about an unclosed pipe
            with contextlib.suppress(Exception):
                await asyncio.wait_for(pipe.read(), 2.0)


class StreamSource:
    """Run ``upstream`` (a downloader that prints audio to stdout) into FFmpeg; yield fixed-size PCM frames.

    Use :meth:`start` before handing it out. If the downloader fails, :attr:`upstream_error` has its last
    words (for a reason the chat can read); nothing in it is ever sent to the chat as it is.
    """

    def __init__(
        self,
        upstream: Sequence[str],
        *,
        ffmpeg_path: str | None = None,
        sample_rate: int = 48_000,
        channels: int = 1,
        frame_ms: int = 20,
        max_seconds: int | None = None,
        stall_timeout: float = 10.0,
        start_timeout: float = 20.0,
    ) -> None:
        self._upstream = list(upstream)
        self._ffmpeg_path = ffmpeg_path
        self._sample_rate = sample_rate
        self._channels = channels
        self._samples = sample_rate * frame_ms // 1000
        self._frame_bytes = self._samples * channels * 2
        self._frame_s = frame_ms / 1000
        self._max_seconds = max_seconds
        self._stall = stall_timeout
        self._start_timeout = start_timeout
        self._proc: asyncio.subprocess.Process | None = None
        self._feeder: asyncio.subprocess.Process | None = None
        self._tasks: list[asyncio.Task[None]] = []
        self._upstream_error = ""
        self._first: AudioFrame | None = None
        self._frames = 0
        self._closed = False

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    @property
    def channels(self) -> int:
        return self._channels

    @property
    def upstream_error(self) -> str:
        """The last lines the downloader printed to its error output (empty when it said nothing)."""
        return self._upstream_error

    @property
    def position(self) -> float:
        """Seconds of audio handed out so far."""
        return self._frames * self._frame_s

    async def start(self) -> None:
        """Start the downloader and FFmpeg and wait for the first frame, so a bad stream fails here."""
        ffmpeg = find_ffmpeg(self._ffmpeg_path)
        argv = stream_args(
            ffmpeg, sample_rate=self._sample_rate, channels=self._channels, max_seconds=self._max_seconds
        )
        kwargs: dict[str, object] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = _CREATE_NO_WINDOW
        env = safe_child_env()
        try:
            self._feeder = await asyncio.create_subprocess_exec(
                *self._upstream,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                **kwargs,  # type: ignore[arg-type]
            )
            self._proc = await asyncio.create_subprocess_exec(
                *argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=env,
                **kwargs,  # type: ignore[arg-type]
            )
            self._tasks = [asyncio.create_task(self._pump()), asyncio.create_task(self._collect_errors())]
            self._first = await asyncio.wait_for(self._read(), self._start_timeout)
        except TimeoutError:
            await self.aclose()
            raise AudioSourceError("the stream did not start in time") from None
        except BaseException:
            await self.aclose()
            raise
        if self._first is None:
            await self._let_errors_finish()
            await self.aclose()
            raise AudioSourceError("the audio could not be decoded")

    async def _pump(self) -> None:
        """Copy the downloader's output into FFmpeg, with back-pressure, until either side ends."""
        feeder, proc = self._feeder, self._proc
        if feeder is None or feeder.stdout is None or proc is None or proc.stdin is None:
            return
        try:
            while chunk := await feeder.stdout.read(_CHUNK):
                proc.stdin.write(chunk)
                await proc.stdin.drain()
        except OSError:  # FFmpeg stopped first (skip, stop, -t reached): nothing more to send
            pass
        finally:
            with contextlib.suppress(Exception):
                proc.stdin.close()

    async def _collect_errors(self) -> None:
        feeder = self._feeder
        if feeder is None or feeder.stderr is None:
            return
        tail = b""
        while chunk := await feeder.stderr.read(_CHUNK):
            tail = (tail + chunk)[-_ERROR_TAIL:]
            self._upstream_error = tail.decode("utf-8", errors="replace")

    async def _let_errors_finish(self) -> None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(asyncio.shield(self._tasks[1]), 2.0)

    async def _read(self) -> AudioFrame | None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return None
        try:
            data = await proc.stdout.readexactly(self._frame_bytes)
        except asyncio.IncompleteReadError as end:
            data = end.partial
            if len(data) < self._frame_bytes // 4:  # a sliver of a frame at the end is dropped
                return None
            data += bytes(self._frame_bytes - len(data))
        return AudioFrame(data, self._sample_rate, self._channels, self._samples)

    async def read_frame(self) -> AudioFrame | None:
        if self._closed:
            return None
        frame: AudioFrame | None
        if self._first is not None:
            frame, self._first = self._first, None
        else:
            try:
                frame = await asyncio.wait_for(self._read(), self._stall)
            except TimeoutError:
                raise AudioSourceError("the stream stalled") from None
        if frame is None:
            return None
        self._frames += 1
        return frame

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        proc, feeder, self._proc, self._feeder = self._proc, self._feeder, None, None
        for child in (proc, feeder):
            if child is not None:
                await _terminate(child)


class VolumeSource:
    """Scale another source by a live gain (0.0-1.0). Never amplifies, ramps inside a frame so nothing clicks."""

    def __init__(self, inner: AudioSource, gain: Callable[[], float]) -> None:
        self._inner = inner
        self._gain = gain
        self._previous = max(0.0, min(1.0, gain()))

    @property
    def sample_rate(self) -> int:
        return self._inner.sample_rate

    @property
    def channels(self) -> int:
        return self._inner.channels

    async def read_frame(self) -> AudioFrame | None:
        frame = await self._inner.read_frame()
        if frame is None:
            return None
        target = max(0.0, min(1.0, self._gain()))
        previous, self._previous = self._previous, target
        if target == 1.0 and previous == 1.0:
            return frame
        return scale_frame(frame, previous, target)

    async def aclose(self) -> None:
        await self._inner.aclose()


def scale_frame(frame: AudioFrame, start: float, end: float) -> AudioFrame:
    """Multiply every sample by a gain that moves linearly from ``start`` to ``end`` across the frame."""
    samples = array.array("h")
    samples.frombytes(frame.samples)
    if sys.byteorder == "big":
        samples.byteswap()
    count = len(samples)
    if start == end:
        out = array.array("h", [int(s * end) for s in samples])
    else:
        step = (end - start) / count
        out = array.array("h", [int(s * (start + step * (i + 1))) for i, s in enumerate(samples)])
    if sys.byteorder == "big":
        out.byteswap()
    try:
        return AudioFrame(out.tobytes(), frame.sample_rate, frame.channels, frame.samples_per_channel)
    except AudioFormatError:  # pragma: no cover - sizes are preserved by construction
        return frame
