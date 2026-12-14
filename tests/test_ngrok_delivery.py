"""DELIVERY=ngrok: events are signed webhooks into the local server, and the public link is shown.

The fake Anarchy server delivers each event over real HTTP to the SDK's local webhook server; only the ngrok
program itself is replaced (a tunnel that reports a fixed public address).
"""

from __future__ import annotations

import asyncio
import io
import os
import socket
import threading
from collections.abc import Mapping
from pathlib import Path

import httpx
import pytest
from AnarchyBot import AsyncAnarchyClient, LiveConfig
from AnarchyBot.live import MockRtcAdapter
from AnarchyBot.testing import FakeAnarchyServer, FakeBot, FakeThread, FakeUser
from AnarchyBot.webhook.tunnel import NgrokTunnel, TunnelError, TunnelInfo
from rich.console import Console

from anarchy_musicbot.app import make_tunnel, serve
from anarchy_musicbot.config import Settings, load_settings
from anarchy_musicbot.console import MusicConsole
from tests.conftest import FakeSource, make_settings

PUBLIC = "https://abcd-12-34.ngrok-free.app"
SECRET = "whsec_test_secret"


class FakeTunnel:
    name = "ngrok"

    def __init__(self) -> None:
        self.started_on: int | None = None
        self.stopped = False

    def start(self, port: int) -> TunnelInfo:
        self.started_on = port
        return TunnelInfo("ngrok", PUBLIC)

    def stop(self) -> None:
        self.stopped = True


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class BrokenTunnel(FakeTunnel):
    def start(self, port: int) -> TunnelInfo:
        raise TunnelError("ngrok rejected the authtoken")


def make_world(port: int) -> tuple[FakeAnarchyServer, FakeThread, FakeUser, FakeBot]:
    server = FakeAnarchyServer(seed=3, queue_starts_active=True)
    thread = server.add_thread(thread_id="48213", title="General")
    ana = server.create_user("Ana", role=None, level=7)
    fake_bot = server.create_bot(kind="community", name="Music")
    server.add_bot_to_thread(fake_bot, thread)
    server.add_live_room(thread=thread, title="Music room")

    def deliver(raw: bytes, headers: Mapping[str, str]) -> int:
        """Play Anarchy: POST the signed event to the local webhook server (off the loop thread)."""
        threading.Thread(
            target=lambda: httpx.post(
                f"http://127.0.0.1:{port}/hook", content=raw, headers=dict(headers), timeout=10
            ),
            daemon=True,
        ).start()
        return 200

    server.set_webhook(fake_bot, f"{PUBLIC}/hook", secret=SECRET, handler=deliver)
    return server, thread, ana, fake_bot


def ngrok_settings(tmp_path: Path, port: int) -> Settings:
    return make_settings(
        tmp_path, delivery="ngrok", webhook_secret=SECRET, ngrok_token="ngrok_token_value", port=port
    )


async def test_the_link_is_shown_before_the_bot_connects_and_chat_works(tmp_path: Path) -> None:
    port = free_port()
    server, thread, ana, fake_bot = make_world(port)
    requests_when_link_shown: list[int] = []
    screen = io.StringIO()

    class Watching(MusicConsole):
        def _panel(self, guide: list[str]) -> None:
            requests_when_link_shown.append(len(server.requests))
            super()._panel(guide)

    console = Watching(secrets=[SECRET], terminal=Console(file=screen, width=150, color_system=None))
    tunnel = FakeTunnel()
    client = AsyncAnarchyClient(fake_bot.token, httpx_transport=server.async_transport())
    run = asyncio.create_task(
        serve(
            client,
            ngrok_settings(tmp_path, port),
            tunnel=tunnel,
            console=console,
            sources=[FakeSource(LiveConfig())],
            adapter_factory=MockRtcAdapter,
        )
    )

    def replies() -> list[str]:
        return [m.content or "" for m in thread.messages.values() if m.author_kind == "bot"]

    try:
        for _ in range(100):
            if requests_when_link_shown:
                break
            await asyncio.sleep(0.05)
        assert requests_when_link_shown == [0], "the link must be printed before any call to Anarchy"
        assert tunnel.started_on == port

        for _ in range(100):  # now the bot connects; then chat works through the webhook
            if len(server.requests) > 0:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)
        shown = screen.getvalue()
        assert shown.index(PUBLIC) < shown.index(" ID "), "the bot card comes after the link"
        assert fake_bot.bot_id in shown, "the bot id must be shown"
        assert fake_bot.uid not in shown
        assert "Online" in shown
        server.say(thread, ana, "!np")
        for _ in range(200):
            if any("play" in text.lower() for text in replies()):
                break
            await asyncio.sleep(0.05)
        assert any("play" in text.lower() for text in replies()), (
            f"no reply; screen: {screen.getvalue()[-600:]}"
        )
    finally:
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        await client.aclose()
    assert tunnel.stopped, "the tunnel must be closed when the bot stops"


async def test_a_tunnel_that_cannot_open_stops_everything_before_any_call_to_anarchy(tmp_path: Path) -> None:
    port = free_port()
    server, _thread, _ana, fake_bot = make_world(port)
    console = MusicConsole(secrets=[SECRET], terminal=Console(file=io.StringIO()))
    client = AsyncAnarchyClient(fake_bot.token, httpx_transport=server.async_transport())
    try:
        with pytest.raises(TunnelError, match="authtoken"):
            await serve(
                client,
                ngrok_settings(tmp_path, port),
                tunnel=BrokenTunnel(),
                console=console,
                sources=[FakeSource(LiveConfig())],
                adapter_factory=MockRtcAdapter,
            )
        assert len(server.requests) == 0
    finally:
        await client.aclose()


def test_make_tunnel_uses_the_ngrok_settings_without_the_network() -> None:
    settings = load_settings(
        {
            "ANARCHY_BOT_TOKEN": "anb_x",
            "DELIVERY": "ngrok",
            "ANARCHY_WEBHOOK_SECRET": SECRET,
            "NGROK_AUTHTOKEN": "ngrok_token_value",
            "NGROK_BIN": "ngrok-from-settings",
            "NGROK_DOMAIN": "me.ngrok-free.app",
            "NGROK_REGION": "eu",
        }
    )
    tunnel = make_tunnel(settings, MusicConsole(terminal=Console(file=io.StringIO())))
    assert isinstance(tunnel, NgrokTunnel)
    assert (tunnel.domain, tunnel.region) == ("me.ngrok-free.app", "eu")
    assert "ngrok_token_value" not in repr(tunnel)


def test_a_bad_ngrok_region_fails_before_anything_goes_online() -> None:
    from AnarchyBot.exceptions import ConfigurationError

    settings = load_settings(
        {
            "ANARCHY_BOT_TOKEN": "anb_x",
            "DELIVERY": "ngrok",
            "ANARCHY_WEBHOOK_SECRET": SECRET,
            "NGROK_AUTHTOKEN": "ngrok_token_value",
            "NGROK_BIN": "ngrok-from-settings",
            "NGROK_REGION": "mars",
        }
    )
    with pytest.raises(ConfigurationError, match="region"):
        make_tunnel(settings, MusicConsole(terminal=Console(file=io.StringIO())))


def test_an_installed_ngrok_is_used_when_pyngrok_has_no_copy_and_the_pip_launcher_is_skipped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import subprocess
    import types

    from anarchy_musicbot import app

    launcher, real = tmp_path / "scripts", tmp_path / "winget"
    launcher.mkdir()
    real.mkdir()
    for folder in (launcher, real):
        (folder / "ngrok.exe").write_text("x")
    monkeypatch.setenv("PATH", f"{launcher}{os.pathsep}{real}")
    monkeypatch.setattr(
        "pyngrok.conf.get_default", lambda: types.SimpleNamespace(ngrok_path=str(tmp_path / "missing.exe"))
    )

    def fake_run(argv: list[str], **kwargs: object) -> types.SimpleNamespace:
        said = "ngrok version 3.30.0" if str(real) in argv[0] else "pyngrok launcher usage..."
        return types.SimpleNamespace(stdout=said)

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert app.installed_ngrok() == str(real / "ngrok.exe")


def test_pyngroks_own_copy_wins_when_it_exists(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import types

    from anarchy_musicbot import app

    own = tmp_path / "ngrok.exe"
    own.write_text("x")
    monkeypatch.setattr("pyngrok.conf.get_default", lambda: types.SimpleNamespace(ngrok_path=str(own)))
    assert app.installed_ngrok() is None
