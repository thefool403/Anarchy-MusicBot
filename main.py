"""Anarchy MusicBot. Open a terminal, go to this folder and run:  python main.py

The first run asks for the settings it does not have yet (bot token, ngrok) and saves them in ``.env``.
Then it starts the bot and, with ngrok delivery, prints the public link to paste into the Anarchy app.
Works the same on Windows, macOS, Linux and Android (Termux). Needs Python 3.11 or newer.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REQUIREMENTS = HERE / "requirements.txt"
# import name -> pip name, for a friendly message before the real imports fail
NEEDED = {
    "AnarchyBot": "AnarchyBots",
    "livekit.rtc": "livekit",
    "yt_dlp": "yt-dlp",
    "yt_dlp_ejs": "yt-dlp-ejs",
    "pyngrok": "pyngrok",
    "rich": "rich",
}


def _installed(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):  # a dotted name whose parent package is missing
        return False


def _wants_install() -> bool:
    """Ask once, only when a person is at the terminal (a service or pipe never installs by itself)."""
    if sys.stdin is None or not sys.stdin.isatty():
        return False
    try:
        return input("Install them now? [Y/n] ").strip().lower() in {"", "y", "yes"}
    except EOFError:  # Windows says NUL is a terminal; reading it ends at once
        return False


def ensure_dependencies() -> None:
    """Make sure the packages are installed; offer to install them when this is a terminal."""
    missing = [pip for module, pip in NEEDED.items() if not _installed(module)]
    if not missing:
        return
    command = [sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS)]
    print(f"Missing packages: {', '.join(missing)}")
    if _wants_install():
        if subprocess.call(command) == 0:
            importlib.invalidate_caches()
            if all(_installed(module) for module in NEEDED):
                return
            print("Installed. Run `python main.py` again so Python sees the new packages.")
            raise SystemExit(0)
        print("The install failed; the message above says why (see README.md, Troubleshooting).")
        raise SystemExit(1)
    print(f"Install them with:  {' '.join(command)}")
    raise SystemExit(1)


def main() -> int:
    if sys.version_info < (3, 11):  # noqa: UP036 - the project says 3.11+, this explains it kindly
        print(f"Python 3.11 or newer is needed; this is {sys.version.split()[0]}.")
        return 1
    os.chdir(HERE)  # .env and data/ live next to this file, wherever the command was typed
    for stream in (sys.stdout, sys.stderr):  # old Windows consoles cannot print every character
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ensure_dependencies()
    from anarchy_musicbot.cli import main as run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
