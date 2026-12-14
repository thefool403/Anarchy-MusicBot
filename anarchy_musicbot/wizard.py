"""First-run questions: ask for what is not configured yet and keep the answers in the ``.env`` file."""

from __future__ import annotations

import contextlib
import getpass
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

from rich import get_console

from anarchy_musicbot.config import (
    NGROK_TOKEN_KEY,
    PLACEHOLDER_TOKENS,
    WEBHOOK_SECRET_KEY,
    read_env_file,
)

__all__ = ["ensure_setup", "is_interactive", "save_env"]

NGROK_TOKEN_URL: Final = "https://dashboard.ngrok.com/get-started/your-authtoken"
_HEADER: Final = (
    "# Anarchy MusicBot settings, written by `python main.py`. Keep this file private: it holds secrets.\n"
    "# Every other option is listed in .env.example.\n"
)


def is_interactive() -> bool:
    """True when a person can type here: a real terminal, not a pipe, a service or ``NUL``."""
    if sys.stdin is None or not sys.stdin.isatty():
        return False
    if sys.platform != "win32":
        return True
    import ctypes  # Windows reports the NUL device as a terminal too; only a real console has a console mode

    kernel32 = ctypes.windll.kernel32
    mode = ctypes.c_uint32()
    return bool(kernel32.GetConsoleMode(kernel32.GetStdHandle(-10), ctypes.byref(mode)))


def show(text: str) -> None:
    """Print a line with links and numbers highlighted (colour only on a real terminal)."""
    get_console().print(text, markup=False, soft_wrap=True)


def save_env(path: Path, updates: Mapping[str, str]) -> None:
    """Set ``KEY=value`` lines in ``path``: change a key that is there, add the others, keep everything else."""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        lines = _HEADER.splitlines()
    pending = dict(updates)
    for index, raw in enumerate(lines):
        key = raw.split("=", 1)[0].strip().removeprefix("export ").strip()
        if "=" in raw and not raw.lstrip().startswith("#") and key in pending:
            lines[index] = f"{key}={pending.pop(key)}"
    lines.extend(f"{key}={value}" for key, value in pending.items())
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with contextlib.suppress(
        OSError, NotImplementedError
    ):  # keep secrets private where the system supports it
        path.chmod(0o600)


def ensure_setup(
    env_file: Path,
    *,
    interactive: bool | None = None,
    ask: Callable[[str], str] = input,
    ask_secret: Callable[[str], str] = getpass.getpass,
    say: Callable[[str], None] = show,
    environ: Mapping[str, str] | None = None,
) -> list[str]:
    """Ask for each missing setting, save the answers, and return the keys that were saved.

    A value counts as set when the real environment or the ``.env`` file has it (the environment wins, as in
    :func:`load_settings`). Nothing is asked when not on a terminal (a service, a pipe): the normal
    configuration error then names what is missing. Secrets are typed hidden and never printed.
    """
    if interactive is None:
        interactive = is_interactive()
    if not interactive:
        return []
    known = {**read_env_file(env_file), **{k: v for k, v in (environ or os.environ).items() if v}}
    saved: dict[str, str] = {}

    def secret(prompt: str) -> str:
        for _ in range(3):
            answer = ask_secret(f"{prompt} (hidden): ").strip()
            if answer and answer not in PLACEHOLDER_TOKENS:
                return answer
            say("Nothing typed. Try again, or press Ctrl+C to stop.")
        return ""

    if (
        not known.get("DELIVERY", "").strip()
        or known.get("ANARCHY_BOT_TOKEN", "").strip() in PLACEHOLDER_TOKENS
    ):
        say("First run: a few questions, then the answers are saved in the .env file next to main.py.")
    if not known.get("DELIVERY", "").strip():
        say("\nHow should Anarchy reach the bot?")
        say("  1) ngrok   - a public link for this device, no server needed (free ngrok account)  [default]")
        say("  2) polling - the bot asks Anarchy for news itself; no link, no ngrok")
        choice = ask("Choose 1 or 2: ").strip().lower()
        saved["DELIVERY"] = "polling" if choice in {"2", "polling", "poll", "p"} else "ngrok"
        known["DELIVERY"] = saved["DELIVERY"]
    if known["DELIVERY"].strip().lower() == "ngrok":
        if not known.get(NGROK_TOKEN_KEY, "").strip():
            say(
                f"\nngrok authtoken: free account at https://dashboard.ngrok.com/signup, then {NGROK_TOKEN_URL}"
            )
            if value := secret("ngrok authtoken"):
                saved[NGROK_TOKEN_KEY] = value
        if not known.get(WEBHOOK_SECRET_KEY, "").strip():
            say("\nWebhook secret: shown once when the bot was created; the app can rotate it")
            say("(Anarchy app > your bot > Settings > Developers).")
            if value := secret("Webhook secret"):
                saved[WEBHOOK_SECRET_KEY] = value
    if known.get("ANARCHY_BOT_TOKEN", "").strip() in PLACEHOLDER_TOKENS:
        say("\nThe bot token is in the Anarchy app: your community > settings > bots (a community bot).")
        if token := secret("Community bot token (starts with anb_)"):
            saved["ANARCHY_BOT_TOKEN"] = token
            if not token.startswith("anb_"):
                say("Note: bot tokens normally start with anb_. Check it if the bot cannot sign in.")
    if saved:
        save_env(env_file, saved)
        say(f"\nSaved to {env_file}. To change an answer later, edit that file or delete the line.")
    return list(saved)
