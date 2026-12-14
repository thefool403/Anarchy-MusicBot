"""PREFIX in .env, the settings file that documents every option, and song links in embeds."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest
from AnarchyBot.exceptions import AnarchyError

from anarchy_musicbot.app import settle_prefix
from anarchy_musicbot.config import ConfigError, load_settings
from anarchy_musicbot.models import Track
from anarchy_musicbot.ui import UI
from tests.conftest import World

ROOT = Path(__file__).resolve().parent.parent
BASE = {"ANARCHY_BOT_TOKEN": "anb_x"}


# ----------------------------------------------------------------------------- reading PREFIX
def test_prefix_is_empty_by_default_which_means_keep_the_bots_own() -> None:
    settings = load_settings(BASE)
    assert settings.wanted_prefix is None and settings.prefix == "!"


@pytest.mark.parametrize("prefix", ["!", "$", ">>", "~!;"])
def test_allowed_prefixes_are_read(prefix: str) -> None:
    settings = load_settings({**BASE, "PREFIX": prefix})
    assert settings.wanted_prefix == prefix == settings.prefix


@pytest.mark.parametrize("prefix", ["a", "!!!!", "?", "/", "ab", "!a"])
def test_a_prefix_anarchy_would_refuse_is_caught_at_start(prefix: str) -> None:
    with pytest.raises(ConfigError, match="PREFIX must be 1 to 3 of these characters"):
        load_settings({**BASE, "PREFIX": prefix})


def test_help_image_can_be_switched_off() -> None:
    assert load_settings(BASE).help_image is True
    assert load_settings({**BASE, "HELP_IMAGE": "false"}).help_image is False


# ------------------------------------------------------------------- settling it with Anarchy
async def test_a_prefix_in_the_settings_is_put_on_the_bot_in_anarchy(world: World) -> None:
    settings = dataclasses.replace(world.bot.settings, wanted_prefix="$", prefix="$")
    settled = await settle_prefix(world.client, settings, "!")
    assert settled.prefix == "$" and world.fake_bot.command_prefix == "$"


async def test_without_a_prefix_in_the_settings_the_bots_own_is_kept_and_nothing_is_written(
    world: World,
) -> None:
    before = len(world.server.requests)
    settled = await settle_prefix(world.client, world.bot.settings, "%")
    assert (
        settled.prefix == "%"
        and len(world.server.requests) == before
        and world.fake_bot.command_prefix != "%"
    )


async def test_a_prefix_that_already_matches_is_not_written_again(world: World) -> None:
    settings = dataclasses.replace(world.bot.settings, wanted_prefix="!", prefix="!")
    before = len(world.server.requests)
    assert (await settle_prefix(world.client, settings, "!")).prefix == "!"
    assert len(world.server.requests) == before


async def test_if_anarchy_refuses_the_change_the_bot_keeps_its_prefix(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def refused(prefix: str) -> object:
        raise AnarchyError("not allowed")

    monkeypatch.setattr(world.client.profile, "set_command_prefix", refused)
    settings = dataclasses.replace(world.bot.settings, wanted_prefix="$", prefix="$")
    with caplog.at_level("WARNING"):
        settled = await settle_prefix(world.client, settings, "!")
    assert settled.prefix == "!" and "Could not change the command prefix to $" in caplog.text


# --------------------------------------------------------------------------- .env.example
def _documented_keys() -> set[str]:
    keys: set[str] = set()
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^#?\s*([A-Z][A-Z0-9_]+)=", line)
        if match:
            keys.add(match.group(1))
    return keys


def test_env_example_documents_every_setting_the_program_reads() -> None:
    source = (ROOT / "anarchy_musicbot" / "config.py").read_text(encoding="utf-8")
    read = set(re.findall(r'(?:merged\.get|_bool|_int)\((?:merged,\s*)?"([A-Z][A-Z0-9_]+)"', source))
    read |= {"ANARCHY_WEBHOOK_SECRET", "NGROK_AUTHTOKEN"}  # read through the *_KEY constants in config.py
    missing = sorted(read - _documented_keys())
    assert not missing, f"not in .env.example: {missing}"
    assert {"PREFIX", "HELP_IMAGE", "DELIVERY", "ANARCHY_OWNER_IDS", "UI_MODE"} <= _documented_keys()


def test_env_example_loads_as_a_valid_settings_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Copying the example and filling the token must give a working configuration."""
    text = (ROOT / ".env.example").read_text(encoding="utf-8").replace("anb_replace_me", "anb_real_token")
    text = text.replace("DELIVERY=ngrok", "DELIVERY=polling")
    target = tmp_path / ".env"
    target.write_text(text, encoding="utf-8")
    for key in ("ANARCHY_BOT_TOKEN", "DELIVERY", "PREFIX", "HELP_IMAGE"):  # the real environment would win
        monkeypatch.delenv(key, raising=False)
    settings = load_settings(env_file=target)
    assert settings.token == "anb_real_token" and settings.wanted_prefix is None


# ----------------------------------------------------------------------------- song links
def test_in_embed_mode_the_card_title_links_to_the_song() -> None:
    track = Track("youtube", "abcdefghijk", "Song", requested_by="Ana", duration=200)
    embed = UI("!", "embed").now_playing(track)["embed"].to_wire()
    assert embed["url"] == "https://www.youtube.com/watch?v=abcdefghijk"
    assert "url" not in UI("!", "embed").say("x") and "▸ Link:" not in str(embed)


def test_a_local_file_has_no_link() -> None:
    track = Track("local", "song.mp3", "Song", requested_by="Ana", duration=200)
    assert "Link:" not in UI("!", "text").now_playing(track)["content"]
