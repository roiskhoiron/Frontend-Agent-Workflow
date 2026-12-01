"""Epic (aggregate root) owns Tickets. Spec: a ``--batch`` of tickets run through one flow."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from agent.shared.identifiers import TicketId
from agent.workflow.domain.handoff import Handoff, HandoffStatus


class TicketStatus(StrEnum):
    TODO = "Todo"
    IN_PROGRESS = "In Progress"
    READY_TO_REVIEW = "Ready To Review"
    DONE = "Done"


class WorkflowInvariantViolated(Exception):
    pass


@dataclass(slots=True)
class Ticket:
    """A ticket inside an epic: where it is in the flow, its handoffs and its open gates."""

    id: TicketId
    title: str = ""
    status: TicketStatus = TicketStatus.TODO
    step_index: int = 0
    handoffs: list[Handoff] = field(default_factory=list)
    pending_gates: set[str] = field(default_factory=set)
    gate_reasons: dict[str, str] = field(default_factory=dict)
    attempts: dict[int, int] = field(default_factory=dict)
    run_count: int = 0
    active_run: str | None = None
    halted: str | None = None  # reason a human stopped this ticket (escalation rejected)

    @property
    def has_pending_gate(self) -> bool:
        return bool(self.pending_gates)

    def record_handoff(self, handoff: Handoff) -> None:
        if handoff.ticket_id != self.id:
            raise WorkflowInvariantViolated(f"handoff for {handoff.ticket_id} given to {self.id}")
        if handoff.step_index != self.step_index:
            raise WorkflowInvariantViolated(
                f"handoff for step {handoff.step_index}, ticket is at step {self.step_index}"
            )
        if self.has_pending_gate:
            raise WorkflowInvariantViolated("cannot record a handoff while a gate is pending")
        self.handoffs.append(handoff)
        if handoff.status.advances_flow:
            self.step_index += 1
        else:
            self.attempts[self.step_index] = self.attempts.get(self.step_index, 0) + 1

    def record_failed_attempt(self) -> int:
        self.attempts[self.step_index] = self.attempts.get(self.step_index, 0) + 1
        return self.attempts[self.step_index]

    def reset_attempts(self) -> None:
        self.attempts.pop(self.step_index, None)

    def open_gate(self, gate_id: str, reason: str = "") -> None:
        if gate_id in self.pending_gates:
            raise WorkflowInvariantViolated(f"gate {gate_id} is already open")
        self.pending_gates.add(gate_id)
        self.gate_reasons[gate_id] = reason

    def close_gate(self, gate_id: str) -> None:
        if gate_id not in self.pending_gates:
            raise WorkflowInvariantViolated(f"gate {gate_id} is not open on {self.id}")
        self.pending_gates.discard(gate_id)
        self.gate_reasons.pop(gate_id, None)

    def start_run(self, run_id: str) -> None:
        if self.active_run is not None:
            raise WorkflowInvariantViolated(f"{self.id} already has an active run {self.active_run}")
        if self.halted:
            raise WorkflowInvariantViolated(f"{self.id} is halted: {self.halted}")
        self.run_count += 1
        self.active_run = run_id

    def end_run(self) -> None:
        self.active_run = None

    def halt(self, reason: str) -> None:
        if self.has_pending_gate:
            raise WorkflowInvariantViolated("close the pending gates before halting a ticket")
        self.halted = reason

    def move_to(self, status: TicketStatus) -> None:
        if status is TicketStatus.DONE and self.has_pending_gate:
            raise WorkflowInvariantViolated("a ticket cannot be done while a gate is pending")
        self.status = status

    def finished(self, flow_length: int) -> bool:
        return self.step_index >= flow_length


@dataclass(slots=True)
class Epic:
    epic_id: str
    flow: str
    dry_run: bool = True
    tickets: dict[TicketId, Ticket] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.epic_id or not self.flow:
            raise WorkflowInvariantViolated("an epic needs an id and a flow")

    def add_ticket(self, ticket_id: TicketId, title: str = "") -> Ticket:
        if ticket_id in self.tickets:
            raise WorkflowInvariantViolated(f"{ticket_id} is already in epic {self.epic_id}")
        ticket = Ticket(ticket_id, title)
        self.tickets[ticket_id] = ticket
        return ticket

    def ticket(self, ticket_id: TicketId) -> Ticket:
        try:
            return self.tickets[ticket_id]
        except KeyError:
            raise WorkflowInvariantViolated(f"{ticket_id} is not in epic {self.epic_id}") from None

    def record_handoff(self, handoff: Handoff) -> None:
        self.ticket(handoff.ticket_id).record_handoff(handoff)

    def next_ticket(self, flow_length: int) -> Ticket | None:
        """First ticket that can make progress: not finished and not waiting for a gate."""
        for ticket in self.tickets.values():
            if not ticket.finished(flow_length) and not ticket.has_pending_gate and not ticket.halted:
                return ticket
        return None

    def is_complete(self, flow_length: int) -> bool:
        return all(t.finished(flow_length) for t in self.tickets.values())

    def ticket_with_gate(self, gate_id: str) -> Ticket | None:
        return next((t for t in self.tickets.values() if gate_id in t.pending_gates), None)

    def ticket_with_run(self, run_id: str) -> Ticket | None:
        return next((t for t in self.tickets.values() if t.active_run == run_id), None)

    def blocked_tickets(self) -> list[Ticket]:
        return [t for t in self.tickets.values() if t.has_pending_gate]

    def last_handoff(self, ticket_id: TicketId) -> Handoff | None:
        handoffs = self.ticket(ticket_id).handoffs
        return handoffs[-1] if handoffs else None

    def handoffs_with_status(self, status: HandoffStatus) -> list[Handoff]:
        return [h for t in self.tickets.values() for h in t.handoffs if h.status is status]
