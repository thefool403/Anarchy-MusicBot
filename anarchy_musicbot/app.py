"""Start-up: the ngrok link first (or polling), then one client, one live-room manager, one :class:`MusicBot`."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

from AnarchyBot import AsyncAnarchyClient, LiveConfig
from AnarchyBot.exceptions import AnarchyError
from AnarchyBot.live import LiveRoomManager, find_ffmpeg
from AnarchyBot.webhook.serve import serve_webhook
from AnarchyBot.webhook.tunnel import NgrokTunnel, Tunnel, TunnelInfo

from anarchy_musicbot.bot import MusicBot
from anarchy_musicbot.commands import register_all
from anarchy_musicbot.config import ConfigError, Settings
from anarchy_musicbot.console import MusicConsole
from anarchy_musicbot.sources import build_sources
from anarchy_musicbot.store import Store
from anarchy_musicbot.wizard import is_interactive

if TYPE_CHECKING:
    from collections.abc import Callable

    from AnarchyBot.capabilities import BotCapabilities
    from AnarchyBot.live import AdapterFactory
    from AnarchyBot.models.bot import BotIdentity

    from anarchy_musicbot.sources import MusicSource

__all__ = ["build", "installed_ngrok", "live_config", "make_tunnel", "run", "serve", "settle_prefix"]

_LOG: Final = logging.getLogger("anarchy_musicbot")
_LINK_PRINT_GRACE: Final = 0.25  # seconds; printing takes microseconds, this only fixes the order


def live_config(settings: Settings) -> LiveConfig:
    return LiveConfig(max_rooms=settings.max_rooms, ffmpeg_path=settings.ffmpeg_path)


async def settle_prefix(client: AsyncAnarchyClient, settings: Settings, current: str | None) -> Settings:
    """Agree on the command prefix with Anarchy and return the settings that use it.

    ``PREFIX`` in the settings is put on the bot in Anarchy when it differs; without ``PREFIX`` the bot keeps the
    prefix it already has. If Anarchy refuses the change, the bot keeps its current prefix and says why.
    """
    current = current or "!"
    wanted = settings.wanted_prefix
    if wanted and wanted != current:
        try:
            await client.profile.set_command_prefix(wanted)
        except AnarchyError as exc:
            _LOG.warning("Could not change the command prefix to %s (%s); keeping %s", wanted, exc, current)
        else:
            _LOG.info("Command prefix changed in Anarchy: %s -> %s", current, wanted)
            current = wanted
    return dataclasses.replace(settings, prefix=current)


async def build(
    client: AsyncAnarchyClient,
    settings: Settings,
    *,
    sources: list[MusicSource] | None = None,
    adapter_factory: AdapterFactory | None = None,
    announce: Callable[[BotIdentity, BotCapabilities, Settings], None] | None = None,
) -> MusicBot | None:
    """Wire the bot to an open client and register its commands.

    Returns ``None`` (after logging why) when the token is not a community bot's. ``sources`` and
    ``adapter_factory`` exist so tests can use fakes; a real run leaves them out (YouTube/local, LiveKit).
    ``announce`` receives the bot's identity, capabilities and the settled settings (the terminal card).
    """
    identity = await client.me()
    caps = await client.capabilities()
    if caps.can_join_live_rooms:
        settings = await settle_prefix(client, settings, identity.bot.command_prefix)
    if announce is not None:
        announce(identity, caps, settings)
    if not caps.can_join_live_rooms:
        _LOG.error(
            "%s is a %s bot. Live rooms need a community bot "
            "(created by the community Agent in the community settings).",
            identity.bot.name,
            caps.kind,
        )
        return None
    live = live_config(settings)
    manager = LiveRoomManager(
        client.live, live, bot_id=identity.bot.bot_id, bot_kind=caps.kind, adapter_factory=adapter_factory
    )
    manager.attach(client.dispatcher)  # type: ignore[arg-type]  # SDK typing quirk; routes room.ready / kicked / end
    bot = MusicBot(
        client,
        manager,
        settings,
        Store(settings.data_dir / "state.json"),
        sources if sources is not None else build_sources(settings, live),
    )
    register_all(bot)
    return bot


def installed_ngrok() -> str | None:
    """A real ngrok program already on this computer, when pyngrok has none of its own to use.

    pyngrok downloads ngrok on first use, and antivirus often deletes that download. An installed ngrok
    (winget, brew, apt) avoids the download. pyngrok's own pip launcher is also called ``ngrok`` and is skipped:
    only a program that answers ``ngrok version`` counts.
    """
    from pyngrok import conf

    if Path(conf.get_default().ngrok_path).is_file():
        return None  # pyngrok has its own copy; nothing to look for
    seen: set[str] = set()
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        for name in ("ngrok.exe", "ngrok"):
            candidate = Path(folder) / name
            if not folder or str(candidate) in seen or not candidate.is_file():
                continue
            seen.add(str(candidate))
            try:
                said = subprocess.run(
                    [str(candidate), "version"], capture_output=True, text=True, timeout=10
                ).stdout
            except (OSError, subprocess.SubprocessError):
                continue
            if said.lower().startswith("ngrok version"):
                return str(candidate)
    return None


def make_tunnel(settings: Settings, console: MusicConsole) -> NgrokTunnel:
    """The ngrok tunnel for ``DELIVERY=ngrok``. Checks the ngrok settings before anything goes online."""
    assert settings.ngrok_token is not None  # load_settings guarantees it for this delivery
    return NgrokTunnel(
        authtoken=settings.ngrok_token,
        ngrok_path=settings.ngrok_path or installed_ngrok(),
        domain=settings.ngrok_domain,
        region=settings.ngrok_region,
        on_log=console.tunnel_log,
    )


class _Announced:
    """A tunnel that tells the event loop when it is online. The SDK prints the public link right then."""

    def __init__(self, inner: Tunnel, loop: asyncio.AbstractEventLoop, online: asyncio.Event) -> None:
        self._inner, self._loop, self._online = inner, loop, online

    @property
    def name(self) -> str:
        return self._inner.name

    def start(self, port: int) -> TunnelInfo:
        info = self._inner.start(port)
        self._loop.call_soon_threadsafe(self._online.set)
        return info

    def stop(self) -> None:
        self._inner.stop()


async def serve(
    client: AsyncAnarchyClient,
    settings: Settings,
    *,
    tunnel: Tunnel | None,
    console: MusicConsole,
    sources: list[MusicSource] | None = None,
    adapter_factory: AdapterFactory | None = None,
) -> int:
    """Run the bot on an open client until stopped. Returns a process exit code.

    With a ``tunnel`` (ngrok delivery) the order is: local server and tunnel first, so the public link is
    printed before anything else; then the bot connects to Anarchy and registers its commands. Without one
    the bot polls. Either way the rooms are left on the way out.
    """
    bot: MusicBot | None = None
    web: asyncio.Task[None] | None = None
    console.prefix = settings.prefix
    try:
        if tunnel is None:
            console.banner("polling (no link needed)")
            client.add_handler(console.on_event)  # webhook delivery registers this itself
        else:
            if settings.webhook_secret is None:
                raise ConfigError("ANARCHY_WEBHOOK_SECRET is not set (DELIVERY=ngrok).")
            online = asyncio.Event()
            web = asyncio.create_task(
                serve_webhook(
                    client,
                    secrets=[settings.webhook_secret],
                    port=settings.port,
                    tunnel=_Announced(tunnel, asyncio.get_running_loop(), online),
                    console=console,
                    command_input=sys.stdin if is_interactive() else None,
                    check_updates=False,  # no network wait between the tunnel and the printed link
                )
            )
            waiter = asyncio.create_task(online.wait())
            await asyncio.wait({web, waiter}, return_when=asyncio.FIRST_COMPLETED)
            waiter.cancel()
            if web.done():
                await web  # raises why the link could not be opened (bad authtoken, busy port, ...)
                return 0
            await asyncio.sleep(_LINK_PRINT_GRACE)  # the SDK prints the link right after the tunnel is up
        bot = await build(
            client,
            settings,
            sources=sources,
            adapter_factory=adapter_factory,
            announce=console.bot_card,
        )
        if bot is None:
            return 1
        bot.note = console.play_note
        console.prefix = bot.settings.prefix
        console.ready(", ".join(src.name for src in bot.sources))
        if web is not None:
            await web
        else:
            await client.run_polling()
        return 0
    finally:
        if web is not None and not web.done():
            web.cancel()
            await asyncio.gather(web, return_exceptions=True)  # closes the tunnel
        if bot is not None:
            await bot.shutdown()


async def run(settings: Settings) -> int:
    """Run until cancelled (Ctrl+C) or a terminal error. Returns a process exit code."""
    find_ffmpeg(settings.ffmpeg_path)  # fail early with the SDK's install hint
    console = MusicConsole(
        secrets=[settings.token, settings.webhook_secret or "", settings.ngrok_token or ""]
    )
    tunnel = make_tunnel(settings, console) if settings.delivery == "ngrok" else None
    main_task = asyncio.current_task()
    if main_task is not None:  # SIGTERM (systemd, kill) shuts down like Ctrl+C: leave the rooms first
        with contextlib.suppress(NotImplementedError, RuntimeError):  # not available on Windows
            asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, main_task.cancel)
    async with AsyncAnarchyClient(token=settings.token, hooks=[console.transport_hooks]) as client:
        return await serve(client, settings, tunnel=tunnel, console=console)
