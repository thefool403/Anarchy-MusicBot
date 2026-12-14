"""Opt-in check against the real YouTube: ``MUSICBOT_LIVE_TEST=1 pytest tests/test_live_youtube.py``.

Needs network, yt-dlp and ffmpeg. It searches, resolves one short track and decodes audio until it hears a sound.
It never touches Anarchy or a live room.
"""

from __future__ import annotations

import os
import shutil

import pytest
from AnarchyBot import LiveConfig

from anarchy_musicbot.sources.youtube import YouTubeSource

pytestmark = pytest.mark.skipif(
    os.environ.get("MUSICBOT_LIVE_TEST") != "1" or shutil.which("ffmpeg") is None,
    reason="set MUSICBOT_LIVE_TEST=1 (and have ffmpeg) to run the live YouTube check",
)


async def test_search_resolve_and_decode_one_second() -> None:
    source = YouTubeSource(LiveConfig(), max_seconds=30 * 60)
    tracks = await source.search("daft punk around the world official audio", 5)
    assert tracks, "the search returned nothing"
    assert all(t.source == "youtube" and len(t.ref) == 11 for t in tracks)
    # a normal (not live, not too long) video must be playable end to end
    opened = None
    for track in tracks:
        if track.duration and track.duration <= 30 * 60:
            opened = await source.open(track, None)  # type: ignore[arg-type]
            break
    assert opened is not None, "no playable track among the results"
    heard = False
    count = 0
    try:
        while count < 1500 and not heard:  # up to 30 s of audio; songs often open with silence
            frame = await opened.read_frame()
            assert frame is not None and len(frame.samples) == 1920
            heard = any(frame.samples)
            count += 1
    finally:
        await opened.aclose()
    assert heard, "decoded audio was all silence"
