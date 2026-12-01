"""Handoff: the artifact one role produces and the next role consumes.

Spec artifacts it covers: temuan (findings), rencana (plan), laporan uji (test report), laporan
validasi, keputusan. Schema: kind, inputs, outputs, status, next role, summary.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from agent.shared.identifiers import RoleName, TicketId


class HandoffStatus(StrEnum):
    DONE = "done"
    SKIPPED = "skipped"  # the step does not apply to this ticket (e.g. reproduce-browser on a feature)
    BLOCKED = "blocked"  # spec "Tertahan": cannot continue without something outside the role
    FAILED = "failed"

    @property
    def advances_flow(self) -> bool:
        return self in (HandoffStatus.DONE, HandoffStatus.SKIPPED)


class InvalidHandoff(ValueError):
    pass


HANDOFF_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["kind", "status", "summary", "outputs"],
    "additionalProperties": False,
    "properties": {
        "kind": {"type": "string", "minLength": 1},
        "status": {"enum": [s.value for s in HandoffStatus]},
        "summary": {"type": "string", "minLength": 1},
        "inputs": {"type": "array", "items": {"type": "string"}},
        "outputs": {"type": "array", "items": {"type": "string"}},
        "next_role": {"type": ["string", "null"]},
    },
}


@dataclass(frozen=True, slots=True)
class Handoff:
    kind: str
    ticket_id: TicketId
    from_role: RoleName
    step_index: int
    status: HandoffStatus
    summary: str
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    next_role: RoleName | None = None

    def __post_init__(self) -> None:
        if not self.kind.strip():
            raise InvalidHandoff("handoff kind is empty")
        if not self.summary.strip():
            raise InvalidHandoff("handoff summary is empty")
        if self.status is HandoffStatus.DONE and not self.outputs:
            raise InvalidHandoff("a done handoff lists at least one output")
        if self.step_index < 0:
            raise InvalidHandoff("step index cannot be negative")

    @classmethod
    def from_mapping(
        cls, data: dict[str, Any], *, ticket_id: TicketId, from_role: RoleName, step_index: int
    ) -> Handoff:
        """Build from the model's ``submit_handoff`` input (already JSON-schema checked by the tool)."""
        unknown = set(data) - set(HANDOFF_SCHEMA["properties"])
        if unknown:
            raise InvalidHandoff(f"unknown handoff fields: {sorted(unknown)}")
        try:
            status = HandoffStatus(data["status"])
            next_role = RoleName(data["next_role"]) if data.get("next_role") else None
            return cls(
                kind=str(data["kind"]),
                ticket_id=ticket_id,
                from_role=from_role,
                step_index=step_index,
                status=status,
                summary=str(data["summary"]),
                inputs=tuple(str(x) for x in data.get("inputs", [])),
                outputs=tuple(str(x) for x in data.get("outputs", [])),
                next_role=next_role,
            )
        except (KeyError, ValueError) as exc:
            raise InvalidHandoff(str(exc)) from exc

    def to_mapping(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "status": self.status.value,
            "summary": self.summary,
            "inputs": list(self.inputs),
            "outputs": list(self.outputs),
            "next_role": self.next_role.value if self.next_role else None,
        }
