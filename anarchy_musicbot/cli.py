"""``python main.py`` (or ``anarchy-musicbot``): run (default) or check."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from rich.logging import RichHandler

from anarchy_musicbot import __version__
from anarchy_musicbot.config import ConfigError, Settings, load_settings
from anarchy_musicbot.wizard import ensure_setup

__all__ = ["main"]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python main.py", description="Music bot for Anarchy live rooms.")
    parser.add_argument("--version", action="version", version=f"anarchy-musicbot {__version__}")
    parser.add_argument("--env-file", default=".env", help="settings file (default: .env)")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="start the bot (default); asks for missing settings first")
    sub.add_parser("check", help="check the setup: packages, ffmpeg, token, live rooms")
    args = parser.parse_args(argv)
    command = args.command or "run"
    try:
        if command == "run":
            ensure_setup(Path(args.env_file))
        settings = load_settings(env_file=args.env_file)
    except ConfigError as exc:
        print(f"Setup problem: {exc}", file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):  # Ctrl+C / Ctrl+D while answering the questions
        print("\nStopped. Nothing more was saved.", file=sys.stderr)
        return 1
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(message)s",
        datefmt="%H:%M:%S",
        handlers=[RichHandler(show_path=False, markup=False, rich_tracebacks=False)],
    )
    for noisy in ("httpx", "httpcore"):  # they log every request URL at INFO
        logging.getLogger(noisy).setLevel(logging.WARNING)
    off = logging.CRITICAL + 1
    logging.getLogger("pyngrok").setLevel(off)  # the console already shows ngrok problems
    if settings.log_level != "DEBUG":
        # LiveKit's native library logs hundreds of lines per room join (ICE, STUN, codecs)
        logging.getLogger("livekit").setLevel(off)
        # the SDK logs a traceback when a song fails; the SKIP line already says why, in one line
        logging.getLogger("AnarchyBot.live.playlist").setLevel(logging.ERROR)
    if command == "check":
        return asyncio.run(check(settings))
    from anarchy_musicbot.app import run

    try:
        return asyncio.run(run(settings))
    except (KeyboardInterrupt, asyncio.CancelledError):  # Ctrl+C or SIGTERM: already shut down cleanly
        return 0
    except Exception as exc:  # a clear last line instead of a traceback for the common failures
        logging.getLogger("anarchy_musicbot").error("stopped: %s: %s", type(exc).__name__, exc)
        return 1


async def check(settings: Settings) -> int:
    """Print one line per requirement; the exit code is 0 only when everything needed is in place."""
    problems = 0

    def report(ok: bool, text: str) -> None:
        nonlocal problems
        problems += 0 if ok else 1
        print(f"[{'ok' if ok else 'FAIL'}] {text}")

    for module, label in (("AnarchyBot", "AnarchyBots (SDK)"), ("livekit.rtc", "livekit (live audio)")):
        try:
            importlib.import_module(module)
            report(True, label)
        except ImportError:
            report(False, f"{label} is not installed: python -m pip install -r requirements.txt")
    if settings.delivery == "ngrok":
        try:
            importlib.import_module("pyngrok.ngrok")
            report(True, "ngrok delivery: pyngrok, webhook secret and authtoken are set")
        except ImportError:
            report(False, "pyngrok is not installed: python -m pip install -r requirements.txt")
    else:
        report(
            True, "polling delivery (no ngrok). The bot must have NO webhook URL saved in the Anarchy app."
        )
    if settings.youtube:
        try:
            yt_dlp = importlib.import_module("yt_dlp")
            report(True, f"yt-dlp {yt_dlp.version.__version__}")
        except ImportError:
            report(False, "yt-dlp is not installed: pip install yt-dlp")
    try:
        from AnarchyBot.live import find_ffmpeg

        report(True, f"ffmpeg: {find_ffmpeg(settings.ffmpeg_path)}")
    except Exception as exc:
        report(False, str(exc))
    try:
        from AnarchyBot import AsyncAnarchyClient

        async with AsyncAnarchyClient(token=settings.token) as client:
            identity = await client.me()
            caps = await client.capabilities()
            report(True, f"token works: {identity.bot.name} ({caps.kind} bot), bot id {identity.bot.bot_id}")
            report(caps.can_join_live_rooms, "community bot (can join live rooms)")
            if caps.can_join_live_rooms:
                rooms = await client.live.list_rooms()
                report(True, f"{len(rooms)} live room(s) open right now")
    except Exception as exc:
        report(False, f"could not talk to Anarchy: {type(exc).__name__}")
    print("Everything needed is in place." if not problems else f"{problems} problem(s) to fix.")
    return 0 if not problems else 1
