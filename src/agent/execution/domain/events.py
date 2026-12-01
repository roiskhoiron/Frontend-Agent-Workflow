"""Domain events of a run. The run's event log is the source of truth for its state."""

from __future__ import annotations

from dataclasses import dataclass

from agent.execution.domain.step import Step
from agent.execution.domain.values import Briefing, PartialStep, RunId, StopReason, ToolCall
from agent.shared.events import DomainEvent
from agent.shared.identifiers import RoleName, TicketId


@dataclass(frozen=True, slots=True, kw_only=True)
class RunStarted(DomainEvent):
    run_id: RunId
    ticket_id: TicketId
    role: RoleName
    flow: str
    skill: str
    step_index: int
    max_steps: int
    token_limit: int
    dry_run: bool
    briefing: Briefing


@dataclass(frozen=True, slots=True, kw_only=True)
class StepCompleted(DomainEvent):
    run_id: RunId
    step: Step


@dataclass(frozen=True, slots=True, kw_only=True)
class GateRequested(DomainEvent):
    run_id: RunId
    gate_id: str
    kind: str
    reason: str
    partial: PartialStep

    @property
    def pending_call(self) -> ToolCall:
        return self.partial.pending_call


@dataclass(frozen=True, slots=True, kw_only=True)
class GateApproved(DomainEvent):
    run_id: RunId
    gate_id: str
    by: str
    note: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class GateRejected(DomainEvent):
    run_id: RunId
    gate_id: str
    by: str
    note: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class HandoffProduced(DomainEvent):
    run_id: RunId
    handoff_json: str


@dataclass(frozen=True, slots=True, kw_only=True)
class RunCompleted(DomainEvent):
    run_id: RunId


@dataclass(frozen=True, slots=True, kw_only=True)
class RunFailed(DomainEvent):
    run_id: RunId
    stop_reason: StopReason
    detail: str


RunEvent = (
    RunStarted
    | StepCompleted
    | GateRequested
    | GateApproved
    | GateRejected
    | HandoffProduced
    | RunCompleted
    | RunFailed
)
