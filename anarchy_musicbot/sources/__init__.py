"""Music sources: YouTube (yt-dlp) and a local folder."""

from __future__ import annotations

from typing import TYPE_CHECKING

from anarchy_musicbot.config import Settings
from anarchy_musicbot.sources.base import MusicSource, SourceError
from anarchy_musicbot.sources.local import LocalSource
from anarchy_musicbot.sources.youtube import YouTubeSource

if TYPE_CHECKING:
    from AnarchyBot.config import LiveConfig

__all__ = ["MusicSource", "SourceError", "build_sources"]


def build_sources(settings: Settings, live: LiveConfig) -> list[MusicSource]:
    """Local files first (they are exact), then YouTube."""
    sources: list[MusicSource] = []
    if settings.music_dir is not None:
        sources.append(LocalSource(settings.music_dir))
    if settings.youtube:
        sources.append(YouTubeSource(live, max_seconds=settings.max_track_seconds))
    return sources
