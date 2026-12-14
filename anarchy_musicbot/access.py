"""Who may do what. One rule, used by every command.

Roles come only from the server-signed event (``author.role``); text typed in chat never grants anything.
"""

from __future__ import annotations

from AnarchyBot.constants import STAFF_ROLES

from anarchy_musicbot.config import Settings
from anarchy_musicbot.store import Store

__all__ = ["AGENT_ROLE", "Access", "refusal_text"]

AGENT_ROLE = 100


def refusal_text(mode: str) -> str:
    if mode == "admin":
        return "Only this bot's owners can do that here."
    if mode == "dj":
        return "Only this bot's owners and this chat's DJs can do that here."
    return "Only leaders, curators, DJs and this bot's owners can do that here."


class Access:
    def __init__(self, settings: Settings, store: Store) -> None:
        self._settings = settings
        self._store = store

    def is_owner(self, uid: str, role: int | None) -> bool:
        if uid in self._settings.owner_ids:
            return True
        return self._settings.agent_is_admin and role == AGENT_ROLE

    def can_control(
        self, chat_id: str, uid: str, role: int | None, *, requester_uid: str | None = None
    ) -> bool:
        """May this person use the sensitive controls (pause, skip, volume, ...) in this chat?

        ``requester_uid`` is the person who added the track being acted on; in mode ``everyone`` they may
        skip or remove their own track.
        """
        if self.is_owner(uid, role):
            return True
        prefs = self._store.prefs(chat_id)
        if prefs.mode == "admin":
            return False
        if uid in prefs.djs:
            return True
        if prefs.mode == "dj":
            return False
        return role in STAFF_ROLES or (requester_uid is not None and requester_uid == uid)

    def mode(self, chat_id: str) -> str:
        return self._store.prefs(chat_id).mode
