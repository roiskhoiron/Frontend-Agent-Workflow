"""Gate and Approval: a point where a human decides before work continues.

Spec: "Selalu berhenti dan tanya" (skills/_shared/rules.md) and the flow-specific gates.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class GateKind(StrEnum):
    TOOL_APPROVAL = "tool_approval"  # a write/ticket change that needs a "ya"
    ESCALATION = "escalation"  # a flow step failed too often; a human decides what next


class GateStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class GateAlreadyDecided(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Approval:
    approved: bool
    by: str
    at: datetime
    note: str = ""

    def __post_init__(self) -> None:
        if not self.by.strip():
            raise ValueError("an approval names who decided")


@dataclass(slots=True)
class Gate:
    gate_id: str
    kind: GateKind
    reason: str
    requested_at: datetime
    status: GateStatus = GateStatus.PENDING
    approval: Approval | None = None

    def __post_init__(self) -> None:
        if not self.gate_id or not self.reason:
            raise ValueError("a gate needs an id and a reason")

    @property
    def is_pending(self) -> bool:
        return self.status is GateStatus.PENDING

    def decide(self, approval: Approval) -> None:
        if not self.is_pending:
            raise GateAlreadyDecided(f"gate {self.gate_id} is already {self.status}")
        if approval.at < self.requested_at:
            raise ValueError("a gate cannot be decided before it was requested")
        self.approval = approval
        self.status = GateStatus.APPROVED if approval.approved else GateStatus.REJECTED
