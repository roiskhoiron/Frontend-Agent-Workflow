"""Run aggregate: one role working on one flow step of one ticket.

Every state change is an event. ``Run.replay(events)`` rebuilds the same state from the log, so the
event log is the only thing that has to be stored.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from agent.execution.domain.events import (
    GateApproved,
    GateRejected,
    GateRequested,
    HandoffProduced,
    RunCompleted,
    RunEvent,
    RunFailed,
    RunStarted,
    StepCompleted,
)
from agent.execution.domain.step import Step
from agent.execution.domain.values import Briefing, PartialStep, RunId, StopReason, TokenBudget
from agent.shared.identifiers import RoleName, TicketId


class RunStatus(StrEnum):
    RUNNING = "running"
    AWAITING_GATE = "awaiting_gate"
    COMPLETED = "completed"
    FAILED = "failed"


class GateDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class RunInvariantViolated(Exception):
    """A command was refused because it would break an invariant of the Run aggregate."""


class Run:
    def __init__(self) -> None:
        self._events: list[RunEvent] = []
        self._new: list[RunEvent] = []
        self.id: RunId | None = None
        self.ticket_id: TicketId | None = None
        self.role: RoleName | None = None
        self.flow = ""
        self.skill = ""
        self.step_index = 0
        self.max_steps = 0
        self.budget: TokenBudget | None = None
        self.dry_run = True
        self.briefing: Briefing | None = None
        self.status = RunStatus.RUNNING
        self.stop_reason: StopReason | None = None
        self.failure_detail = ""
        self.steps: list[Step] = []
        self.handoff_json: str | None = None
        self.gate_count = 0
        self.pending_gate: GateRequested | None = None
        # a decided gate whose interrupted step is not finished yet: (gate, decision, by, note)
        self.resolved_gate: tuple[GateRequested, GateDecision, str, str] | None = None

    # ---- construction -------------------------------------------------------------------
    @classmethod
    def start(
        cls,
        *,
        run_id: RunId,
        ticket_id: TicketId,
        role: RoleName,
        flow: str,
        skill: str,
        step_index: int,
        max_steps: int,
        token_limit: int,
        dry_run: bool,
        briefing: Briefing,
        at: datetime,
    ) -> Run:
        if max_steps < 1:
            raise RunInvariantViolated("max_steps must be at least 1")
        if step_index < 0:
            raise RunInvariantViolated("step_index cannot be negative")
        TokenBudget(token_limit)  # validates the limit
        run = cls()
        run._raise(
            RunStarted(
                at=at,
                run_id=run_id,
                ticket_id=ticket_id,
                role=role,
                flow=flow,
                skill=skill,
                step_index=step_index,
                max_steps=max_steps,
                token_limit=token_limit,
                dry_run=dry_run,
                briefing=briefing,
            )
        )
        return run

    @classmethod
    def replay(cls, events: list[RunEvent]) -> Run:
        if not events or not isinstance(events[0], RunStarted):
            raise RunInvariantViolated("a run log must start with RunStarted")
        run = cls()
        for event in events:
            run._apply(event)
            run._events.append(event)
        return run

    # ---- queries ------------------------------------------------------------------------
    @property
    def events(self) -> tuple[RunEvent, ...]:
        return tuple(self._events)

    def pull_new_events(self) -> list[RunEvent]:
        """Events raised since the last call; the repository appends them to the log."""
        new, self._new = self._new, []
        return new

    @property
    def is_stopped(self) -> bool:
        return self.status in (RunStatus.COMPLETED, RunStatus.FAILED)

    @property
    def next_step_index(self) -> int:
        return len(self.steps) + 1

    def limit_reached(self) -> StopReason | None:
        assert self.budget is not None
        if len(self.steps) >= self.max_steps:
            return StopReason.MAX_STEPS
        if self.budget.exhausted:
            return StopReason.TOKEN_BUDGET
        return None

    # ---- commands -----------------------------------------------------------------------
    def record_step(self, step: Step, *, at: datetime) -> None:
        self._require(RunStatus.RUNNING, "add a step")
        if self.pending_gate is not None:
            raise RunInvariantViolated("cannot add a step while a gate is pending")
        if step.index != self.next_step_index:
            raise RunInvariantViolated(f"expected step {self.next_step_index}, got {step.index}")
        if len(self.steps) >= self.max_steps:
            raise RunInvariantViolated("max_steps reached")
        self._raise(StepCompleted(at=at, run_id=self._id, step=step))

    def request_gate(self, *, kind: str, reason: str, partial: PartialStep, at: datetime) -> str:
        self._require(RunStatus.RUNNING, "request a gate")
        gate_id = f"{self._id}.g{self.gate_count + 1}"
        self._raise(
            GateRequested(at=at, run_id=self._id, gate_id=gate_id, kind=kind, reason=reason, partial=partial)
        )
        return gate_id

    def approve_gate(self, gate_id: str, *, by: str, note: str = "", at: datetime) -> None:
        self._require_pending(gate_id)
        self._raise(GateApproved(at=at, run_id=self._id, gate_id=gate_id, by=by, note=note))

    def reject_gate(self, gate_id: str, *, by: str, note: str = "", at: datetime) -> None:
        self._require_pending(gate_id)
        self._raise(GateRejected(at=at, run_id=self._id, gate_id=gate_id, by=by, note=note))

    def take_resolved_gate(self) -> tuple[GateRequested, GateDecision, str, str] | None:
        """The decided gate the loop must finish first (the interrupted step), if any."""
        return self.resolved_gate

    def produce_handoff(self, handoff_json: str, *, at: datetime) -> None:
        self._require(RunStatus.RUNNING, "produce a handoff")
        if self.handoff_json is not None:
            raise RunInvariantViolated("a run produces exactly one handoff")
        self._raise(HandoffProduced(at=at, run_id=self._id, handoff_json=handoff_json))

    def complete(self, *, at: datetime) -> None:
        self._require(RunStatus.RUNNING, "complete")
        if self.handoff_json is None:
            raise RunInvariantViolated("a run cannot complete without a handoff")
        self._raise(RunCompleted(at=at, run_id=self._id))

    def fail(self, reason: StopReason, detail: str, *, at: datetime) -> None:
        if self.is_stopped:
            raise RunInvariantViolated("the run already stopped")
        if not reason.is_terminal or reason is StopReason.COMPLETED:
            raise RunInvariantViolated(f"{reason} is not a failure reason")
        self._raise(RunFailed(at=at, run_id=self._id, stop_reason=reason, detail=detail))

    # ---- internals ----------------------------------------------------------------------
    @property
    def _id(self) -> RunId:
        assert self.id is not None
        return self.id

    def _require(self, status: RunStatus, action: str) -> None:
        if self.status is not status:
            raise RunInvariantViolated(f"cannot {action}: run is {self.status}")

    def _require_pending(self, gate_id: str) -> None:
        if self.status is not RunStatus.AWAITING_GATE or self.pending_gate is None:
            raise RunInvariantViolated("no gate is pending on this run")
        if self.pending_gate.gate_id != gate_id:
            raise RunInvariantViolated(f"pending gate is {self.pending_gate.gate_id}, not {gate_id}")

    def _raise(self, event: RunEvent) -> None:
        self._apply(event)
        self._events.append(event)
        self._new.append(event)

    def _apply(self, event: RunEvent) -> None:
        match event:
            case RunStarted():
                self.id, self.ticket_id, self.role = event.run_id, event.ticket_id, event.role
                self.flow, self.skill, self.step_index = event.flow, event.skill, event.step_index
                self.max_steps, self.dry_run = event.max_steps, event.dry_run
                self.briefing = event.briefing
                self.budget = TokenBudget(event.token_limit)
            case StepCompleted():
                assert self.budget is not None
                self.steps.append(event.step)
                self.budget = self.budget.spend(event.step.usage)
                self.resolved_gate = None
            case GateRequested():
                self.gate_count += 1
                self.pending_gate = event
                self.resolved_gate = None
                self.status, self.stop_reason = RunStatus.AWAITING_GATE, StopReason.GATE_PENDING
            case GateApproved() | GateRejected():
                assert self.pending_gate is not None
                decision = GateDecision.APPROVED if isinstance(event, GateApproved) else GateDecision.REJECTED
                self.resolved_gate = (self.pending_gate, decision, event.by, event.note)
                self.pending_gate = None
                self.status, self.stop_reason = RunStatus.RUNNING, None
            case HandoffProduced():
                self.handoff_json = event.handoff_json
            case RunCompleted():
                self.status, self.stop_reason = RunStatus.COMPLETED, StopReason.COMPLETED
            case RunFailed():
                self.status, self.stop_reason = RunStatus.FAILED, event.stop_reason
                self.failure_detail = event.detail
                self.pending_gate = None
