# Anarchy MusicBot: plan

One bot, one process, one token. It sits in an Anarchy live voice room and plays music into it. People control it by typing commands in chat.

Modelled on the behaviour of the AnarchyBots platform music bot and built on the **`AnarchyBots`** PyPI package (`pip install AnarchyBots`, 0.3.2 or newer, imported as `AnarchyBot`). The SDK already gives us the REST client, polling, the command framework, the live-room state machine (join, `room.ready`, kick, reconnect), the LiveKit publisher and a playlist runner. We only add what it does not have: music sources, volume, queue editing, the chat UI and the permission rules.

## 1. Scope

| In v1 | Not in v1 (listed so nobody expects it) |
|---|---|
| Community bot, up to 3 rooms at once | Developer bots (Anarchy refuses live rooms for them) |
| Search + play from YouTube (yt-dlp) and an optional local folder | SoundCloud / Spotify / links / radio (links are refused on purpose) |
| Queue: add, play next, remove, move, clear, shuffle, loop | Seek, filters, speed, lyrics, 24/7 mode, auto-play of related songs |
| Volume 0-100 (never amplified), mute | Crossfade |
| Per-chat music mode: `everyone` / `dj` / `admin`, DJ list | Buttons (typed "Controls" lines instead) |
| Bot-wide playlists | Speaker queue, live welcome / farewell greetings |
| Kick, room end, reconnect handled | Running as a hosted service (it runs on your own PC, laptop or proot-Linux on Android) |
| `python main.py`: first-run questions, ngrok link or polling | Several bots in one process (deliberately not supported) |
| Delivery by ngrok webhook (default) or polling | Docker (removed on purpose: one `python main.py` everywhere) |

## 2. Commands

Prefix `!` is the bot's own prefix in Anarchy. **Who** column uses these classes:
**O** = anyone, **S** = "controller" (rule in section 4), **S+own** = controller, or the person who requested that track, **B** = bot owner/admin.

### Playback

| Command (aliases) | Usage | Who | Reply |
|---|---|---|---|
| `play` (`p`) | `!play <song words>` or `!play <n>` (pick from last `!search`) | O | Queued card; the Now playing card follows when the audio really starts |
| `playnext` (`pn`) | `!playnext <song or n>` | O | Same, but placed first in the queue |
| `search` | `!search <words>` | O | Up to 8 results, kept 10 min per person |
| `pause` | `!pause` | S | "Paused." |
| `resume` (`unpause`) | `!resume` | S | "Playing." |
| `skip` (`s`, `next`) | `!skip` | S+own | Skipped card, then the next Now playing |
| `stop` | `!stop` | S | Stops, clears the queue, stays in the room |
| `nowplaying` (`np`) | `!np` | O | Now playing card with progress |
| `queue` (`q`) | `!queue [page]` | O | 5 waiting tracks per page |
| `remove` (`rm`) | `!remove <n>` | S+own | Removes waiting track n |
| `move` | `!move <from> <to>` | S | Reorders the queue |
| `clear` | `!clear` | S | Drops all waiting tracks, current keeps playing |
| `shuffle` | `!shuffle` | S | Needs 2+ waiting tracks |
| `loop` | `!loop [off\|track\|queue]` | S | No argument cycles the modes |
| `volume` (`vol`) | `!volume [0-100]` | show O, set S | Sound card / "Music volume set to 40%." |
| `volumeup` / `volumedown` | `!volumeup` | S | +10 / -10 |
| `mute` | `!mute` | S | Toggles |

### Rooms

| Command | Usage | Who | Reply |
|---|---|---|---|
| `rooms` | `!rooms` | O | Numbered list of live rooms |
| `join` | `!join [number\|room id]` | S | Answers at once, then "I joined ... and I am ready" when `room.ready` arrives |
| `leave` | `!leave` | S | Leaves and clears the queue |

### Admin and info

| Command | Usage | Who |
|---|---|---|
| `djs` | `!djs list`, `!djs add <user>`, `!djs remove <user>`, `!djs mode [everyone\|dj\|admin]` | list/show O, changes B |
| `playlist` | `!playlist create\|list\|add\|view\|play\|delete <name> ...` | create/list/view/play O; add/delete: list owner or S |
| `help` | `!help [command]` | O |
| `status` | `!status` | O (uptime, rooms, tracks played, source status) |
| `whoami` | `!whoami` | O (shows your uid and role, so the owner can fill in `ANARCHY_OWNER_IDS`) |

## 3. UI: the chat "cards"

Every answer is a small card: bold title, a rule line, `▸` lines, and (for people who may control) a `▸ Controls:` line. Text cards are the default because they render everywhere; `UI_MODE=embed` sends the same card as a rich Anarchy embed.

```
**Now playing**
────────────────────
▸ Lofi Hip Hop Radio - beats to relax to
▸ Channel: Lofi Girl
▸ Length: 0:42 / 3:15
▸ Requested by: Sri
▸ Loop: off
▸ Next: 1. Track B / 2. Track C +3 more
▸ Controls: !pause · !skip · !loop · !shuffle · !stop
```

```
**Queued #3**
────────────────────
▸ Daft Punk - Around the World
▸ Length: 3:09 · Requested by: Sri
▸ Now playing: Track A
▸ Next: 1. Track B / 2. Track C
```

```
**Results for "daft punk"**
────────────────────
▸ 1. Around the World · Daft Punk · 3:09
▸ 2. One More Time · Daft Punk · 5:21
▸ Add one with: !play 1
```

Other cards: Queue (paged), Sound (volume), Live rooms, DJs, Status, Help. Rules: bot never says "Now playing" before audio is really flowing; one automatic Now playing message per track that starts by itself; at most 3 failed tracks in a row before the queue is dropped (so a broken source cannot spam the chat).

## 4. Permissions (one rule, one function)

Roles come only from the server-signed event (`ctx.author.role`: 100 Agent, 101 leader, 102 curator), never from message text.

```
owner (ANARCHY_OWNER_IDS, or community Agent when AGENT_IS_ADMIN=true) -> allowed in every mode
mode "admin"     -> only owners
mode "dj"        -> owners + this chat's DJ list
mode "everyone"  -> owners + staff (Agent/leader/curator) + DJ list
                    (+ the requester may skip/remove their own track)
```

Default mode is `everyone`. Mode and DJ list are saved per chat in `data/state.json`.

## 5. Architecture

```
Anarchy  --ngrok webhook (default) or long polling-->  AnarchyBot SDK (client, dispatcher, CommandApp)
                                   |  room.* events                |  commands
                                   v                               v
                          LiveRoomManager  <---------------   anarchy_musicbot.commands.*
                          (state machine, LiveKit)                 |
                                   |                               v
                              RoomPlayer (one per joined room) -- MusicBot (settings, store, access, sources)
                                   |  PlaybackQueue + PlaylistRunner (SDK)
                                   v
                        VolumeSource( StreamSource: yt-dlp --pipe--> ffmpeg -> 48 kHz mono PCM )
                                   ^
                      YouTubeSource (yt-dlp search; yt-dlp download)  |  LocalSource (folder)
```

```
Anarchy MusicBot/
  main.py                    python main.py: checks packages, then starts cli.main
  requirements.txt  PLAN.md  README.md  pyproject.toml  .env.example
  anarchy_musicbot/
    __main__.py  cli.py        run | check
    wizard.py                  first-run questions, saves .env
    config.py                  .env + environment -> Settings (validated)
    app.py                     startup, ngrok tunnel + webhook server or polling loop, graceful shutdown
    bot.py                     MusicBot: ties settings, store, access, sources, rooms together
    room.py                    RoomPlayer: queue, runner, volume, kick/reconnect handling
    models.py  text.py         Track/MusicItem, formatting helpers
    access.py  store.py        permission rule, JSON state file
    ui.py                      cards (text or embed)
    audio.py                   StreamSource (ffmpeg) and VolumeSource
    sources/  youtube.py local.py base.py
    commands/ playback.py rooms.py admin.py
  tests/                       unit + end-to-end tests on the SDK's fake Anarchy server and mock audio
```

Safety rules: users type words only (never a URL that is opened); yt-dlp gets `ytsearch` text only and later one video id that was checked against `[A-Za-z0-9_-]{11}`; yt-dlp downloads the song and FFmpeg reads it from a pipe (FFmpeg never opens a network address; protocol whitelist `pipe`; a direct link fails with HTTP 403 because YouTube now serves chunked downloads only); both run from argument lists (no shell) with no secrets in their environment and are killed on skip/stop/leave; live streams and tracks over 30 minutes are refused.

## 6. Settings (`.env`)

| Key | Default | Meaning |
|---|---|---|
| `ANARCHY_BOT_TOKEN` | required | Community bot token (`anb_...`) |
| `ANARCHY_OWNER_IDS` | empty | Comma-separated uids of bot owners |
| `AGENT_IS_ADMIN` | `true` | Community Agent counts as owner |
| `PREFIX` | `!` | Only used in help text |
| `UI_MODE` | `text` | `text` or `embed` |
| `YOUTUBE` | `true` | Search and play from YouTube |
| `MUSIC_DIR` | empty | Optional folder with your own audio files |
| `DEFAULT_VOLUME` | `70` | 0-100 |
| `MAX_QUEUE` | `50` | Waiting tracks per room (max 50) |
| `MAX_TRACK_MINUTES` | `30` | Longest track (max 30) |
| `MAX_ROOMS` | `3` | 1-3 (Anarchy's limit) |
| `DATA_DIR` | `./data` | Where `state.json` is kept |
| `FFMPEG_PATH` | empty | Only if `ffmpeg` is not on PATH |
| `LOG_LEVEL` | `INFO` | |

## 7. Publishing

1. `cd` into the folder, `python -m pip install -r requirements.txt`, `python main.py`. It asks for the missing settings (token, ngrok), saves `.env`, prints the ngrok link to paste into the Anarchy app, and runs. Same on Windows, macOS, Linux; on Android through Debian in Termux (proot-distro), because LiveKit has no Android wheel.
2. Optional PyPI: `python -m build` then `twine upload dist/*`.

Rights: whoever runs the bot is responsible for holding the rights to what it plays; YouTube playback is opt-in (`YOUTUBE=true`) and may conflict with YouTube's terms. The bot says so when it joins a room.

## 8. Build order and checks

1. Config, models, text helpers, store, access (pure code, unit-tested).
2. Audio: `StreamSource`, `VolumeSource` (tested against real ffmpeg).
3. Sources: YouTube (live-checked), local folder.
4. `RoomPlayer` + commands (tested end to end with the SDK's `FakeAnarchyServer` and `MockRtcAdapter`).
5. `main.py`, wizard, ngrok delivery, README, `ruff` + `mypy` + `pytest`, then a clean-venv install of the built wheel.

What cannot be proven here: a real LiveKit room needs a real community bot token and a live room; that is the one manual test left (`python main.py check`, then `!join` in a test community; the real ngrok tunnel is the same kind of manual test).
