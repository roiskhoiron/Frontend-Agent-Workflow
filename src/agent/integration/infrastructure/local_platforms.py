"""Local file-based ticket and docs platforms (no real platform API is configured in the specs:
skills/_shared/board.md says the ticket platform is "none" until the user chooses one).

Tickets: ``<state_dir>/tickets/<KODE>.json`` = {"title", "body", "status", "comments": [...]}
Docs:    ``<state_dir>/docs/<kind>/<key>.md``
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from agent.shared.identifiers import TicketId
from agent.workflow.application.ports import TicketNotFound, TicketView

ALLOWED_STATUSES = ("Todo", "In Progress", "Ready To Review")  # never "Done": humans only
_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,150}$")


class PlatformError(ValueError):
    pass


class LocalTicketPlatform:
    def __init__(self, state_dir: Path) -> None:
        self.root = state_dir / "tickets"

    def _path(self, ticket_id: TicketId) -> Path:
        return self.root / f"{ticket_id.value}.json"

    def _load(self, ticket_id: TicketId) -> dict[str, Any]:
        path = self._path(ticket_id)
        if not path.exists():
            raise TicketNotFound(f"ticket {ticket_id} not found ({path})")
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data

    def _save(self, ticket_id: TicketId, data: dict[str, Any]) -> None:
        path = self._path(ticket_id)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def create(self, ticket_id: TicketId, title: str, body: str = "", status: str = "Todo") -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if self._path(ticket_id).exists():
            raise PlatformError(f"ticket {ticket_id} already exists")
        self._save(ticket_id, {"title": title, "body": body, "status": status, "comments": []})

    def read(self, ticket_id: TicketId) -> TicketView:
        d = self._load(ticket_id)
        return TicketView(
            ticket_id,
            str(d.get("title", "")),
            str(d.get("body", "")),
            str(d.get("status", "Todo")),
            tuple(str(c) for c in d.get("comments", [])),
        )

    def comment(self, ticket_id: TicketId, text: str) -> None:
        d = self._load(ticket_id)
        d.setdefault("comments", []).append(text)
        self._save(ticket_id, d)

    def set_status(self, ticket_id: TicketId, status: str) -> None:
        if status not in ALLOWED_STATUSES:
            raise PlatformError(f"status {status!r} not allowed (allowed: {', '.join(ALLOWED_STATUSES)})")
        d = self._load(ticket_id)
        d["status"] = status
        self._save(ticket_id, d)


class LocalDocsPlatform:
    def __init__(self, state_dir: Path) -> None:
        self.root = state_dir / "docs"

    def path_for(self, kind: str, key: str) -> Path:
        if not _SAFE.match(kind) or not _SAFE.match(key):
            raise PlatformError(f"kind/key not allowed as file names: {kind!r}/{key!r}")
        return self.root / kind / f"{key}.md"

    def publish(self, kind: str, key: str, content: str) -> str:
        path = self.path_for(kind, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return str(path)
