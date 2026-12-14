"""The terminal: what the bot summary says, and how commands, API calls and the link are shown."""

from __future__ import annotations

import dataclasses
import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from AnarchyBot import AsyncAnarchyClient
from rich.console import Console

from anarchy_musicbot.console import MusicConsole, bot_summary
from tests.conftest import World

LINK = "https://abcd-12-34.ngrok-free.app/hook"
RULE, END = "=" * 64, "-" * 64


def make_console(
    *, color: bool = False, secrets: tuple[str, ...] = ("topsecret",)
) -> tuple[MusicConsole, io.StringIO]:
    buffer = io.StringIO()
    terminal = Console(
        file=buffer,
        force_terminal=color,
        color_system="standard" if color else None,
        width=120,
        legacy_windows=False,
    )
    console = MusicConsole(secrets=secrets, terminal=terminal)
    console.prefix = "!"
    return console, buffer


def sdk_guide(console: MusicConsole, *, link: str | None = LINK) -> None:
    """Say what the SDK's start-up guide says (the long block the console shortens)."""
    lines = [
        "",
        RULE,
        " Anarchy Bot SDK 0.3.2 - webhook server",
        RULE,
        "SETUP CHECKLIST",
        "  [ok] Public tunnel online (ngrok)",
        "",
        "YOUR PUBLIC WEBHOOK URL (copy exactly):",
        f"  {link}" if link else "  (none)",
        "",
        "DO THESE STEPS NOW",
        "  1. Open the Anarchy app > your bot > Settings > Developers > Webhook URL.",
        "",
        "Type  help  for commands (logs on/off, test, status, quit). Ctrl+C stops everything.",
        END,
    ]
    for line in lines:
        console.say(line)


def message_event(
    text_args: tuple[str, ...] = ("daft", "punk"), *, nickname: str | None = "Ana", role: int | None = None
) -> SimpleNamespace:
    author = SimpleNamespace(nickname=nickname, role=role, uid="11111111-2222-4333-8444-555555555555")
    return SimpleNamespace(
        type="message",
        thread_id="48213",
        message=SimpleNamespace(author=author),
        command=SimpleNamespace(name="play", args=text_args),
    )


# ----------------------------------------------------------------------------- summary (pure)
async def summary(world: World, link: str | None = None, **overrides: object):
    identity = await world.client.me()
    caps = await world.client.capabilities()
    settings = dataclasses.replace(world.bot.settings, **overrides)  # type: ignore[arg-type]
    return bot_summary(identity, caps, settings, link)


async def test_summary_has_name_kind_bot_id_and_chats(world: World) -> None:
    card = await summary(world)
    assert (card.name, card.bot_id) == ("Music", world.fake_bot.bot_id)
    assert card.kind == "community bot, live rooms up to 3" and card.chats == "1: General"
    assert not card.todo and not card.problems and card.ok


async def test_a_developer_bot_is_a_problem(world: World) -> None:
    dev = world.server.create_bot(kind="developer", name="Dev")
    client = AsyncAnarchyClient(dev.token, httpx_transport=world.server.async_transport())
    try:
        identity, caps = await client.me(), await client.capabilities()
    finally:
        await client.aclose()
    card = bot_summary(identity, caps, world.bot.settings)
    assert card.bot_id == dev.bot_id and any("cannot join live rooms" in p for p in card.problems)


async def test_ngrok_without_a_saved_webhook_says_to_paste_the_link(world: World) -> None:
    card = await summary(world, LINK, delivery="ngrok", webhook_secret="s", ngrok_token="t")
    assert any("Paste the link above" in t for t in card.todo)


async def test_a_saved_webhook_that_matches_the_link_is_ok_and_a_different_one_is_not(world: World) -> None:
    world.server.allow_insecure_webhooks = True
    world.server.set_webhook(world.fake_bot, LINK, secret="s", handler=lambda raw, headers: 200)
    same = await summary(world, LINK, delivery="ngrok", webhook_secret="s", ngrok_token="t")
    other = await summary(
        world, "https://new-name.ngrok-free.app/hook", delivery="ngrok", webhook_secret="s", ngrok_token="t"
    )
    assert any("matches the link" in t for t in same.ok) and not same.todo
    assert any("another webhook URL" in t for t in other.todo)


async def test_polling_with_a_saved_webhook_is_a_problem(world: World) -> None:
    identity = await world.client.me()
    caps = dataclasses.replace(await world.client.capabilities(), events_mode="webhook")
    card = bot_summary(identity, caps, world.bot.settings)
    assert any("still saved in the Anarchy app" in p for p in card.problems)


async def test_chat_titles_cannot_inject_terminal_codes_and_long_lists_are_short(world: World) -> None:
    nasty = world.server.add_thread(thread_id="777", title="Evil\x1b[31m\x07 room")
    world.server.add_bot_to_thread(world.fake_bot, nasty)
    for n in range(4):
        world.server.add_bot_to_thread(
            world.fake_bot, world.server.add_thread(thread_id=str(900 + n), title=f"T{n}")
        )
    card = await summary(world)
    assert "\x1b" not in card.chats and "\x07" not in card.chats and "more" in card.chats


# ----------------------------------------------------------------------------- the console itself
def test_the_long_sdk_guide_becomes_a_short_panel_with_the_highlighted_link() -> None:
    console, out = make_console()
    sdk_guide(console)
    text = out.getvalue()
    assert LINK in text and "LINK" in text and "NEXT" in text and "KEYS" in text
    assert "SETUP CHECKLIST" not in text and "DO THESE STEPS" not in text
    assert text.count("\n") <= 8
    assert console.link == LINK


def test_without_a_public_link_the_sdk_text_is_shown_untouched() -> None:
    console, out = make_console()
    sdk_guide(console, link=None)
    assert "SETUP CHECKLIST" in out.getvalue()


def test_an_unknown_guide_shape_is_not_swallowed_forever() -> None:
    console, out = make_console()
    console.say(RULE)
    for n in range(80):
        console.say(f"line {n}")
    console.say("hello after")
    assert "hello after" in out.getvalue() and "line 0" in out.getvalue()


def test_colours_and_backgrounds_are_used_on_a_terminal_and_not_off_it() -> None:
    colored, out = make_console(color=True)
    sdk_guide(colored)
    shown = out.getvalue()
    assert "\x1b[" in shown and "44m" in shown  # the blue badge background
    plain, plain_out = make_console(color=False)
    sdk_guide(plain)
    assert "\x1b" not in plain_out.getvalue()


def test_a_command_line_shows_who_what_and_where() -> None:
    console, out = make_console()
    console.chats["48213"] = "General"
    console.on_event(message_event(role=101))
    line = out.getvalue()
    assert "CMD" in line and "Ana" in line and "leader" in line and "11111111" in line
    assert "!play daft punk" in line and "in General" in line


def test_ordinary_chat_messages_and_hidden_logs_print_nothing() -> None:
    console, out = make_console()
    plain = message_event()
    plain.command = None
    console.on_event(plain)
    console.set_logs("events off")
    console.on_event(message_event())
    assert out.getvalue() == ""


def test_user_text_is_never_read_as_markup_or_terminal_codes() -> None:
    console, out = make_console()
    console.on_event(
        message_event(("[bold red]hi[/]", "\x1b[2J"), nickname="[link=http://evil]Eve\x07[/link]")
    )
    text = out.getvalue()
    assert "[bold red]hi[/]" in text and "[link=http://evil]Eve[/link]" in text
    assert "\x1b" not in text and "\x07" not in text


def test_secrets_never_reach_the_terminal() -> None:
    console, out = make_console()
    console.on_event(message_event(("topsecret",)))
    console.say("the token is topsecret")
    console.tunnel_log("warning", "ngrok said topsecret")
    assert "topsecret" not in out.getvalue()


def test_room_and_chat_events_are_one_line_each() -> None:
    console, out = make_console()
    console.on_event(
        SimpleNamespace(type="thread.added", thread_id="1", thread=SimpleNamespace(title="Music"))
    )
    console.on_event(SimpleNamespace(type="room.ready", thread_id="1"))
    console.on_event(SimpleNamespace(type="room.kicked", thread_id="1", retry_after=1800))
    console.on_event(SimpleNamespace(type="room.end", thread_id="1"))
    lines = out.getvalue().strip().splitlines()
    assert len(lines) == 4
    assert (
        "added to" in lines[0]
        and "ready in Music" in lines[1]
        and "kicked from Music" in lines[2]
        and "ended in" in lines[3]
    )


def test_only_bad_webhook_deliveries_are_shown() -> None:
    console, out = make_console()
    console.on_webhook(
        "POST", "/hook", SimpleNamespace(action="accepted", status=200, reason=None, event_id="x"), 1.0
    )  # type: ignore[arg-type]
    assert out.getvalue() == ""
    console.on_webhook(
        "POST",
        "/hook",
        SimpleNamespace(action="rejected", status=401, reason="bad_signature", event_id=None),
        1.0,
    )  # type: ignore[arg-type]
    assert "rejected 401" in out.getvalue() and "bad_signature" in out.getvalue()
    assert console.counts["webhook_accepted"] == 1 and console.counts["webhook_rejected"] == 1


def api_info(method: str, endpoint: str, status: int = 200) -> SimpleNamespace:
    return SimpleNamespace(
        request=SimpleNamespace(method=method, endpoint=endpoint),
        http_status=status,
        duration=0.087,
        will_retry=False,
        retry_delay=None,
    )


def test_api_calls_are_one_line_with_method_path_status_and_time() -> None:
    console, out = make_console()
    console._api_response(api_info("POST", "POST /threads/:threadId/messages"))  # type: ignore[arg-type]
    console._api_response(api_info("GET", "GET /me", 401))  # type: ignore[arg-type]
    console._api_response(api_info("GET", "GET /events"))  # type: ignore[arg-type]  # polling noise, hidden
    first, second = out.getvalue().strip().splitlines()
    assert (
        "API" in first and "POST /threads/:threadId/messages" in first and "200" in first and "87ms" in first
    )
    assert "GET /me" in second and "401" in second
    assert console.counts["api_ok"] == 2 and console.counts["api_failed"] == 1


def test_api_logging_can_be_turned_off_with_the_sdk_command() -> None:
    console, out = make_console()
    console.set_logs("api off")
    console._api_response(api_info("POST", "POST /x"))  # type: ignore[arg-type]
    assert out.getvalue() == ""


def test_ngroks_goodbye_message_is_not_shown_as_a_warning() -> None:
    console, out = make_console()
    console.tunnel_log("warning", "Stopping forwarder")
    console.tunnel_log("warning", "something real")
    text = out.getvalue()
    assert "Stopping forwarder" not in text and "something real" in text


def test_a_song_starting_and_a_song_failing_are_one_line_each() -> None:
    console, out = make_console()
    console.play_note("play", "Daft Punk - Around the World", "3:51 - requested by Ana")
    console.play_note("fail", "Some Song", "the video site is rate limiting this server")
    first, second = out.getvalue().strip().splitlines()
    assert "PLAY" in first and "Around the World" in first and "requested by Ana" in first
    assert "SKIP" in second and "Some Song" in second and "rate limiting" in second


def test_native_audio_library_logs_are_silenced_unless_debugging(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import logging

    from anarchy_musicbot.cli import main

    env = tmp_path / ".env"
    env.write_text("ANARCHY_BOT_TOKEN=anb_x\nDELIVERY=polling\n", encoding="utf-8")
    monkeypatch.setattr("anarchy_musicbot.app.run", lambda settings: _done())
    assert main(["--env-file", str(env), "run"]) == 0
    assert not logging.getLogger("livekit").isEnabledFor(logging.CRITICAL)
    assert not logging.getLogger("AnarchyBot.live.playlist").isEnabledFor(logging.WARNING)
    env.write_text("ANARCHY_BOT_TOKEN=anb_x\nDELIVERY=polling\nLOG_LEVEL=DEBUG\n", encoding="utf-8")
    logging.getLogger("livekit").setLevel(logging.NOTSET)
    assert main(["--env-file", str(env), "run"]) == 0
    assert logging.getLogger("livekit").level == logging.NOTSET


async def _done() -> int:
    return 0
