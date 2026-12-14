"""End to end: people type commands in a chat on the SDK's fake Anarchy server, the bot joins a (mock) live room."""

from __future__ import annotations

import asyncio
import dataclasses

import pytest
from AnarchyBot.exceptions import AnarchyError
from AnarchyBot.live import RoomState

from tests.conftest import World

pytestmark = pytest.mark.asyncio


async def test_rooms_lists_the_live_room(world: World) -> None:
    reply = await world.ask(world.ana, "!rooms")
    assert "Live rooms (1)" in reply and "Music room" in reply and "!join <number>" in reply


async def test_join_answers_at_once_then_when_ready(world: World) -> None:
    reply = await world.ask(world.leo, "!join", replies=2)
    assert "Joining Music room" in reply and "I joined Music room and I am ready" in reply
    assert "responsible for holding the rights" in reply
    assert world.bot.rooms["48213"].session.state in (RoomState.READY, RoomState.PLAYING)
    assert "I am already in Music room" in await world.ask(world.leo, "!join")


async def test_a_plain_member_cannot_make_the_bot_join(world: World) -> None:
    reply = await world.ask(world.ana, "!join")
    assert "Only leaders, curators, DJs and this bot's owners" in reply and not world.bot.rooms


async def test_play_needs_a_room(world: World) -> None:
    assert "I am not in a live room" in await world.ask(world.ana, "!play lofi")


async def test_play_queues_then_announces_now_playing(world: World) -> None:
    await world.join()
    reply = await world.ask(world.ana, "!play lofi hold", replies=2)
    assert "Queued" in reply and "lofi hold 1" in reply and "Starting in a few seconds" in reply
    assert "**Now playing**" in reply and "Requested by: Ana" in reply and "Length: 0:00 / 3:21" in reply
    assert world.bot.rooms["48213"].is_playing_audio
    second = await world.ask(world.leo, "!play second hold")
    assert "Queued #1" in second and "Now playing: lofi hold 1" in second


async def test_the_same_person_cannot_double_tap(world: World) -> None:
    await world.join()
    await world.ask(world.ana, "!play song hold", replies=2)
    await world.ask(world.ana, "!play other hold")
    assert "already the newest track you added" in await world.ask(world.ana, "!play other hold")


async def test_search_then_pick_by_number(world: World) -> None:
    await world.join()
    results = await world.ask(world.ana, "!search daft punk")
    assert 'Results for "daft punk"' in results and "1. daft punk 1" in results and "!play 1" in results
    picked = await world.ask(world.ana, "!play 3", replies=2)
    assert "daft punk 3" in picked
    assert "I have no recent search" in await world.ask(world.leo, "!play 2")  # results belong to one person


async def test_links_are_never_played(world: World) -> None:
    await world.join()
    reply = await world.ask(world.ana, "!play https://youtu.be/dQw4w9WgXcQ")
    assert "cannot play links" in reply and world.source.opened == []
    assert "cannot play links" in await world.ask(world.ana, "!search youtube.com/watch")


async def test_nothing_found_and_broken_source(world: World) -> None:
    await world.join()
    assert 'Nothing found for "nothing"' in await world.ask(world.ana, "!play nothing")
    assert "rate limiting this server" in await world.ask(world.ana, "!search broken")


async def test_controls_follow_the_music_mode(world: World) -> None:
    await world.join()
    await world.ask(world.ana, "!play long hold", replies=2)
    assert "Only leaders, curators" in await world.ask(world.ana, "!pause")  # members cannot pause
    assert await world.ask(world.leo, "!pause") == "Paused."
    assert world.bot.rooms["48213"].paused
    assert "Paused" in await world.ask(world.ana, "!np")
    assert await world.ask(world.leo, "!resume") == "Playing."
    assert "Nothing is paused" in await world.ask(world.leo, "!resume")


async def test_a_requester_may_skip_their_own_track_only(world: World) -> None:
    await world.join()
    await world.ask(world.leo, "!play leo hold", replies=2)
    await world.ask(world.ana, "!play ana hold")
    assert "Only leaders, curators" in await world.ask(world.ana, "!skip")  # the playing track is Leo's
    assert "Skipped leo hold 1" in await world.ask(world.leo, "!skip", replies=2)
    assert await world.until(
        lambda: (
            world.bot.rooms["48213"].current is not None
            and world.bot.rooms["48213"].current.title == "ana hold 1"
        )
    )
    assert "Skipped ana hold 1" in await world.ask(world.ana, "!skip")  # now her own track


async def test_queue_edit_commands(world: World) -> None:
    await world.join()
    await world.ask(world.leo, "!play playing hold", replies=2)
    for name in ("a", "b", "c"):
        await world.ask(world.leo, f"!play {name}-{name} x{name}")
    room = world.bot.rooms["48213"]
    titles = lambda: [t.title for t in room.waiting]  # noqa: E731
    assert titles() == ["a-a xa 1", "b-b xb 1", "c-c xc 1"]
    assert "Moved c-c xc 1 to position 1" in await world.ask(world.leo, "!move 3 1")
    assert titles()[0] == "c-c xc 1"
    assert "Removed" in await world.ask(world.leo, "!remove 1")
    assert "That position is not in the queue" in await world.ask(world.leo, "!remove 9")
    assert "Shuffled 2 waiting tracks" in await world.ask(world.leo, "!shuffle")
    assert "Loop is now track" in await world.ask(world.leo, "!loop")
    assert "Loop is now queue" in await world.ask(world.leo, "!loop")
    assert "Loop is now off" in await world.ask(world.leo, "!loop off")
    queue = await world.ask(world.ana, "!queue")
    assert "**Queue**" in queue and "Waiting: 2 tracks" in queue and "page 1/1" in queue
    assert "Cleared 2 waiting" in await world.ask(world.leo, "!clear")
    assert "The queue is empty" in await world.ask(world.ana, "!queue")


async def test_play_next_goes_first(world: World) -> None:
    await world.join()
    await world.ask(world.leo, "!play now hold", replies=2)
    await world.ask(world.leo, "!play later hold")
    await world.ask(world.leo, "!playnext urgent hold")
    assert [t.title for t in world.bot.rooms["48213"].waiting] == ["urgent hold 1", "later hold 1"]


async def test_volume_is_remembered_and_never_above_the_source(world: World) -> None:
    await world.join()
    assert "Music volume: 70%" in await world.ask(world.ana, "!volume")
    assert "Only leaders" in await world.ask(world.ana, "!volume 10")
    assert "set to 40%" in await world.ask(world.leo, "!volume 40")
    assert "Usage" in await world.ask(world.leo, "!volume 150")
    assert "set to 50%" in await world.ask(world.leo, "!volumeup")
    assert "set to 100%" in await world.ask(world.leo, "!volume 100%")
    assert "set to 100%" in await world.ask(world.leo, "!volumeup")  # capped
    assert "Music muted" in await world.ask(world.leo, "!mute")
    assert "(muted)" in await world.ask(world.ana, "!volume")
    assert "Music unmuted" in await world.ask(world.leo, "!mute")
    assert world.bot.store.volumes["48213"] == 100


async def test_stop_clears_everything_but_stays_in_the_room(world: World) -> None:
    await world.join()
    assert "Nothing is playing" in await world.ask(world.leo, "!stop")
    await world.ask(world.leo, "!play one hold", replies=2)
    await world.ask(world.leo, "!play two hold")
    assert "Stopped and cleared" in await world.ask(world.leo, "!stop")
    assert await world.until(lambda: not world.bot.rooms["48213"].busy)
    assert "48213" in world.bot.rooms


async def test_leave_clears_the_queue(world: World) -> None:
    await world.join()
    await world.ask(world.leo, "!play one hold", replies=2)
    await world.ask(world.leo, "!play two hold")
    reply = await world.ask(world.leo, "!leave")
    assert "I left Music room and cleared the queue (2 tracks)" in reply and not world.bot.rooms
    assert "I am not in a live room" in await world.ask(world.leo, "!leave")


async def test_failing_tracks_are_skipped_and_the_queue_survives(world: World) -> None:
    await world.join()
    reply = await world.ask(world.leo, "!play bad song", replies=2)
    assert "I could not play bad song 1: its audio format is not supported. Skipping it." in reply
    await world.ask(world.leo, "!play good hold", replies=2)
    assert world.bot.rooms["48213"].is_playing_audio


async def test_three_failures_in_a_row_clear_the_queue(world: World) -> None:
    await world.join()
    room = world.bot.rooms["48213"]
    await world.ask(world.leo, "!play hold first", replies=2)
    for n in range(3):
        await world.ask(world.leo, f"!play bad{n} bad{n}")
    await world.ask(world.leo, "!skip", replies=3)
    assert await world.until(lambda: world.has("Several tracks failed in a row"))
    assert await world.until(lambda: not room.waiting)


async def test_djs_and_music_mode(world: World) -> None:
    await world.join()
    await world.ask(world.ana, "!play song hold", replies=2)
    assert "Music controls: everyone" in await world.ask(world.ana, "!djs list")
    assert "Only this bot's owners can do that" in await world.ask(
        world.leo, "!djs mode dj"
    )  # leaders are not owners
    assert "now: dj" in await world.ask(world.boss, "!djs mode dj")
    assert "Only this bot's owners and this chat's DJs" in await world.ask(world.leo, "!pause")
    assert "Ana is now a DJ in this chat" in await world.ask(world.boss, "!djs add Ana")
    assert "already a DJ" in await world.ask(world.boss, "!djs add Ana")
    assert await world.ask(world.ana, "!pause") == "Paused."
    assert "Ana" in await world.ask(world.leo, "!djs list")
    assert "now: admin" in await world.ask(world.boss, "!djs mode admin")
    assert "Only this bot's owners can do that here" in await world.ask(world.ana, "!resume")
    assert await world.ask(world.boss, "!resume") == "Playing."
    assert "no longer a DJ" in await world.ask(world.boss, "!djs remove Ana")
    assert "have not seen Nobody" in await world.ask(world.boss, "!djs add Nobody")


async def test_music_mode_survives_a_restart(world: World) -> None:
    await world.ask(world.boss, "!djs mode dj")
    from anarchy_musicbot.store import Store

    assert Store(world.bot.settings.data_dir / "state.json").prefs("48213").mode == "dj"


async def test_playlists(world: World) -> None:
    await world.join()
    assert "no playlists yet" in await world.ask(world.ana, "!playlist list")
    assert "Created playlist chill" in await world.ask(world.ana, "!playlist create Chill")
    assert "already exists" in await world.ask(world.ana, "!playlist create chill")
    assert "one word" in await world.ask(world.ana, "!playlist create bad!name")
    assert "Added tune one 1 to chill (1 track)" in await world.ask(world.ana, "!playlist add chill tune one")
    await world.ask(world.leo, "!play playing hold", replies=2)
    assert "Added playing hold 1 to chill (2 tracks)" in await world.ask(
        world.ana, "!playlist add chill current"
    )
    bob = world.server.create_user("Bob", role=None)
    assert "Only the creator or staff" in await world.ask(bob, "!playlist delete chill")
    view = await world.ask(world.leo, "!playlist view chill")
    assert "Playlist chill (2 tracks)" in view and "1. tune one 1" in view
    assert "Queued 2 track(s) from chill" in await world.ask(world.ana, "!playlist play chill")
    assert "Deleted playlist chill" in await world.ask(
        world.leo, "!playlist delete chill"
    )  # staff may delete
    assert "No playlist called chill" in await world.ask(world.ana, "!playlist view chill")


async def test_help_status_whoami(world: World) -> None:
    assert "!play <song words | number>" in await world.ask(world.ana, "!help play")
    status = await world.ask(world.ana, "!status")
    assert "Rooms joined: 0 / 3" in status and "Sources: youtube" in status
    me = await world.ask(world.leo, "!whoami")
    assert f"Uid: {world.leo.uid}" in me and "Role: leader" in me and "Bot owner: no" in me
    assert "Bot owner: yes" in await world.ask(world.boss, "!whoami")


async def test_help_is_just_the_picture_uploaded_once(world: World) -> None:
    first = await world.ask(world.ana, "!help")
    assert first == "" and len(world.images()) == 1  # no text, one picture
    assert world.server.is_media_url(world.images()[0])  # an address on the Anarchy server
    await asyncio.sleep(2.2)  # the help command has a short cooldown per person
    await world.ask(world.ana, "!help")
    assert len(world.images()) == 2 and world.images()[0] == world.images()[1]
    uploads = [r for r in world.server.requests if r.path.endswith("/media") and r.method == "POST"]
    assert len(uploads) == 1  # uploaded once, then reused


async def test_the_shipped_help_picture_fits_the_upload_limit() -> None:
    from importlib import resources

    data = resources.files("anarchy_musicbot").joinpath("assets/help.webp").read_bytes()
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) <= 512 * 1024


async def test_help_falls_back_to_the_text_list_when_the_picture_cannot_be_used(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refused(data: bytes) -> object:
        raise AnarchyError("upload refused")

    monkeypatch.setattr(world.client.media, "upload", refused)
    text = await world.ask(world.ana, "!help")
    assert "**Anarchy MusicBot**" in text and "!play <song>" in text and not world.images()
    await asyncio.sleep(2.2)
    text_again = await world.ask(world.ana, "!help")  # does not hammer the upload within the retry pause
    assert "!play <song>" in text_again


async def test_help_is_text_when_the_picture_is_switched_off_or_the_prefix_is_not_the_one_it_shows(
    world: World,
) -> None:
    world.bot.settings = dataclasses.replace(world.bot.settings, help_image=False)
    assert "!play <song>" in await world.ask(world.ana, "!help")
    await asyncio.sleep(2.2)
    world.bot.settings = dataclasses.replace(world.bot.settings, help_image=True, prefix=".")
    world.bot.ui.prefix = "."
    text = await world.ask(world.ana, "!help")  # the picture says "!": with ".", use the list
    assert ".play <song>" in text and not world.images()


async def test_now_playing_and_queued_cards_link_to_the_song(world: World) -> None:
    await world.join()
    reply = await world.ask(world.ana, "!play hold link song", replies=2)
    assert reply.count("▸ Link: https://www.youtube.com/watch?v=") == 2  # Queued card, Now playing card
    assert "▸ Link: https://www.youtube.com/watch?v=" in await world.ask(world.ana, "!np")


async def test_status_says_the_bot_is_open_source_with_the_repository_link(world: World) -> None:
    text = await world.ask(world.ana, "!status")
    assert (
        "Open source: built with the AnarchyBots library: https://github.com/thefool403/AnarchyBots" in text
    )


async def test_kick_keeps_the_queue_and_blocks_a_quick_return(world: World) -> None:
    await world.join()
    await world.ask(world.leo, "!play one hold", replies=2)
    await world.ask(world.leo, "!play two hold")
    world.server.kick_bot(world.fake_bot, world.room)
    assert await world.until(lambda: world.has("The host removed me from Music room"))
    room = world.bot.rooms["48213"]
    assert await world.until(
        lambda: len(room.waiting) == 2 and not room.is_playing_audio
    )  # "one" is back in line, "two" kept
    assert "must wait about" in await world.ask(world.leo, "!join", replies=2)


async def test_a_room_that_ends_is_forgotten_with_its_queue(world: World) -> None:
    await world.join()
    await world.ask(world.leo, "!play one hold", replies=2)
    world.server.end_room(world.room)
    assert await world.until(lambda: world.has("Music room ended. I left the room."))
    assert await world.until(lambda: not world.bot.rooms)
    assert "48213" not in world.bot.parked


async def test_a_lost_connection_pauses_the_queue_and_resumes_it(world: World) -> None:
    await world.join()
    await world.ask(world.leo, "!play one hold", replies=2)
    room = world.bot.rooms["48213"]
    adapter = room.session._adapter  # the mock RTC connection
    adapter.simulate_disconnect()  # type: ignore[union-attr]
    assert await world.until(lambda: world.has("I lost the connection to Music room"))
    assert await world.until(lambda: room.session.state is RoomState.WAITING_READY)
    world.server._room_event(world.room, "room.ready")  # Anarchy sends a fresh room.ready after every join
    assert await world.until(lambda: world.has("I am back in Music room"))
    assert await world.until(
        lambda: room.is_playing_audio and room.current is not None and room.current.title == "one hold 1"
    )


# ------------------------------------------------------------------ wording found by running every command
async def test_play_without_a_song_explains_how_even_outside_a_room(world: World) -> None:
    reply = await world.ask(world.ana, "!play")
    assert "Tell me what to play" in reply and "!play <song>" in reply
    assert "not in a live room" not in reply


async def test_pausing_twice_says_already_paused(world: World) -> None:
    await world.join()
    await world.ask(world.ana, "!play hold one", replies=2)
    assert "Paused." in await world.ask(world.leo, "!pause")
    again = await world.ask(world.leo, "!pause")
    assert "Already paused" in again and "!resume" in again
    assert "Playing." in await world.ask(world.leo, "!resume")


async def test_clearing_an_empty_queue_says_so_and_a_full_one_counts(world: World) -> None:
    await world.join()
    assert "already empty" in await world.ask(world.leo, "!clear")
    await world.ask(world.ana, "!play hold one", replies=2)
    await world.ask(world.ana, "!play two")
    await world.ask(world.ana, "!play three")
    assert "Cleared 2 waiting tracks." in await world.ask(world.leo, "!clear")


async def test_an_empty_queue_is_one_plain_line(world: World) -> None:
    await world.join()
    reply = await world.ask(world.ana, "!queue")
    assert "Nothing is playing and the queue is empty." in reply and "Waiting: 0" not in reply
    assert "!play <song>" in reply


async def test_play_by_words_skips_an_hour_long_first_result_and_takes_the_next(world: World) -> None:
    await world.join()
    reply = await world.ask(world.ana, "!play longmix song", replies=2)
    assert "longmix song 2" in reply and "longer than" not in reply


async def test_play_says_so_only_when_every_result_is_too_long(world: World) -> None:
    await world.join()
    reply = await world.ask(world.ana, "!play alllong song")
    assert "longer than the 30 minute track limit" in reply
