"""Shared fixtures: a fake Anarchy world (the SDK's in-process server), a mock audio room, a fake music source."""

from __future__ import annotations

import asyncio
import time
import zlib
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
import pytest_asyncio
from AnarchyBot import AsyncAnarchyClient, LiveConfig
from AnarchyBot.live import AudioFrame, AudioSource, LiveRoomSession, MockRtcAdapter, ToneSource
from AnarchyBot.testing import FakeAnarchyServer, FakeBot, FakeClock, FakeRoom, FakeThread, FakeUser

from anarchy_musicbot.app import build
from anarchy_musicbot.bot import MusicBot
from anarchy_musicbot.config import Settings
from anarchy_musicbot.models import Track
from anarchy_musicbot.sources.base import SourceError


class HoldSource:
    """Silence that never ends until closed: a 'long song' that can be paused, skipped and stopped."""

    def __init__(self, live: LiveConfig) -> None:
        self.sample_rate, self.channels, self._ms = live.sample_rate, live.channels, live.frame_ms
        self._closed = False

    async def read_frame(self) -> AudioFrame | None:
        if self._closed:
            return None
        await asyncio.sleep(0.01)
        samples = self.sample_rate * self._ms // 1000
        return AudioFrame(bytes(samples * self.channels * 2), self.sample_rate, self.channels, samples)

    async def aclose(self) -> None:
        self._closed = True


class FakeSource:
    """Search returns ``<query> 1..n``. A title with ``hold`` plays until stopped, ``bad`` fails, others are short."""

    name = "youtube"

    def __init__(self, live: LiveConfig) -> None:
        self._live = live
        self.opened: list[str] = []

    async def search(self, query: str, limit: int) -> list[Track]:
        if query == "nothing":
            return []
        if query == "broken":
            raise SourceError("the video site is rate limiting this server")
        return [
            Track(
                "youtube",
                f"{zlib.crc32(query.encode()):08x}{n:03d}",
                f"{query} {n}",
                channel="Chan",
                duration=4000 if (n == 1 and "longmix" in query) or "alllong" in query else 200 + n,
            )
            for n in range(1, limit + 1)
        ]

    async def open(self, track: Track, session: LiveRoomSession) -> AudioSource:
        self.opened.append(track.title)
        if "bad" in track.title:
            raise SourceError("its audio format is not supported")
        if "hold" in track.title:
            return HoldSource(self._live)
        return ToneSource(
            440.0,
            0.2,
            sample_rate=self._live.sample_rate,
            channels=self._live.channels,
            frame_ms=self._live.frame_ms,
            amplitude=0.1,
        )


@dataclass
class World:
    server: FakeAnarchyServer
    thread: FakeThread
    room: FakeRoom
    fake_bot: FakeBot
    ana: FakeUser  # plain member
    leo: FakeUser  # leader (role 101)
    boss: FakeUser  # community Agent (role 100): a bot owner by default
    bot: MusicBot
    source: FakeSource
    client: AsyncAnarchyClient

    def say(self, user: FakeUser, text: str) -> None:
        self.server.say(self.thread, user, text)

    def texts(self) -> list[str]:
        out: list[str] = []
        for m in self.thread.messages.values():
            if m.author_kind == "bot" and not m.deleted:
                out.append(m.content or (m.embed or {}).get("description") or "")
        return out

    async def until(self, predicate: Callable[[], bool], seconds: float = 8.0) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return True
            await asyncio.sleep(0.02)
        return predicate()

    async def ask(self, user: FakeUser, text: str, *, replies: int = 1, seconds: float = 8.0) -> str:
        """Say ``text`` and wait for ``replies`` new bot messages; returns them joined."""
        before = len(self.texts())
        self.say(user, text)
        assert await self.until(lambda: len(self.texts()) >= before + replies, seconds), (
            f"no reply to {text!r}; chat was: {self.texts()}"
        )
        return "\n".join(self.texts()[before:])

    async def join(self) -> None:
        reply = await self.ask(self.leo, "!join", replies=2)
        assert "I joined" in reply, reply
        assert self.room.thread_id in self.bot.rooms

    def images(self) -> list[str]:
        """Addresses of the pictures the bot sent to the chat."""
        return [
            str(m.media_value)
            for m in self.thread.messages.values()
            if m.author_kind == "bot" and m.media_type and not m.deleted
        ]

    def has(self, needle: str) -> bool:
        return any(needle in t for t in self.texts())


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "token": "anb_test",
        "data_dir": tmp_path / "data",
        "youtube": True,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


@pytest_asyncio.fixture
async def world(tmp_path: Path) -> AsyncIterator[World]:
    server = FakeAnarchyServer(seed=7, queue_starts_active=True, long_poll_scale=0.01)
    thread = server.add_thread(thread_id="48213", title="General")
    ana = server.create_user("Ana", role=None, level=7)
    leo = server.create_user("Leo", role=101, level=12)
    boss = server.create_user("Boss", role=100, level=20)
    fake_bot = server.create_bot(kind="community", name="Music")
    server.add_bot_to_thread(fake_bot, thread)
    room = server.add_live_room(thread=thread, title="Music room")
    client = AsyncAnarchyClient(fake_bot.token, httpx_transport=server.async_transport(), clock=FakeClock())
    source = FakeSource(LiveConfig())
    bot = await build(client, make_settings(tmp_path), sources=[source], adapter_factory=MockRtcAdapter)
    assert bot is not None
    await client.start_polling(after="0")
    try:
        yield World(server, thread, room, fake_bot, ana, leo, boss, bot, source, client)
    finally:
        await bot.shutdown()
        await client.stop_polling()
        await client.aclose()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
