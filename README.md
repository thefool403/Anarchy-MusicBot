<div align="center">

<img src="docs/assets/banner.svg" alt="Anarchy MusicBot: live room music, YouTube, DJ controls. Open source, built with the AnarchyBots library" width="100%">

**A music bot for Anarchy live voice rooms. Type `!play` in chat and it plays in the room. Runs on your own PC with `python main.py`, no server needed.**

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.11 - 3.14](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue.svg)](https://www.python.org/downloads/)
[![Typed: mypy strict](https://img.shields.io/badge/typed-mypy%20strict-informational.svg)](pyproject.toml)
[![Built with AnarchyBots](https://img.shields.io/badge/built%20with-AnarchyBots-8b5cf6.svg)](https://github.com/thefool403/AnarchyBots)

<a href="https://discord.gg/MMsv3MesK"><img src="https://raw.githubusercontent.com/thefool403/anarchybot/main/docs/assets/discord-card.svg" alt="Join our Discord community: ask questions, share what you build and follow every release. discord.gg/MMsv3MesK" width="100%"></a>

<img src="docs/assets/info-cards.svg" alt="Plays songs from YouTube, runs on your own PC with no server, owner and DJ permissions per chat, and runs on Windows, macOS, Linux and Android" width="100%">


<a href="https://discord.gg/MMsv3MesK"><img alt="Join the Discord" src="https://img.shields.io/badge/Discord-Join%20us-5865F2?style=for-the-badge&logo=discord&logoColor=white"></a>
<a href="https://github.com/thefool403/AnarchyBots"><img alt="GitHub: thefool403/AnarchyBots" src="https://img.shields.io/badge/GitHub-AnarchyBots-181717?style=for-the-badge&logo=github&logoColor=white"></a>
<a href="https://github.com/thefool403/AnarchyBots/blob/main/docs/quickstart.md"><img alt="Read the AnarchyBots documentation" src="https://img.shields.io/badge/Docs-AnarchyBots-0ea5e9?style=for-the-badge&logo=readthedocs&logoColor=white"></a>

[Install](#install) ·
[Quick start](#quick-start) ·
[Run on your own device](#run-it-on-your-own-device-no-vps) ·
[Commands](#commands) ·
[Settings](#settings) ·
[Documentation](#documentation) ·
[Report a bug](https://github.com/thefool403/AnarchyBots/issues) ·
[Community](#community)

</div>

> **Open source and independent.** Anarchy MusicBot is MIT-licensed and built with the
> [AnarchyBots](https://github.com/thefool403/AnarchyBots) library. It is **not affiliated with, endorsed by or supported by
> Anarchy**. The official bot API reference is <https://api.anarchyapps.org/developers/bots>; if it and this program ever
> disagree, the official documentation is right.

> **You are responsible for what the bot plays.** Hold the rights to the music, and check YouTube's terms before you switch YouTube
> on (`YOUTUBE=true`). The bot reminds people of this when it joins a room.

## Why this bot

One bot, one token, one process: people type commands in the chat of an Anarchy **live voice room** (`!play lofi`, `!skip`,
`!queue`) and the bot searches, queues and streams the song into the room. No multi-bot setup, no database, no server.

| | |
|---|---|
| **Easy to start** | `cd` into the folder and run `python main.py`: it asks for what is missing, saves it in `.env`, and prints your public link |
| **No server needed** | an ngrok link gives a bot on your own computer a public webhook URL; or choose polling and need no link at all |
| **Runs anywhere** | Python **3.11 - 3.14** on Windows, macOS and Linux; Android through a small Debian inside Termux |
| **Songs** | YouTube search by name (through `yt-dlp`) and, optionally, a folder of your own audio files; queue, loop, shuffle, volume, shared playlists |
| **Per-chat control** | owners, listed DJs and community leaders decide who may pause, skip, stop or change the volume (`!djs`) |
| **Readable terminal** | a coloured live view: the link, the bot's id, who ran which command, every API call, every song |
| **Safe by design** | secrets are never printed, chat text is never treated as formatting or as a link to open, FFmpeg never touches the network |
| **Tested** | every command runs end to end against the SDK's fake Anarchy server and a mock audio room; real YouTube and a real live room were also checked |

## Install

You need Python 3.11 or newer, **FFmpeg**, and a JavaScript runtime for YouTube. Then install the packages once:

```bash
cd "Anarchy MusicBot"                      # the folder that holds main.py
python -m pip install -r requirements.txt  # main.py also offers to do this for you
```

| You need | How |
|---|---|
| **FFmpeg** | Windows `winget install Gyan.FFmpeg` · macOS `brew install ffmpeg` · Debian/Ubuntu `sudo apt install ffmpeg` |
| **Deno or Node.js** (Bun also works) | [deno.com](https://deno.com) or [nodejs.org](https://nodejs.org). yt-dlp uses it to unscramble YouTube links; without one, YouTube songs may fail |
| **A community bot** | the community Agent creates it in the community settings and copies its token (`anb_...`). A developer bot cannot join live rooms |
| **An ngrok authtoken** (ngrok delivery only) | free account at [dashboard.ngrok.com/signup](https://dashboard.ngrok.com/signup), then [your authtoken](https://dashboard.ngrok.com/get-started/your-authtoken) |

The SDK is the [AnarchyBots](https://pypi.org/project/AnarchyBots/) package (`pip install AnarchyBots`); `requirements.txt` installs
it with everything this bot needs.

## Quick start

```bash
python main.py
```

That is all. On the first run `main.py` **asks for whatever is missing** and saves your answers in `.env` (secrets are typed hidden
and never printed):

1. how Anarchy reaches the bot: **1) ngrok** (default) or **2) polling**,
2. for ngrok: your **ngrok authtoken** and the **webhook secret** (shown once when the bot was created; **Settings › Developers** can rotate it),
3. the community **bot token** (`anb_...`).

Next time it asks for nothing and starts at once. Then, in Anarchy:

1. add the bot to the chat and **open a live room** (the bot cannot create or end rooms),
2. in the room's chat a leader types `!join`, then anyone types `!play <song>`,
3. type `!whoami` and put your uid in `ANARCHY_OWNER_IDS` in `.env` if you are not the community Agent.

`python main.py check` tests the setup without starting the bot: packages, ffmpeg, token, live rooms.

## Run it on your own device (no VPS)

Anarchy delivers events to a **public https address**. A laptop or home PC has none, so by default the bot opens an
[ngrok](https://ngrok.com) tunnel and prints the address. Prefer no link at all? Choose *polling* ([below](#with-polling)).

```text
 Anarchy  ──https──▶  ngrok (public link)  ──tunnel──▶  YOUR PC: python main.py  ──▶  the music bot  ──▶  live room
```

### With ngrok (default)

`python main.py` opens the ngrok tunnel **first** and prints the link before it connects the bot to Anarchy (a wrong ngrok authtoken
or a busy port stops it there, with the reason):

```text
YOUR PUBLIC WEBHOOK URL (copy exactly):
  https://abcd-12-34.ngrok-free.app/hook
```

Paste that link in the Anarchy app: **your bot › Settings › Developers › Webhook URL**, save, then type `test` in the same window.
Keep the window open: the bot is online only while the program runs. The link may change on every start (then paste the new one); to
keep one link, claim your free static domain in the ngrok dashboard and set `NGROK_DOMAIN`. While it runs you can type `help`, `url`,
`status`, `logs off` and `quit` in that window. If ngrok's own program is missing (antivirus often removes the downloaded copy), the
bot uses an ngrok you installed yourself.

### With polling

Choose 2 at the first question (or set `DELIVERY=polling`). The bot asks Anarchy for news itself: no link, no ngrok, no open port. A bot
is **either** on a webhook **or** on polling: if the bot still has a webhook URL saved in the Anarchy app, clear it there first, or no
event reaches a polling bot (and the other way round).

### What the terminal shows

Colour on a real terminal (plain text when piped or when `NO_COLOR` is set), minimal data:

```text
 ANARCHY MUSICBOT 0.1.0   ngrok webhook
 LINK  https://abcd-12-34.ngrok-free.app/hook
 NEXT  Paste it in the Anarchy app: your bot > Settings > Developers > Webhook URL, then save.
 KEYS  test · url · status · logs api off · quit   (Ctrl+C also stops)
 OPEN  Open source: built with the AnarchyBots library  ·  https://github.com/thefool403/AnarchyBots

 BOT   Anarchy Music  community bot, live rooms up to 3  ·  prefix !
 ID    xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx   (the bot id: use it to add and join the bot)
 CHAT  1: General
 OK    The webhook in the Anarchy app matches the link

01:26:12  LIVE  Online  sources: youtube  ·  type !help in a chat the bot is in
01:26:14  CMD   Leo (leader · 781f9c58)  !join   in General
01:26:14  API   POST /live-rooms/:threadId/join  200  1ms
01:26:14  ROOM  ready in General
01:26:15  CMD   Ana (9b08923d)  !play daft punk   in General
01:26:23  PLAY  Daft Punk - Around the World (Official Video)  3:51 - requested by Ana
```

* **LINK** is highlighted; **ID** is the bot id, what you use to add and join the bot. The bot card also says **TODO** (for example:
  paste the link, or the app has an older link) and **FIX** (for example: a developer bot cannot join live rooms).
* **CMD** shows who ran which command, their role and short uid, and in which chat. Ordinary chat messages and routine webhook
  deliveries are not shown; rejected deliveries are, in red.
* **API** shows each call to Anarchy (method, path, status, time). Reads are dim, writes bright, errors yellow or red. Type
  `logs api off` to hide them (`logs off`, `logs events off` work too).
* **PLAY** shows each song as it starts (length, who asked); **SKIP** shows a song that could not be played and why.
* **ROOM** and **CHAT** lines show the bot being added, removed, kicked, or a room becoming ready or ending.
* Chat names, user names and command arguments are cleaned of control characters and never treated as formatting. Tokens and secrets
  are replaced before anything is printed.

<details>
<summary><b>Android, the free ngrok plan and background running</b></summary>

- **Android (Termux):** install [Termux](https://termux.dev) from F-Droid. The LiveKit audio library the SDK needs ships wheels only for
  Windows, macOS and glibc Linux (checked on PyPI), none for Android, so it cannot be installed in plain Termux. Run a small Debian
  inside Termux instead:

  ```bash
  pkg update && pkg install proot-distro git
  proot-distro install debian
  proot-distro login debian
  # now inside Debian:
  apt update && apt install -y python3 python3-venv ffmpeg nodejs git
  git clone <where you keep this folder> musicbot && cd musicbot     # or copy the folder in
  python3 -m venv .venv && . .venv/bin/activate
  python -m pip install -r requirements.txt
  python main.py
  ```

  Termux's *Acquire wakelock* (notification) and "no battery optimisation" for Termux keep Android from freezing it. **Not tested on
  a phone**: this follows the wheels PyPI lists and how Termux and Debian normally behave. On Linux with a system Python that refuses
  `pip install` (PEP 668), use the same `venv` lines. iPhone and iPad are not practical: iOS does not keep a server running.
- **ngrok free plan:** without `NGROK_DOMAIN` the public address can change on each run; then paste the new one into the app. The free
  plan has monthly limits and one agent online at a time: see [ngrok's limits](https://ngrok.com/docs/pricing-limits/free-plan-limits).
- **Running for good:** keep the PC awake and online; the bot is offline when the program stops. It leaves the rooms and exits cleanly
  on Ctrl+C, and on SIGTERM on Linux/macOS. In the background use Task Scheduler or NSSM (Windows), systemd (Linux; save `DELIVERY` in
  `.env` first, since a service cannot answer questions) or `tmux`. Run `python main.py` from the project folder; it finds `.env` and
  `data/` next to itself, wherever you start it.

</details>

## Commands

`!` is the bot's prefix in Anarchy (change it with `PREFIX`, see [Settings](#settings)). `!help` sends this picture to the chat:

<div align="center">
<img src="anarchy_musicbot/assets/help.webp" alt="The AnarchyBots music commands picture: Play, Queue, DJs, Sound, Rooms, More, aliases and notes" width="640">
</div>

**Who**: anyone, **DJs** = leaders, curators, listed DJs and owners (see [Who can control the music](#who-can-control-the-music)).

| Command | What it does | Who |
|---|---|---|
| `!play <song or number>` (`!p`) | Search and queue a song; after `!search`, `!play 3` picks result 3 | anyone |
| `!playnext <song or number>` (`!pn`) | Same, but plays next | anyone |
| `!search <song>` | Show up to 8 results | anyone |
| `!np` | Current song and progress | anyone |
| `!queue [page]` (`!q`) | Waiting songs, 5 per page | anyone |
| `!pause` / `!resume` | Pause and continue | DJs |
| `!skip` (`!s`, `!next`) | Skip the current song | DJs, or whoever added it |
| `!stop` | Stop and clear the queue (stays in the room) | DJs |
| `!remove <n>` (`!rm`) | Remove waiting song n | DJs, or whoever added it |
| `!move <from> <to>` | Reorder the queue | DJs |
| `!clear` | Remove all waiting songs | DJs |
| `!shuffle` | Shuffle the waiting songs | DJs |
| `!loop [off\|track\|queue]` | Repeat mode (no argument cycles) | DJs |
| `!volume [0-100]` (`!vol`) | Show or set the volume (never louder than the original) | show: anyone, set: DJs |
| `!volumeup` / `!volumedown` | +10 / -10 | DJs |
| `!mute` | Mute or unmute | DJs |
| `!rooms` | List the community's live rooms | anyone |
| `!join [number or room id]` | Join a live room (no argument: the room you are typing in) | DJs |
| `!leave` | Leave and clear the queue | DJs |
| `!playlist create\|list\|add\|view\|play\|delete <name> ...` | Shared playlists (50 lists of 100 songs) | see below |
| `!djs list\|add <user>\|remove <user>\|mode [everyone\|dj\|admin]` | Who may control the music in this chat | list/show: anyone, changes: owners |
| `!help` | Sends the picture above with every command (the text list when the picture cannot be used) | anyone |
| `!help <command>`, `!status`, `!whoami` | One command's help, uptime/rooms/open-source link, your uid and role | anyone |

Playlists: anyone can create, list, view and play them; adding to or deleting a list needs its creator, or a DJ.

Example:

```
Ana:  !play daft punk around the world
Bot:  **Queued**
      ▸ Daft Punk - Around the World (Official Video)
      ▸ Length: 3:51 · Requested by: Ana
      ▸ Starting in a few seconds…
      ▸ Link: https://www.youtube.com/watch?v=...
Bot:  **Now playing**
      ▸ Daft Punk - Around the World (Official Video)
      ▸ Channel: Daft Punk
      ▸ Length: 0:00 / 3:51
      ▸ Requested by: Ana
      ▸ Next: Nothing queued
      ▸ Controls: !pause · !skip · !loop · !shuffle · !stop
```

Each *Now playing* and *Queued* card links to the song (a `Link:` line, or a clickable title with `UI_MODE=embed`). Links you type are
never played: type the song name. Songs over 30 minutes and live streams are refused; a word search takes the first result that fits.

## Who can control the music

Anyone can search, add songs and look at the queue. The "sensitive" commands (join, leave, pause, resume, stop, volume, mute, move,
clear, shuffle, loop, and removing or skipping other people's songs) follow the **music mode** of the chat:

| Mode | Who may control |
|---|---|
| `everyone` (default) | owners, community Agent / leaders / curators, listed DJs. Anyone may skip or remove **their own** song |
| `dj` | owners and listed DJs only |
| `admin` | owners only |

**Owners** are the uids in `ANARCHY_OWNER_IDS`, plus the community Agent unless you set `AGENT_IS_ADMIN=false`. Only owners can change
the mode or the DJ list (`!djs add <name>`; the person must have sent the bot a command in that chat first, e.g. `!whoami`). Roles are
read from Anarchy's signed events, never from message text.

## Settings

`python main.py` writes the first four itself. Everything else is optional: put it in `.env` (every value is explained in
[.env.example](.env.example)) or in real environment variables (those win).

| Key | Default | |
|---|---|---|
| `ANARCHY_BOT_TOKEN` | required | Community bot token |
| `DELIVERY` | asked on first run | `ngrok` (public link, webhook) or `polling` |
| `ANARCHY_WEBHOOK_SECRET` | ngrok only | Webhook secret of the bot |
| `NGROK_AUTHTOKEN` | ngrok only | Your ngrok authtoken |
| `NGROK_DOMAIN`, `NGROK_REGION`, `NGROK_BIN`, `WEBHOOK_PORT` | empty, empty, empty, `8080` | Your static ngrok domain; region (`us eu ap au sa jp in`); path of an ngrok program you installed; local port |
| `ANARCHY_OWNER_IDS` | empty | Comma-separated owner uids |
| `AGENT_IS_ADMIN` | `true` | The community Agent counts as an owner |
| `PREFIX` | empty | The command prefix. Empty keeps the prefix the bot has in Anarchy. Set it (1 to 3 of `! $ % & * + - = ~ > ;`) and the bot puts it on itself in Anarchy when it starts |
| `HELP_IMAGE` | `true` | `!help` sends the command picture (only while the prefix is `!`); `false` always sends the text list |
| `UI_MODE` | `text` | `text` (works everywhere) or `embed` (rich cards; the song title is a link) |
| `YOUTUBE` | `true` | Search and play from YouTube |
| `MUSIC_DIR` | empty | Folder of your own audio files (names become song names; searched first) |
| `DEFAULT_VOLUME` | `70` | 0-100 |
| `MAX_QUEUE` | `50` | Waiting songs per room (max 50) |
| `MAX_TRACK_MINUTES` | `30` | Longest song (max 30) |
| `MAX_ROOMS` | `3` | Rooms at once (Anarchy's limit is 3) |
| `DATA_DIR` | `data` | Where `state.json` lives (DJs, playlists, volume) |
| `FFMPEG_PATH`, `LOG_LEVEL` | | Only if ffmpeg is not on PATH; log level (`DEBUG` shows the audio library's long messages) |

## Troubleshooting

| What you see | Fix |
|---|---|
| `Missing packages` | `python -m pip install -r requirements.txt` (use a `venv` if pip says *externally-managed-environment*) |
| `ngrok rejected the authtoken` | Copy the token again from the ngrok dashboard; edit `NGROK_AUTHTOKEN` in `.env` |
| `ngrok allows only one running agent` | Another ngrok is online on this account (maybe another device): stop it, or end it on the dashboard's Agents page |
| `could not download or reach ngrok` | Check the internet, or install ngrok yourself and set `NGROK_BIN` |
| `port 8080 is already in use` | Set `WEBHOOK_PORT=8081` in `.env` |
| `401 rejected reason=bad_signature` | The webhook secret here differs from the app's: rotate it there and put the new one in `.env` |
| Nothing happens when people type commands | ngrok: the webhook URL is not saved in the app (or it changed). Polling: the bot still has a webhook URL saved. Also check the bot is in that chat |
| YouTube songs fail | Install Deno or Node.js; a datacentre or heavily used IP may be rate limited by YouTube for a while. The PLAY/SKIP line in the terminal says why. A song takes about 8 seconds to start (yt-dlp solves YouTube's challenge first) |
| Hundreds of `libwebrtc` lines | They are hidden by default; set `LOG_LEVEL=DEBUG` to see them |

### What the bot does when things go wrong

| Situation | What happens |
|---|---|
| Connection to the room drops | Says so, reconnects with a fresh grant, then plays the interrupted song again from its start |
| Host removes the bot | Says so; the queue is kept; Anarchy blocks rejoining for 30 minutes (`!join` explains the wait) |
| Room ends | Says so; queue cleared |
| A song cannot be played | Says why and skips it; after 3 failures in a row the queue is cleared so a broken source cannot spam the chat |
| YouTube asks for a verification / rate limits | Search fails with the reason and rests for 2 minutes (datacentre IPs get this; the bot does not use cookies or workarounds) |
| Bot restarts | Not in any room any more; a leader runs `!join` again (the DJ list, playlists and volume are kept) |

## What is in the box

| Area | What you get |
|---|---|
| **Entry point** | `main.py`: checks packages, asks for missing settings, opens the ngrok link (or polls), starts the bot |
| **Bot** | `anarchy_musicbot/`: commands, queue and room handling, YouTube and local sources, permissions, saved state (`data/state.json`) |
| **Audio** | yt-dlp downloads a song and pipes it into FFmpeg (48 kHz mono); the AnarchyBots live-room support publishes it through LiveKit |
| **Terminal** | coloured live console built on the SDK's webhook console and `rich` |
| **Settings** | `.env` and `.env.example` (every value explained), first-run questions, `PREFIX` applied to the bot in Anarchy |
| **Tests** | `tests/`: commands, permissions, delivery (polling and signed webhooks), audio pipeline, console, settings |

**Not built:** seek, filters, crossfade, lyrics, auto-play of related songs, 24/7 mode, speaker queue, live welcome/farewell greetings,
buttons. Audio is published mono, 48 kHz. See [PLAN.md](PLAN.md) for the design and what was left out on purpose.

## Security in one paragraph

The bot token, webhook secret and ngrok authtoken are secrets: they are read from `.env` (kept private where the system allows) or the
environment, typed hidden when asked, replaced before anything is printed, and never put in a command line. Webhooks are verified by the
AnarchyBots library (HMAC signature, freshness window, de-duplication) before the bot sees them. Chat text is untrusted input: roles come
from Anarchy's signed events, a link a person types is never opened, the video id is checked before it reaches yt-dlp, FFmpeg only reads
a pipe (no network address, no shell, no secrets in its environment), and names and arguments are never treated as formatting in the
terminal. Read the AnarchyBots [security notes](https://github.com/thefool403/AnarchyBots/blob/main/docs/security.md) before going to
production.

## Documentation

| This bot | AnarchyBots library | Anarchy |
|---|---|---|
| [.env.example](.env.example): every setting | [Quick start](https://github.com/thefool403/AnarchyBots/blob/main/docs/quickstart.md) | [Bot API reference](https://api.anarchyapps.org/developers/bots) |
| [PLAN.md](PLAN.md): design, commands, UI | [Run on your own device (ngrok)](https://github.com/thefool403/AnarchyBots/blob/main/docs/ngrok.md) | [AnarchyBots on PyPI](https://pypi.org/project/AnarchyBots/) |
| [LICENSE](LICENSE): MIT | [Live audio](https://github.com/thefool403/AnarchyBots/blob/main/docs/live-audio.md) | [ngrok](https://ngrok.com) · [Termux](https://termux.dev) |
| | [Troubleshooting](https://github.com/thefool403/AnarchyBots/blob/main/docs/troubleshooting.md) | |

## Development

```bash
python -m pip install -r requirements.txt pytest pytest-asyncio ruff mypy
ruff check . && ruff format --check . && mypy && pytest
MUSICBOT_LIVE_TEST=1 pytest tests/test_live_youtube.py     # real YouTube + ffmpeg, no Anarchy
```

Tests run the commands end to end on the SDK's in-process fake Anarchy server and a mock audio room, in both polling and ngrok
delivery (signed webhooks into the local server, with a stand-in for the ngrok program). What they cannot prove: a real LiveKit room
accepting the audio, and a real ngrok tunnel. Test those once with `python main.py check`, then `!join` in a test community.

Layout: `main.py` (entry point), `anarchy_musicbot/` (the bot), `docs/assets/` (README pictures), `tests/`, `requirements.txt`,
`.env.example`.

<details>
<summary><b>Publish to PyPI (optional)</b></summary>

`main.py` needs no publishing, but the folder also builds as a package (`pip install anarchy-musicbot` then `anarchy-musicbot`):

```bash
python -m pip install build twine
python -m build
twine check dist/*
twine upload dist/*          # needs a PyPI API token; never put it in a file in this folder
```

Raise `__version__` in `anarchy_musicbot/__init__.py` for every release (PyPI never accepts the same version twice). The README
pictures are relative paths: they show on GitHub; for the PyPI page, point them at your repository's raw URLs.

</details>

## Community

- Discord: <https://discord.gg/MMsv3MesK>
- GitHub: <https://github.com/thefool403/AnarchyBots> (the library this bot is built with; issues and pull requests welcome)
- Library maintainer: [@thefool403](https://github.com/thefool403)

## License

MIT, see [LICENSE](LICENSE). *Anarchy* and its API belong to their owners; this project is independent and not affiliated with them.
