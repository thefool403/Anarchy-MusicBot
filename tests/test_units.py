"""Pure-code tests: settings, text helpers, permissions, saved state, volume, stream decoding, safety checks."""

from __future__ import annotations

import array
import asyncio
import sys
from pathlib import Path

import pytest
from AnarchyBot import LiveConfig
from AnarchyBot.live import AudioFrame, AudioSourceError, PCMSource

from anarchy_musicbot import audio
from anarchy_musicbot.access import Access
from anarchy_musicbot.audio import StreamSource, VolumeSource, scale_frame, stream_args
from anarchy_musicbot.config import ConfigError, Settings, load_settings, read_env_file
from anarchy_musicbot.models import Track
from anarchy_musicbot.sources.base import SourceError
from anarchy_musicbot.sources.youtube import YouTubeSource, _download_args, _reason
from anarchy_musicbot.store import Playlist, Store, normalize_playlist_name
from anarchy_musicbot.text import (
    clean_query,
    clip,
    fmt_duration,
    looks_like_link,
    parse_index,
    parse_volume,
)
from anarchy_musicbot.ui import UI, Card

# ------------------------------------------------------------------------------------------ config


def test_settings_defaults_and_overrides(tmp_path: Path) -> None:
    s = load_settings({"ANARCHY_BOT_TOKEN": "anb_x", "ANARCHY_OWNER_IDS": "a, b ,,c", "MAX_QUEUE": "10"})
    assert s.owner_ids == {"a", "b", "c"}
    assert (s.max_queue, s.default_volume, s.max_rooms, s.ui_mode, s.youtube) == (10, 70, 3, "text", True)
    assert s.max_track_seconds == 1800
    assert "anb_x" not in repr(s)  # the token never shows up in logs


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"ANARCHY_BOT_TOKEN": "anb_replace_me"},
        {"ANARCHY_BOT_TOKEN": "t", "UI_MODE": "fancy"},
        {"ANARCHY_BOT_TOKEN": "t", "MAX_ROOMS": "4"},
        {"ANARCHY_BOT_TOKEN": "t", "MAX_QUEUE": "many"},
        {"ANARCHY_BOT_TOKEN": "t", "YOUTUBE": "maybe"},
        {"ANARCHY_BOT_TOKEN": "t", "YOUTUBE": "false"},  # nothing left to play from
        {"ANARCHY_BOT_TOKEN": "t", "MUSIC_DIR": "Z:/definitely/not/here"},
        {"ANARCHY_BOT_TOKEN": "t", "PREFIX": "toolong"},
    ],
)
def test_settings_reject_bad_values(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        load_settings(env)


def test_env_file_is_read_and_real_environment_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        '# comment\nexport ANARCHY_BOT_TOKEN="anb_file"\nDEFAULT_VOLUME=30\nJUNK\n', encoding="utf-8"
    )
    assert read_env_file(env_file) == {"ANARCHY_BOT_TOKEN": "anb_file", "DEFAULT_VOLUME": "30"}
    assert read_env_file(tmp_path / "missing") == {}
    monkeypatch.setenv("DEFAULT_VOLUME", "55")
    monkeypatch.delenv("ANARCHY_BOT_TOKEN", raising=False)
    s = load_settings(env_file=env_file)
    assert (s.token, s.default_volume) == ("anb_file", 55)


# -------------------------------------------------------------------------------------------- text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("https://youtu.be/x", True),
        ("www.youtube.com/watch", True),
        ("youtube.com/watch?v=1", True),
        ("daft punk one more time", False),
        ("lofi hip hop", False),
        ("ftp://host/file", True),
    ],
)
def test_links_are_detected(text: str, expected: bool) -> None:
    assert looks_like_link(text) is expected


def test_text_helpers() -> None:
    assert fmt_duration(65) == "1:05"
    assert fmt_duration(3725) == "1:02:05"
    assert fmt_duration(None) == "?:??"
    assert clean_query("  a\x00b \n  c ") == "a b c"
    assert len(clean_query("x" * 500)) == 80
    assert clip("a" * 50, 10).endswith("…") and len(clip("a" * 50, 10)) == 10
    assert (parse_index("3"), parse_index("0"), parse_index("100"), parse_index("x"), parse_index("٣")) == (
        3,
        None,
        None,
        None,
        None,
    )
    assert (
        parse_volume("40"),
        parse_volume("40%"),
        parse_volume("101"),
        parse_volume("-1"),
        parse_volume(""),
    ) == (40, 40, None, None, None)


# ------------------------------------------------------------------------------------- permissions


@pytest.mark.parametrize(
    ("mode", "djs", "role", "uid", "expected"),
    [
        ("everyone", [], None, "u", False),  # plain member
        ("everyone", [], 101, "u", True),  # leader
        ("everyone", [], 102, "u", True),  # curator
        ("everyone", ["u"], None, "u", True),  # listed DJ
        ("dj", [], 101, "u", False),  # staff alone is not enough in dj mode
        ("dj", ["u"], None, "u", True),
        ("admin", ["u"], 101, "u", False),  # not even a listed DJ
        ("admin", [], 100, "u", True),  # the Agent is an owner
        ("dj", [], 100, "u", True),
        ("everyone", [], 999, "u", False),  # unknown role fails closed
    ],
)
def test_access_truth_table(mode: str, djs: list[str], role: int | None, uid: str, expected: bool) -> None:
    store = Store()
    store.set_mode("chat", mode)  # type: ignore[arg-type]
    for dj in djs:
        store.add_dj("chat", dj)
    access = Access(Settings(token="t"), store)
    assert access.can_control("chat", uid, role) is expected


def test_requester_may_act_on_own_track_only_in_everyone_mode() -> None:
    store = Store()
    access = Access(Settings(token="t"), store)
    assert access.can_control("c", "me", None, requester_uid="me")
    assert not access.can_control("c", "me", None, requester_uid="someone-else")
    store.set_mode("c", "dj")
    assert not access.can_control("c", "me", None, requester_uid="me")


def test_owner_ids_and_agent_switch() -> None:
    owners = Access(Settings(token="t", owner_ids=frozenset({"boss"})), Store())
    assert owners.is_owner("boss", None) and owners.is_owner("x", 100) and not owners.is_owner("x", 101)
    strict = Access(Settings(token="t", agent_is_admin=False), Store())
    assert not strict.is_owner("x", 100)


# --------------------------------------------------------------------------------------- the store


def test_store_round_trip_and_defaults_are_not_stored(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    store = Store(path)
    store.set_mode("c1", "dj")
    store.add_dj("c1", "uid-1")
    assert not store.add_dj("c1", "uid-1")
    store.playlists["chill"] = Playlist("owner", [Track("youtube", "abcdefghijk", "Song", "Chan", 100)])
    store.set_volume("r1", 40)
    store.save()
    again = Store(path)
    assert (again.prefs("c1").mode, again.prefs("c1").djs) == ("dj", ["uid-1"])
    assert again.playlists["chill"].tracks[0].title == "Song" and again.volumes == {"r1": 40}
    again.set_mode("c1", "everyone")
    again.remove_dj("c1", "uid-1")
    assert "c1" not in again.chats  # back to defaults: nothing stored


@pytest.mark.parametrize(
    "junk",
    ["{not json", "[]", '{"chats": 5, "playlists": [], "volumes": "x"}', '{"playlists": {"bad name!": {}}}'],
)
def test_corrupt_state_never_stops_the_bot(tmp_path: Path, junk: str) -> None:
    path = tmp_path / "state.json"
    path.write_text(junk, encoding="utf-8")
    store = Store(path)
    assert store.chats == {} and store.playlists == {} and store.volumes == {}


def test_playlist_names() -> None:
    assert normalize_playlist_name("Chill-1") == "chill-1"
    assert normalize_playlist_name("has space") is None
    assert normalize_playlist_name("-bad") is None
    assert normalize_playlist_name("x" * 33) is None


# ----------------------------------------------------------------------------------------- audio


def _frame(values: list[int]) -> AudioFrame:
    return AudioFrame(array.array("h", values).tobytes(), 48_000, 1, len(values))


def _samples(frame: AudioFrame) -> list[int]:
    out = array.array("h")
    out.frombytes(frame.samples)
    return list(out)


def test_scale_frame_is_exact_and_never_amplifies() -> None:
    assert _samples(scale_frame(_frame([1000, -1000, 32767, -32768]), 0.5, 0.5)) == [500, -500, 16383, -16384]
    assert _samples(scale_frame(_frame([1000] * 4), 0.0, 0.0)) == [0, 0, 0, 0]
    ramp = _samples(scale_frame(_frame([1000] * 4), 0.0, 1.0))
    assert ramp == sorted(ramp) and ramp[0] < ramp[-1] <= 1000


async def test_volume_source_follows_a_live_gain() -> None:
    gain = {"value": 1.0}
    inner = PCMSource(_frame([1000] * 960).samples * 3, sample_rate=48_000, channels=1)
    source = VolumeSource(inner, lambda: gain["value"])
    first = await source.read_frame()
    assert first is not None and set(_samples(first)) == {1000}  # unity: untouched
    gain["value"] = 0.0
    await source.read_frame()  # ramps down inside this frame
    last = await source.read_frame()
    assert last is not None and set(_samples(last)) == {0}


def test_ffmpeg_arguments_are_a_fixed_safe_list() -> None:
    args = stream_args("ffmpeg", sample_rate=48_000, channels=1, max_seconds=60)
    assert args[args.index("-protocol_whitelist") + 1] == "pipe"  # ffmpeg never opens a network address
    assert "-nostdin" in args and args[-1] == "pipe:1" and args[args.index("-t") + 1] == "60"
    assert args[args.index("-i") + 1] == "pipe:0"
    assert not any(a.startswith(("http", "-reconnect")) for a in args)


NOTHING = [sys.executable, "-c", "pass"]  # a downloader that prints nothing
COPY = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"  # a stand-in ffmpeg: stdin to stdout


def _fake_ffmpeg(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    monkeypatch.setattr(audio, "find_ffmpeg", lambda configured=None: "ffmpeg")
    monkeypatch.setattr(audio, "stream_args", lambda *a, **k: [sys.executable, "-c", code])


async def test_stream_source_cuts_frames_and_pads_the_tail(monkeypatch: pytest.MonkeyPatch) -> None:
    # 960 samples = one 20 ms frame = 1920 bytes. Write 2.5 frames.
    _fake_ffmpeg(monkeypatch, "import sys; sys.stdout.buffer.write(bytes(range(256))*15)")
    source = StreamSource(NOTHING)
    await source.start()
    frames = []
    while (frame := await source.read_frame()) is not None:
        frames.append(frame)
    assert [len(f.samples) for f in frames] == [
        1920,
        1920,
    ]  # 3840 bytes: two whole frames, a sliver is dropped
    assert source.position == pytest.approx(0.04)
    await source.aclose()
    await source.aclose()  # idempotent


async def test_stream_source_fails_at_start_when_nothing_decodes(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_ffmpeg(monkeypatch, "pass")
    source = StreamSource(NOTHING)
    with pytest.raises(AudioSourceError):
        await source.start()


async def test_stream_source_times_out_a_stalled_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_ffmpeg(
        monkeypatch,
        "import sys,time; sys.stdout.buffer.write(bytes(1920)); sys.stdout.flush(); time.sleep(30)",
    )
    source = StreamSource(NOTHING, stall_timeout=0.3)
    await source.start()
    assert await source.read_frame() is not None
    with pytest.raises(AudioSourceError):
        await source.read_frame()
    await asyncio.wait_for(source.aclose(), 5)  # the child process is killed, not waited for


async def test_the_downloaders_output_reaches_the_decoder(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_ffmpeg(monkeypatch, COPY)
    upstream = [
        sys.executable,
        "-c",
        "import sys; sys.stdout.buffer.write(bytes(range(256)) * 30)",
    ]  # 7680 bytes
    source = StreamSource(upstream)
    await source.start()
    count = 0
    while await source.read_frame() is not None:
        count += 1
    assert count == 4  # 7680 / 1920 bytes per frame
    await source.aclose()


async def test_a_failed_download_surfaces_what_the_downloader_said(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_ffmpeg(monkeypatch, COPY)
    upstream = [
        sys.executable,
        "-c",
        "import sys; sys.stderr.write('ERROR: Sign in to confirm you are not a bot'); sys.exit(1)",
    ]
    source = StreamSource(upstream)
    with pytest.raises(AudioSourceError):
        await source.start()
    assert "Sign in to confirm" in source.upstream_error


async def test_closing_stops_both_the_downloader_and_the_decoder(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_ffmpeg(
        monkeypatch,
        "import sys,time; sys.stdout.buffer.write(bytes(1920)); sys.stdout.flush(); time.sleep(60)",
    )
    upstream = [sys.executable, "-c", "import time; time.sleep(60)"]
    source = StreamSource(upstream)
    await source.start()
    feeder, decoder = source._feeder, source._proc
    assert feeder is not None and decoder is not None
    await asyncio.wait_for(source.aclose(), 8)
    assert feeder.returncode is not None and decoder.returncode is not None


# ------------------------------------------------------------------------------------- youtube


def test_search_entries_drop_live_and_bad_ids() -> None:
    make = YouTubeSource._track_from
    good = make({"id": "abcdefghijk", "title": "T", "duration": 61.0, "channel": "C"})
    assert good is not None and (good.duration, good.channel, good.url) == (
        61,
        "C",
        "https://www.youtube.com/watch?v=abcdefghijk",
    )
    assert make({"id": "abcdefghijk", "title": "T", "live_status": "is_live"}) is None
    assert make({"id": "abcdefghijk", "title": "T", "live_status": "is_upcoming"}) is None
    assert make({"id": "short", "title": "T"}) is None
    assert make({"id": "abcdefghijk"}) is None
    assert make("junk") is None


def test_failure_reasons_are_chat_safe() -> None:
    assert "verification" in _reason(Exception("Sign in to confirm you're not a bot"))
    assert "rate limiting" in _reason(Exception("HTTP Error 429: Too Many Requests"))
    assert "https://" not in _reason(Exception("failed https://secret.example/token?x=1"))


async def test_youtube_rests_after_a_block() -> None:
    source = YouTubeSource(LiveConfig(), max_seconds=60)

    def blocked(target: str, options: dict[str, object]) -> object:
        raise RuntimeError("HTTP Error 429: Too Many Requests")

    source._extract = blocked  # type: ignore[method-assign,assignment]
    with pytest.raises(SourceError, match="rate limiting"):
        await source.search("anything", 3)
    with pytest.raises(SourceError, match="resting"):  # the second call does not even try
        await source.search("anything", 3)


def test_the_download_command_is_a_fixed_list_for_one_checked_video() -> None:
    args = _download_args("abcdefghijk", 1800)
    assert args[:3] == [sys.executable, "-m", "yt_dlp"]
    assert args[-2:] == ["--", "https://www.youtube.com/watch?v=abcdefghijk"]
    assert args[args.index("-o") + 1] == "-" and "--ignore-config" in args
    assert args[args.index("--match-filters") + 1] == "!is_live & duration <=? 1800"


def test_more_failure_reasons() -> None:
    assert "longer than the track limit" in _reason(
        Exception("abc does not pass filter (!is_live), skipping")
    )
    assert "not available" in _reason(Exception("ERROR: This video is unavailable"))


async def test_youtube_turns_the_downloaders_error_into_a_chat_safe_reason_and_rests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from anarchy_musicbot.sources import youtube

    _fake_ffmpeg(monkeypatch, COPY)
    monkeypatch.setattr(
        youtube,
        "_download_args",
        lambda *a: [
            sys.executable,
            "-c",
            "import sys; sys.stderr.write('ERROR: HTTP Error 429: Too Many Requests https://x.test/secret?t=1'); sys.exit(1)",
        ],
    )
    source = YouTubeSource(LiveConfig(), max_seconds=60)
    with pytest.raises(SourceError, match="rate limiting") as caught:
        await source.open(Track("youtube", "abcdefghijk", "x"), None)  # type: ignore[arg-type]
    assert "https://" not in str(caught.value)
    with pytest.raises(SourceError, match="resting"):  # the next call does not even start a download
        await source.open(Track("youtube", "abcdefghijk", "x"), None)  # type: ignore[arg-type]


async def test_youtube_refuses_a_track_that_is_too_long_before_downloading() -> None:
    source = YouTubeSource(LiveConfig(), max_seconds=60)
    with pytest.raises(SourceError, match="longer than the track limit"):
        await source.open(Track("youtube", "abcdefghijk", "x", duration=61), None)  # type: ignore[arg-type]


async def test_youtube_refuses_a_bad_id_without_asking_the_network() -> None:
    source = YouTubeSource(LiveConfig(), max_seconds=60)
    with pytest.raises(SourceError):
        await source.open(Track("youtube", "../../etc/passwd", "x"), None)  # type: ignore[arg-type]


# --------------------------------------------------------------------------------------- the UI


def test_text_card_shape() -> None:
    out = UI("!", "text").render(Card("Queue", ["one", "two"], "▸ Controls: !clear"))["content"]
    assert out.splitlines() == ["**Queue**", "────────────────────", "▸ one", "▸ two", "▸ Controls: !clear"]


def test_embed_card_shape() -> None:
    out = UI("!", "embed").render(Card("Queue", ["one"]))
    assert "content" not in out and out["embed"].title == "Queue" and out["embed"].description == "▸ one"


def test_cards_never_exceed_the_message_limit() -> None:
    ui = UI()
    tracks = [Track("youtube", "abcdefghijk", "T" * 300, "C" * 300, 100, "R" * 100) for _ in range(40)]
    for message in (
        ui.queue(tracks[0], tracks, 1, loop="off", paused=False, controls=True),
        ui.results("q" * 80, tracks[:8], in_room=False),
    ):
        assert len(message["content"]) <= 2000


def test_now_playing_hides_controls_from_people_who_cannot_use_them() -> None:
    track = Track("youtube", "abcdefghijk", "Song", "Chan", 195, "Ana")
    ui = UI("!")
    with_controls = ui.now_playing(track, elapsed=42, upcoming=[track], controls=True)["content"]
    assert "Length: 0:42 / 3:15" in with_controls and "Controls: !pause · !skip" in with_controls
    without = ui.now_playing(track, elapsed=None, paused=True, controls=False)["content"]
    assert (
        without.startswith("**Paused**") and "Controls" not in without and "Next: Nothing queued" in without
    )
