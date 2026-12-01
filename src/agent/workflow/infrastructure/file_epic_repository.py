"""Epics as JSON snapshots: ``<state_dir>/epics/<epic_id>.json`` (atomic replace on save)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from agent.shared.identifiers import RoleName, TicketId
from agent.workflow.application.ports import EpicNotFound
from agent.workflow.domain.epic import Epic, Ticket, TicketStatus
from agent.workflow.domain.handoff import Handoff, HandoffStatus

_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,150}$")


def _handoff(h: Handoff) -> dict[str, Any]:
    return {
        **h.to_mapping(),
        "ticket_id": h.ticket_id.value,
        "from_role": h.from_role.value,
        "step_index": h.step_index,
    }


def epic_to_json(epic: Epic) -> dict[str, Any]:
    return {
        "epic_id": epic.epic_id,
        "flow": epic.flow,
        "dry_run": epic.dry_run,
        "tickets": [
            {
                "id": t.id.value,
                "title": t.title,
                "status": t.status.value,
                "step_index": t.step_index,
                "handoffs": [_handoff(h) for h in t.handoffs],
                "pending_gates": sorted(t.pending_gates),
                "gate_reasons": t.gate_reasons,
                "attempts": {str(k): v for k, v in t.attempts.items()},
                "run_count": t.run_count,
                "active_run": t.active_run,
                "halted": t.halted,
            }
            for t in epic.tickets.values()
        ],
    }


def epic_from_json(data: dict[str, Any]) -> Epic:
    epic = Epic(data["epic_id"], data["flow"], dry_run=data["dry_run"])
    for t in data["tickets"]:
        ticket = Ticket(
            TicketId(t["id"]),
            t["title"],
            TicketStatus(t["status"]),
            t["step_index"],
            [
                Handoff(
                    h["kind"],
                    TicketId(h["ticket_id"]),
                    RoleName(h["from_role"]),
                    h["step_index"],
                    HandoffStatus(h["status"]),
                    h["summary"],
                    tuple(h["inputs"]),
                    tuple(h["outputs"]),
                    RoleName(h["next_role"]) if h["next_role"] else None,
                )
                for h in t["handoffs"]
            ],
            set(t["pending_gates"]),
            dict(t["gate_reasons"]),
            {int(k): v for k, v in t["attempts"].items()},
            t["run_count"],
            t["active_run"],
            t["halted"],
        )
        epic.tickets[ticket.id] = ticket
    return epic


class FileEpicRepository:
    def __init__(self, state_dir: Path) -> None:
        self.root = state_dir / "epics"

    def _path(self, epic_id: str) -> Path:
        if not _SAFE.match(epic_id):
            raise ValueError(f"epic id not allowed as a file name: {epic_id!r}")
        return self.root / f"{epic_id}.json"

    def save(self, epic: Epic) -> None:
        path = self._path(epic.epic_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(epic_to_json(epic), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def load(self, epic_id: str) -> Epic:
        path = self._path(epic_id)
        if not path.exists():
            raise EpicNotFound(f"epic {epic_id} not found in {self.root}")
        return epic_from_json(json.loads(path.read_text(encoding="utf-8")))

    def exists(self, epic_id: str) -> bool:
        return self._path(epic_id).exists()

    def epic_ids(self) -> list[str]:
        if not self.root.exists():
            return []
        return [p.stem for p in sorted(self.root.glob("*.json"))]
