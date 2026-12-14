"""The terminal: colours, a compact start panel, and one tidy line per command, API call and room event.

Built on the SDK's ``ServeConsole`` (so ``test``, ``status``, ``logs api off`` and ``quit`` keep working) and
``rich`` (colours, Windows, Termux and ``NO_COLOR`` handled). Text that comes from outside (chat names, user
names, command arguments) is never read as markup: every line is assembled from plain strings with styles.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final

from AnarchyBot.transport.hooks import TransportHooks
from AnarchyBot.utils.redact import redact_text
from AnarchyBot.webhook.serve import ServeConsole
from rich import get_console
from rich.text import Text

from anarchy_musicbot import OPEN_SOURCE_LINE, REPO_URL, __version__
from anarchy_musicbot.commands.common import role_name
from anarchy_musicbot.text import printable

if TYPE_CHECKING:
    from collections.abc import Iterable

    from AnarchyBot.capabilities import BotCapabilities
    from AnarchyBot.models.bot import BotIdentity
    from AnarchyBot.transport.hooks import ErrorInfo, ResponseInfo
    from AnarchyBot.webhook.receiver import WebhookResult
    from rich.console import Console

    from anarchy_musicbot.config import Settings

__all__ = ["BotSummary", "MusicConsole", "bot_summary"]

_GUIDE_START: Final = "=" * 64
_GUIDE_END: Final = "-" * 64
_GUIDE_MAX_LINES: Final = 60  # if the SDK ever changes its guide, stop swallowing and show it as it is
_CHATS_SHOWN: Final = 3

# Badges: bold text on a coloured background, so each kind of line is found at a glance.
_TAG: Final = {
    "cmd": "bold white on blue",
    "chat": "bold black on cyan",
    "room": "bold white on magenta",
    "web": "bold white on red",
    "live": "bold black on bright_green",
    "play": "bold white on green",
    "skip": "bold white on red",
    "link": "bold black on bright_green",
    "next": "bold black on yellow",
    "keys": "bold white on bright_black",
    "open": "bold white on blue",
    "bot": "bold white on magenta",
    "id": "bold black on yellow",
    "ok": "bold black on green",
    "todo": "bold black on yellow",
    "bad": "bold white on red",
}


@dataclass(frozen=True, slots=True)
class BotSummary:
    """What to tell the person running the bot, as data (the console colours it, tests read it)."""

    name: str
    kind: str
    bot_id: str
    prefix: str
    chats: str
    ok: tuple[str, ...] = ()
    todo: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()


def bot_summary(
    identity: BotIdentity, caps: BotCapabilities, settings: Settings, link: str | None = None
) -> BotSummary:
    """Who the bot is, which chats it is in, and what is wrong or still to do (``link`` = the printed link)."""
    bot = identity.bot
    titles = [printable(t.title) or t.thread_id for t in identity.threads]
    shown = ", ".join(titles[:_CHATS_SHOWN]) + (
        f" +{len(titles) - _CHATS_SHOWN} more" if len(titles) > _CHATS_SHOWN else ""
    )
    chats = (
        f"{caps.thread_count}: {shown}"
        if titles
        else ("none yet" if caps.thread_count == 0 else str(caps.thread_count))
    )
    if caps.can_join_live_rooms:
        kind = f"community bot, live rooms up to {caps.max_live_rooms}"
    else:
        kind = f"{caps.kind or 'unknown'} bot"
    ok: list[str] = []
    todo: list[str] = []
    problems: list[str] = []
    if not caps.can_join_live_rooms:
        problems.append("This bot cannot join live rooms. Create a community bot instead.")
    saved = (bot.webhook_url or "").rstrip("/")
    if settings.delivery == "ngrok":
        if caps.webhook_paused:
            problems.append(
                "Anarchy paused this bot's webhook after repeated failures. Fix the cause, then send `test`."
            )
        if caps.events_mode != "webhook" or not saved:
            todo.append(
                "Paste the link above in the Anarchy app (bot > Settings > Developers > Webhook URL) and save."
            )
        elif link and saved != link.rstrip("/"):
            todo.append(
                f"The app has another webhook URL ({printable(saved, 70)}). Paste the link above and save."
            )
        else:
            ok.append("The webhook in the Anarchy app matches the link")
    elif caps.events_mode == "webhook":
        problems.append(
            "A webhook URL is still saved in the Anarchy app, so polling gets nothing. Clear it there."
        )
    else:
        ok.append("Polling: nothing to set in the Anarchy app")
    if caps.thread_count == 0:
        todo.append("Give the bot id above to the community leader who adds the bot to a chat.")
    return BotSummary(
        name=printable(bot.name),
        kind=kind,
        bot_id=bot.bot_id,
        prefix=settings.prefix,
        chats=chats,
        ok=tuple(ok),
        todo=tuple(todo),
        problems=tuple(problems),
    )


def _status_style(status: int) -> str:
    if status < 300:
        return "green"
    if status < 400:
        return "cyan"
    return "yellow" if status < 500 else "bold red"


class MusicConsole(ServeConsole):
    """Coloured, minimal console: the link, the bot, who ran which command, every API call, room news."""

    def __init__(
        self,
        *,
        secrets: Iterable[str] = (),
        terminal: Console | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(out=self._plain, secrets=secrets, clock=clock)
        self._hide = [s for s in secrets if s]
        self._terminal = terminal
        self._now = clock if clock is not None else datetime.now
        self._print_lock = threading.Lock()
        self._guide: list[str] | None = None
        self.link: str | None = None
        self.prefix = "!"
        self.chats: dict[str, str] = {}

    # ------------------------------------------------------------------ output primitives
    def add_secret(self, value: str) -> None:
        super().add_secret(value)
        if value and value not in self._hide:
            self._hide.append(value)

    def _scrub(self, text: str) -> str:
        return redact_text(text, self._hide)

    def _show(self, renderable: Any, **options: Any) -> None:
        with self._print_lock:
            (self._terminal or get_console()).print(renderable, soft_wrap=True, **options)

    def _emit(self, *parts: str | tuple[str, str]) -> None:
        text = Text()
        for part in parts:
            if isinstance(part, str):
                text.append(self._scrub(part))
            else:
                text.append(self._scrub(part[0]), style=part[1])
        self._show(text, highlight=False)

    def _line(self, tag: str, *body: str | tuple[str, str]) -> None:
        stamp = self._now().strftime("%H:%M:%S")
        self._emit((stamp, "dim"), " ", (f" {tag.upper():<4} ", _TAG[tag]), " ", *body)

    def _plain(self, line: str) -> None:
        style = "yellow" if line.startswith("[tunnel") else ""
        self._show(self._scrub(line), markup=False, highlight=not style, style=style)

    def _on(self, category: str) -> bool:
        return category in self._enabled

    # ------------------------------------------------------------------ SDK text: swallow its long guide
    def say(self, text: str = "") -> None:
        if self._guide is None and text == _GUIDE_START:
            self._guide = []
            return
        if self._guide is not None:
            if text == _GUIDE_END:
                guide, self._guide = self._guide, None
                self._panel(guide)
                return
            self._guide.append(text)
            if len(self._guide) > _GUIDE_MAX_LINES:  # not the guide we know: show it untouched
                lines, self._guide = [_GUIDE_START, *self._guide], None
                for line in lines:
                    self._plain(line)
            return
        self._plain(text)

    def _panel(self, guide: list[str]) -> None:
        self.link = next((ln.strip() for ln in guide if ln.strip().startswith("https://")), None)
        self._emit()
        self._emit((f" ANARCHY MUSICBOT {__version__} ", "bold white on blue"), ("  ngrok webhook", "bold"))
        if self.link is None:  # no public link: show what the SDK said, as it said it
            for line in guide:
                self._plain(line)
            return
        self._emit((" LINK ", _TAG["link"]), " ", (self.link, "bold bright_green underline"))
        self._emit(
            (" NEXT ", _TAG["next"]),
            " Paste it in the Anarchy app: your bot > Settings > Developers > Webhook URL, then save.",
        )
        keys = (
            "test · url · status · logs api off · quit   (Ctrl+C also stops)"
            if not any("No keyboard input" in ln for ln in guide)
            else "Ctrl+C stops the bot"
        )
        self._emit((" KEYS ", _TAG["keys"]), " ", (keys, "dim"))
        self._open_source()
        self._emit()

    def tunnel_log(self, level: str, message: str) -> None:
        if "Stopping forwarder" in message:  # ngrok's normal goodbye, not a warning
            return
        super().tunnel_log(level, message)

    # ------------------------------------------------------------------ what the operator needs to see
    def banner(self, mode: str) -> None:
        """The header when there is no link (polling)."""
        self._emit()
        self._emit((f" ANARCHY MUSICBOT {__version__} ", "bold white on blue"), (f"  {mode}", "bold"))
        self._emit((" KEYS ", _TAG["keys"]), " ", ("Ctrl+C stops the bot", "dim"))
        self._open_source()

    def _open_source(self) -> None:
        self._emit(
            (" OPEN ", _TAG["open"]), " ", (f"{OPEN_SOURCE_LINE}  ·  ", "dim"), (REPO_URL, "underline")
        )

    def bot_card(self, identity: BotIdentity, caps: BotCapabilities, settings: Settings) -> None:
        card = bot_summary(identity, caps, settings, self.link)
        self.chats = {t.thread_id: printable(t.title) or t.thread_id for t in identity.threads}
        self._emit()
        self._emit(
            (" BOT  ", _TAG["bot"]),
            " ",
            (card.name, "bold"),
            (f"  {card.kind}  ·  prefix {card.prefix}", "dim"),
        )
        self._emit(
            (" ID   ", _TAG["id"]),
            " ",
            (card.bot_id, "bold yellow"),
            ("   (the bot id: use it to add and join the bot)", "dim"),
        )
        self._emit((" CHAT ", _TAG["chat"]), " ", card.chats)
        for text in card.ok:
            self._emit((" OK   ", _TAG["ok"]), " ", (text, "green"))
        for text in card.todo:
            self._emit((" TODO ", _TAG["todo"]), " ", (text, "yellow"))
        for text in card.problems:
            self._emit((" FIX  ", _TAG["bad"]), " ", (text, "bold red"))

    def ready(self, sources: str) -> None:
        self._emit()
        self._line(
            "live",
            ("Online", "bold green"),
            f"  sources: {sources}  ·  type ",
            (f"{self.prefix}help", "bold"),
            " in a chat the bot is in",
        )

    # ------------------------------------------------------------------ feeds (SDK calls these)
    def play_note(self, kind: str, title: str, detail: str) -> None:
        """One line when a song starts or cannot be played (the bot calls this; ``kind`` is play or fail)."""
        if kind == "play":
            self._line("play", (printable(title, 70), "bold green"), (f"  {printable(detail, 80)}", "dim"))
        else:
            self._line("skip", (printable(title, 60), "bold"), (f"  {printable(detail, 90)}", "red"))

    def on_webhook(self, method: str, path: str, result: WebhookResult, milliseconds: float) -> None:
        self.counts[f"webhook_{result.action}"] += 1
        if result.action in {"rejected", "failed"} and self._on("webhook"):  # accepted ones are routine
            reason = printable(result.reason, 40)
            self._line("web", (f"{result.action} {result.status}", "bold red"), f"  {reason}")

    def on_event(self, event: Any) -> None:
        self.counts["events"] += 1
        kind = printable(getattr(event, "type", ""), 24)
        if not self._on("events"):
            return
        if kind == "message":
            self._command(event)
        elif kind == "thread.added":
            title = printable(getattr(getattr(event, "thread", None), "title", None)) or event.thread_id
            self.chats[event.thread_id] = title
            self._line(
                "chat", ("added to ", "green"), (title, "bold"), (f"  (chat id {event.thread_id})", "dim")
            )
        elif kind == "thread.removed":
            self._line("chat", ("removed from ", "red"), (self._chat(event.thread_id), "bold"))
        elif kind == "room.ready":
            self._line("room", ("ready in ", "green"), (self._chat(event.thread_id), "bold"))
        elif kind == "room.kicked":
            wait = getattr(event, "retry_after", None)
            self._line(
                "room",
                ("kicked from ", "bold red"),
                (self._chat(event.thread_id), "bold"),
                (f"  can rejoin in {wait}s" if wait else "", "dim"),
            )
        elif kind == "room.end":
            self._line("room", ("ended in ", "yellow"), (self._chat(event.thread_id), "bold"))
        elif kind == "ping":
            self._line("web", ("ping received: the tunnel works", "bold green"))

    def _chat(self, thread_id: str) -> str:
        return self.chats.get(thread_id) or f"chat {printable(thread_id, 24)}"

    def _command(self, event: Any) -> None:
        command = getattr(event, "command", None)
        if command is None:  # an ordinary chat message: not shown
            return
        author = event.message.author
        who = printable(author.nickname) or "someone"
        role = role_name(author.role)
        args = printable(" ".join(command.args), 70)
        self._line(
            "cmd",
            (who, "bold cyan"),
            (f" ({role + ' · ' if role != 'member' else ''}{author.uid[:8]})", "dim"),
            "  ",
            (f"{self.prefix}{printable(command.name, 24)}", "bold white"),
            (f" {args}" if args else "", "white"),
            (f"   in {self._chat(event.thread_id)}", "dim"),
        )

    @property
    def transport_hooks(self) -> TransportHooks:
        return TransportHooks(on_response=(self._api_response,), on_error=(self._api_error,))

    @staticmethod
    def _method_and_path(info: ResponseInfo | ErrorInfo) -> tuple[str, str]:
        req = info.request
        method = printable(req.method, 8).upper()
        label = printable(req.endpoint, 70)
        if label.upper().startswith(f"{method} "):
            label = label[len(method) + 1 :]
        return method, label

    def _api_response(self, info: ResponseInfo) -> None:
        ok = info.http_status < 400
        self.counts["api_ok" if ok else "api_failed"] += 1
        method, label = self._method_and_path(info)
        if not self._on("api") or (ok and method == "GET" and label.startswith("/events")):  # polling noise
            return
        retry = f"  retrying in {info.retry_delay:.1f}s" if info.will_retry and info.retry_delay else ""
        self._emit_api(
            method,
            label,
            (str(info.http_status), _status_style(info.http_status)),
            f"{info.duration * 1000:.0f}ms",
            retry,
        )

    def _api_error(self, info: ErrorInfo) -> None:
        self.counts["api_failed"] += 1
        if not self._on("api"):
            return
        method, label = self._method_and_path(info)
        self._emit_api(
            method,
            label,
            ("FAILED", "bold red"),
            "",
            f"  {printable(info.error_type, 40)}: {printable(info.message, 90)}"
            + ("  (will retry)" if info.will_retry else ""),
        )

    def _emit_api(self, method: str, label: str, status: tuple[str, str], took: str, note: str) -> None:
        stamp = self._now().strftime("%H:%M:%S")
        write = method != "GET"
        self._emit(
            (stamp, "dim"),
            " ",
            (" API  ", "bold black on bright_cyan" if write else "bold white on bright_black"),
            " ",
            (method, "bold" if write else "dim"),
            " ",
            (label, "" if write else "dim"),
            "  ",
            status,
            (f"  {took}" if took else "", "dim"),
            (note, "yellow"),
        )
