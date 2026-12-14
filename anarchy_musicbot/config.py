"""Settings: environment variables, optionally read from a ``.env`` file. Validated once at start-up."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal

__all__ = [
    "NGROK_TOKEN_KEY",
    "PLACEHOLDER_TOKENS",
    "PREFIX_CHARS",
    "WEBHOOK_SECRET_KEY",
    "ConfigError",
    "Settings",
    "load_settings",
    "read_env_file",
]

PLACEHOLDER_TOKENS: Final = frozenset({"", "anb_replace_me", "replace_me"})
#: What Anarchy allows in a command prefix (1 to 3 of these).
PREFIX_CHARS: Final = "!$%&*+-=~>;"
_TRUE: Final = frozenset({"1", "true", "yes", "on", "y"})
_FALSE: Final = frozenset({"0", "false", "no", "off", "n"})
_DELIVERY: Final = frozenset({"ngrok", "polling", "poll"})
WEBHOOK_SECRET_KEY: Final = "ANARCHY_WEBHOOK_SECRET"
NGROK_TOKEN_KEY: Final = "NGROK_AUTHTOKEN"


class ConfigError(ValueError):
    """A setting is missing or invalid; the message says which one and what is expected."""


@dataclass(frozen=True, slots=True)
class Settings:
    token: str = field(repr=False)
    owner_ids: frozenset[str] = frozenset()
    agent_is_admin: bool = True
    prefix: str = "!"
    """The prefix in use. Starts as ``PREFIX`` (or ``!``) and is settled with Anarchy at start-up (see ``build``)."""
    wanted_prefix: str | None = None
    """``PREFIX`` from the settings: put on the bot in Anarchy at start-up. ``None`` keeps what the bot has."""
    help_image: bool = True
    ui_mode: Literal["text", "embed"] = "text"
    youtube: bool = True
    music_dir: Path | None = None
    default_volume: int = 70
    max_queue: int = 50
    max_track_seconds: int = 30 * 60
    max_rooms: int = 3
    data_dir: Path = Path("data")
    ffmpeg_path: str | None = None
    log_level: str = "INFO"
    delivery: Literal["ngrok", "polling"] = "polling"
    """How Anarchy's events reach the bot: through an ngrok URL (webhook) or by asking Anarchy (polling)."""
    webhook_secret: str | None = field(default=None, repr=False)
    ngrok_token: str | None = field(default=None, repr=False)
    ngrok_domain: str | None = None
    ngrok_region: str | None = None
    ngrok_path: str | None = None
    port: int = 8080


def read_env_file(path: Path) -> dict[str, str]:
    """Parse ``KEY=VALUE`` lines (comments and optional quotes). A missing file is an empty result."""
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return values
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip().removeprefix("export ").strip()] = value
    return values


def _bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw = env.get(key, "").strip().lower()
    if not raw:
        return default
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    raise ConfigError(f"{key} must be true or false, not {raw!r}")


def _int(env: Mapping[str, str], key: str, default: int, low: int, high: int) -> int:
    raw = env.get(key, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{key} must be a whole number, not {raw!r}") from None
    if not low <= value <= high:
        raise ConfigError(f"{key} must be between {low} and {high}, not {value}")
    return value


def load_settings(env: Mapping[str, str] | None = None, *, env_file: Path | str | None = ".env") -> Settings:
    """Build :class:`Settings`. Real environment variables win over the ``.env`` file.

    Pass ``env`` (a plain mapping) in tests; then the real environment is not read at all.
    """
    merged: dict[str, str] = {}
    if env is None:
        if env_file is not None:
            merged.update(read_env_file(Path(env_file)))
        merged.update({k: v for k, v in os.environ.items() if v != ""})
    else:
        merged.update(env)

    token = merged.get("ANARCHY_BOT_TOKEN", "").strip()
    if token in PLACEHOLDER_TOKENS:
        raise ConfigError(
            "ANARCHY_BOT_TOKEN is not set. Run `python main.py` to be asked for it, or put the "
            "community bot token in the .env file."
        )
    owner_ids = frozenset(p.strip() for p in merged.get("ANARCHY_OWNER_IDS", "").split(",") if p.strip())
    ui_mode = merged.get("UI_MODE", "text").strip().lower() or "text"
    if ui_mode not in ("text", "embed"):
        raise ConfigError(f"UI_MODE must be text or embed, not {ui_mode!r}")
    music_dir_raw = merged.get("MUSIC_DIR", "").strip()
    music_dir = Path(music_dir_raw).expanduser() if music_dir_raw else None
    if music_dir is not None and not music_dir.is_dir():
        raise ConfigError(f"MUSIC_DIR is not a folder: {music_dir}")
    youtube = _bool(merged, "YOUTUBE", True)
    if not youtube and music_dir is None:
        raise ConfigError("Nothing to play from: set YOUTUBE=true or MUSIC_DIR to a folder.")
    wanted_prefix = merged.get("PREFIX", "").strip() or None
    if wanted_prefix is not None and not (
        1 <= len(wanted_prefix) <= 3 and all(ch in PREFIX_CHARS for ch in wanted_prefix)
    ):
        raise ConfigError(f"PREFIX must be 1 to 3 of these characters: {' '.join(PREFIX_CHARS)}")
    delivery_raw = merged.get("DELIVERY", "polling").strip().lower() or "polling"
    if delivery_raw not in _DELIVERY:
        raise ConfigError(f"DELIVERY must be ngrok or polling, not {delivery_raw!r}")
    delivery: Literal["ngrok", "polling"] = "ngrok" if delivery_raw == "ngrok" else "polling"
    webhook_secret = merged.get(WEBHOOK_SECRET_KEY, "").strip() or None
    ngrok_token = merged.get(NGROK_TOKEN_KEY, "").strip() or None
    if delivery == "ngrok":
        missing = [
            name
            for name, value in ((WEBHOOK_SECRET_KEY, webhook_secret), (NGROK_TOKEN_KEY, ngrok_token))
            if value is None
        ]
        if missing:
            raise ConfigError(
                f"{' and '.join(missing)} {'is' if len(missing) == 1 else 'are'} not set (DELIVERY=ngrok). "
                "Run `python main.py` to be asked for them, or set DELIVERY=polling."
            )
    return Settings(
        token=token,
        owner_ids=owner_ids,
        agent_is_admin=_bool(merged, "AGENT_IS_ADMIN", True),
        prefix=wanted_prefix or "!",
        wanted_prefix=wanted_prefix,
        help_image=_bool(merged, "HELP_IMAGE", True),
        ui_mode="embed" if ui_mode == "embed" else "text",
        youtube=youtube,
        music_dir=music_dir,
        default_volume=_int(merged, "DEFAULT_VOLUME", 70, 0, 100),
        max_queue=_int(merged, "MAX_QUEUE", 50, 1, 50),
        max_track_seconds=_int(merged, "MAX_TRACK_MINUTES", 30, 1, 30) * 60,
        max_rooms=_int(merged, "MAX_ROOMS", 3, 1, 3),
        data_dir=Path(merged.get("DATA_DIR", "").strip() or "data"),
        ffmpeg_path=merged.get("FFMPEG_PATH", "").strip() or None,
        log_level=(merged.get("LOG_LEVEL", "INFO").strip() or "INFO").upper(),
        delivery=delivery,
        webhook_secret=webhook_secret,
        ngrok_token=ngrok_token,
        ngrok_domain=merged.get("NGROK_DOMAIN", "").strip() or None,
        ngrok_region=merged.get("NGROK_REGION", "").strip().lower() or None,
        ngrok_path=merged.get("NGROK_BIN", "").strip() or None,
        port=_int(merged, "WEBHOOK_PORT", 8080, 1, 65535),
    )
