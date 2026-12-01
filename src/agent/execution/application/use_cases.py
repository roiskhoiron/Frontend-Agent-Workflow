"""Use cases of the execution context: start a role run, resume it, decide its gate."""

from __future__ import annotations

import json
from dataclasses import dataclass

from agent.execution.application.loop import LoopDeps, drive
from agent.execution.domain.events import GateRequested
from agent.execution.domain.run import Run, RunStatus
from agent.execution.domain.values import Briefing, RunId, StopReason
from agent.governance.application.authorizer import check_gate_decision
from agent.shared.identifiers import RoleName, TicketId


@dataclass(frozen=True, slots=True)
class RoleRunRequest:
    run_id: str
    ticket_id: str
    role: str
    flow: str
    skill: str
    step_index: int
    system: str
    task: str
    tool_names: tuple[str, ...]
    handoff_schema: dict[str, object]
    max_steps: int
    token_limit: int
    dry_run: bool


@dataclass(frozen=True, slots=True)
class RoleRunResult:
    run_id: str
    stop_reason: StopReason
    handoff: dict[str, object] | None
    gate_id: str | None
    detail: str


class UnknownRun(LookupError):
    pass


class RunNotResumable(RuntimeError):
    pass


def _result(run: Run, reason: StopReason) -> RoleRunResult:
    assert run.id is not None
    handoff = json.loads(run.handoff_json) if run.handoff_json else None
    gate = run.pending_gate.gate_id if run.pending_gate else None
    return RoleRunResult(run.id.value, reason, handoff, gate, run.failure_detail)


class ExecutionService:
    def __init__(self, deps: LoopDeps) -> None:
        self.deps = deps

    def run_role(self, req: RoleRunRequest) -> RoleRunResult:
        run_id = RunId(req.run_id)
        if self.deps.runs.exists(run_id):
            raise RunNotResumable(f"run {run_id} already exists; use resume")
        run = Run.start(
            run_id=run_id,
            ticket_id=TicketId(req.ticket_id),
            role=RoleName(req.role),
            flow=req.flow,
            skill=req.skill,
            step_index=req.step_index,
            max_steps=req.max_steps,
            token_limit=req.token_limit,
            dry_run=req.dry_run,
            briefing=Briefing(
                req.system, req.task, req.tool_names, json.dumps(req.handoff_schema, sort_keys=True)
            ),
            at=self.deps.clock.now(),
        )
        self.deps.runs.append(run_id, run.pull_new_events())
        return _result(run, drive(run, self.deps))

    def load(self, run_id: str) -> Run:
        rid = RunId(run_id)
        if not self.deps.runs.exists(rid):
            raise UnknownRun(f"run {run_id} not found")
        return Run.replay(self.deps.runs.load(rid))

    def resume(self, run_id: str) -> RoleRunResult:
        run = self.load(run_id)
        if run.status is RunStatus.AWAITING_GATE:
            return _result(run, StopReason.GATE_PENDING)
        if run.is_stopped:
            assert run.stop_reason is not None
            return _result(run, run.stop_reason)
        return _result(run, drive(run, self.deps))

    def decide_gate(self, gate_id: str, *, approved: bool, by: str, note: str = "") -> str:
        """Record a human decision on the run's pending gate. Returns the run id to resume."""
        run_id = gate_id.rsplit(".g", 1)[0]
        run = self.load(run_id)
        pending: GateRequested | None = run.pending_gate
        if pending is None or pending.gate_id != gate_id:
            raise RunNotResumable(f"gate {gate_id} is not pending")
        now = self.deps.clock.now()
        check_gate_decision(
            gate_id=gate_id,
            kind=pending.kind,
            reason=pending.reason,
            requested_at=pending.at,
            approved=approved,
            by=by,
            at=now,
        )
        if approved:
            run.approve_gate(gate_id, by=by, note=note, at=now)
        else:
            run.reject_gate(gate_id, by=by, note=note, at=now)
        assert run.id is not None
        self.deps.runs.append(run.id, run.pull_new_events())
        return run.id.value

    def pending_gates(self) -> list[GateRequested]:
        gates = []
        for run_id in self.deps.runs.run_ids():
            run = Run.replay(self.deps.runs.load(run_id))
            if run.pending_gate is not None:
                gates.append(run.pending_gate)
        return gates
