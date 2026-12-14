"""The bot's only persistent state: one small JSON file (chat music modes and DJs, playlists, room volumes).

Single process, single event loop: no locking is needed. Writes are atomic (temp file + replace) and a
corrupt or hand-edited file never stops the bot: unreadable parts fall back to defaults.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

from anarchy_musicbot.models import Track

__all__ = ["MAX_DJS", "MAX_PLAYLISTS", "MAX_PLAYLIST_TRACKS", "ChatPrefs", "Playlist", "Store"]

_LOG: Final = logging.getLogger("anarchy_musicbot.store")
MusicMode = Literal["everyone", "dj", "admin"]
MODES: Final[tuple[str, ...]] = ("everyone", "dj", "admin")
MAX_DJS: Final = 50
MAX_PLAYLISTS: Final = 50
MAX_PLAYLIST_TRACKS: Final = 100
_NAME: Final = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


@dataclass(slots=True)
class ChatPrefs:
    mode: MusicMode = "everyone"
    djs: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Playlist:
    owner_uid: str
    tracks: list[Track] = field(default_factory=list)


def normalize_playlist_name(text: str) -> str | None:
    """Lower-case a name; ``None`` unless it is 1-32 of ``a-z 0-9 _ -`` starting with a letter or digit."""
    name = text.strip().lower()
    return name if _NAME.fullmatch(name) else None


class Store:
    def __init__(self, path: Path | None = None) -> None:
        """``path=None`` keeps everything in memory (tests)."""
        self._path = path
        self.chats: dict[str, ChatPrefs] = {}
        self.playlists: dict[str, Playlist] = {}
        self.volumes: dict[str, int] = {}
        self._load()

    # ------------------------------------------------------------------ chat prefs
    def prefs(self, chat_id: str) -> ChatPrefs:
        return self.chats.get(chat_id) or ChatPrefs()

    def set_mode(self, chat_id: str, mode: MusicMode) -> None:
        self.chats.setdefault(chat_id, ChatPrefs()).mode = mode
        self._prune_chat(chat_id)
        self.save()

    def add_dj(self, chat_id: str, uid: str) -> bool:
        prefs = self.chats.setdefault(chat_id, ChatPrefs())
        if uid in prefs.djs or len(prefs.djs) >= MAX_DJS:
            self._prune_chat(chat_id)
            return False
        prefs.djs.append(uid)
        self.save()
        return True

    def remove_dj(self, chat_id: str, uid: str) -> bool:
        prefs = self.chats.get(chat_id)
        if prefs is None or uid not in prefs.djs:
            return False
        prefs.djs.remove(uid)
        self._prune_chat(chat_id)
        self.save()
        return True

    def _prune_chat(self, chat_id: str) -> None:
        prefs = self.chats.get(chat_id)
        if prefs is not None and prefs.mode == "everyone" and not prefs.djs:
            del self.chats[chat_id]

    # --------------------------------------------------------------------- volumes
    def set_volume(self, room_id: str, volume: int) -> None:
        if self.volumes.get(room_id) != volume:
            self.volumes[room_id] = volume
            self.save()

    # ------------------------------------------------------------------ persistence
    def save(self) -> None:
        if self._path is None:
            return
        data = {
            "v": 1,
            "chats": {k: {"mode": p.mode, "djs": p.djs} for k, p in self.chats.items()},
            "playlists": {
                n: {"owner": p.owner_uid, "tracks": [t.to_json() for t in p.tracks]}
                for n, p in self.playlists.items()
            },
            "volumes": self.volumes,
        }
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError as exc:
            _LOG.warning("could not save %s: %s", self._path, type(exc).__name__)

    def _load(self) -> None:
        if self._path is None or not self._path.is_file():
            return
        try:
            raw: Any = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _LOG.warning("state file %s is unreadable; starting empty", self._path)
            return
        if not isinstance(raw, dict):
            return
        for chat_id, item in _dict(raw.get("chats")).items():
            mode = item.get("mode") if isinstance(item, dict) else None
            djs = item.get("djs") if isinstance(item, dict) else None
            self.chats[str(chat_id)] = ChatPrefs(
                mode=mode if mode in MODES else "everyone",
                djs=[d for d in djs if isinstance(d, str)][:MAX_DJS] if isinstance(djs, list) else [],
            )
        for name, item in _dict(raw.get("playlists")).items():
            if not isinstance(item, dict) or normalize_playlist_name(str(name)) is None:
                continue
            raw_tracks = item.get("tracks")
            parsed = (Track.from_json(x) for x in raw_tracks) if isinstance(raw_tracks, list) else ()
            tracks = [t for t in parsed if t is not None][:MAX_PLAYLIST_TRACKS]
            self.playlists[str(name)] = Playlist(owner_uid=str(item.get("owner", "")), tracks=tracks)
        for room_id, volume in _dict(raw.get("volumes")).items():
            if isinstance(volume, int) and not isinstance(volume, bool) and 0 <= volume <= 100:
                self.volumes[str(room_id)] = volume


def _dict(value: Any) -> dict[Any, Any]:
    return value if isinstance(value, dict) else {}
