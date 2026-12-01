"""Workflow use cases: RunEpic, RunTicket, ResumeRun, ApproveGate, RejectGate, ValidateConfig.

Orchestration: epic → tickets → flow steps → one role run per step (sequential in 1.0).
Failure policy: a step that fails (or hands off ``blocked``/``failed``) is retried with a new run
until ``retry_limit``; then an escalation gate stops the ticket until a human decides.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from agent.execution.application.ports import ToolInputError, ToolPort
from agent.execution.application.use_cases import ExecutionService, RoleRunRequest, RoleRunResult
from agent.execution.domain.values import StopReason
from agent.governance.application.authorizer import check_gate_decision
from agent.shared.clock import Clock
from agent.shared.identifiers import RoleName, TicketId
from agent.workflow.application.briefing import build_system, build_task
from agent.workflow.application.ports import (
    EpicNotFound,
    EpicRepository,
    RuntimeSettings,
    SpecCatalog,
    TicketPlatformPort,
)
from agent.workflow.domain.epic import Epic, Ticket
from agent.workflow.domain.handoff import HANDOFF_SCHEMA, Handoff, InvalidHandoff
from agent.workflow.domain.spec import SkillFlow


class WorkflowError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class StepOutcome:
    ticket_id: str
    step_index: int
    skill: str
    role: str
    run_id: str
    stop_reason: str
    detail: str = ""


@dataclass(slots=True)
class EpicReport:
    epic_id: str
    flow: str
    outcomes: list[StepOutcome] = field(default_factory=list)
    pending_gates: dict[str, str] = field(default_factory=dict)  # gate id -> reason
    complete: bool = False
    halted: dict[str, str] = field(default_factory=dict)


class WorkflowService:
    def __init__(
        self,
        *,
        catalog: SpecCatalog,
        settings: RuntimeSettings,
        epics: EpicRepository,
        tickets: TicketPlatformPort,
        execution: ExecutionService,
        clock: Clock,
    ) -> None:
        self.catalog, self.settings, self.epics = catalog, settings, epics
        self.tickets, self.execution, self.clock = tickets, execution, clock

    # ---- use cases ----------------------------------------------------------------------
    def run_epic(
        self, flow_name: str, ticket_ids: Sequence[str], *, epic_id: str | None = None, dry_run: bool = True
    ) -> EpicReport:
        flow = self._flow(flow_name)
        ids = [TicketId(t) for t in ticket_ids]
        if not ids:
            raise WorkflowError("an epic needs at least one ticket")
        epic_id = epic_id or f"{flow.name}.{'+'.join(t.value for t in ids)}"
        if self.epics.exists(epic_id):
            raise WorkflowError(f"epic {epic_id} already exists; use `agent status` / `agent resume`")
        epic = Epic(epic_id, flow.name, dry_run=dry_run)
        for ticket_id in ids:
            epic.add_ticket(ticket_id, self.tickets.read(ticket_id).title)
        self.epics.save(epic)
        return self._advance(epic, EpicReport(epic.epic_id, flow.name))

    def run_ticket(self, flow_name: str, ticket_id: str, *, dry_run: bool = True) -> EpicReport:
        return self.run_epic(flow_name, [ticket_id], dry_run=dry_run)

    def resume(self, epic_id: str) -> EpicReport:
        epic = self._load(epic_id)
        return self._advance(epic, EpicReport(epic.epic_id, epic.flow))

    def resume_run(self, run_id: str) -> EpicReport:
        epic, _ = self._find_run(run_id)
        return self.resume(epic.epic_id)

    def approve_gate(self, gate_id: str, *, by: str, note: str = "") -> str:
        return self._decide(gate_id, approved=True, by=by, note=note)

    def reject_gate(self, gate_id: str, *, by: str, note: str = "") -> str:
        return self._decide(gate_id, approved=False, by=by, note=note)

    def status(self, epic_id: str) -> EpicReport:
        epic = self._load(epic_id)
        return self._report_state(epic, EpicReport(epic.epic_id, epic.flow))

    def validate_config(self, tools: ToolPort) -> list[str]:
        """ValidateConfig: every problem found in the specs + runtime config (empty list = valid)."""
        problems: list[str] = []
        roles, skills, flows = self.catalog.roles(), self.catalog.skills(), self.catalog.flows()
        shared = self.catalog.shared_docs()
        if not flows:
            problems.append("no skill flow found")
        for flow in flows.values():
            for i, step in enumerate(flow.steps):
                where = f"flow {flow.name} step {i + 1}"
                if step.skill not in skills:
                    problems.append(f"{where}: skill {step.skill} has no skills/{step.skill}/SKILL.md")
                if step.role.value not in roles:
                    problems.append(f"{where}: role {step.role} has no agents/{step.role}.md")
                if step.role.value not in self.settings.policies:
                    problems.append(f"{where}: role {step.role} has no policy in config/runtime.yaml")
        for role_name, policy in self.settings.policies.items():
            if role_name not in roles:
                problems.append(f"policy for unknown role {role_name}")
            try:
                tools.specs(list(policy.allowed_tools))
            except ToolInputError as exc:
                problems.append(f"policy {role_name}: {exc}")
        for name in self.settings.always_shared:
            if name not in shared:
                problems.append(f"shared doc {name} not found in skills/_shared/")
        if self.settings.max_steps < 1 or self.settings.token_limit < 1 or self.settings.retry_limit < 1:
            problems.append("max_steps, token_limit and retry_limit must be positive")
        return problems

    # ---- orchestration ------------------------------------------------------------------
    def _advance(self, epic: Epic, report: EpicReport) -> EpicReport:
        flow = self._flow(epic.flow)
        while (ticket := epic.next_ticket(len(flow.steps))) is not None:
            result, outcome = self._run_step(epic, flow, ticket)
            report.outcomes.append(outcome)
            self._apply(epic, ticket, flow, result)
            self.epics.save(epic)
        return self._report_state(epic, report)

    def _run_step(self, epic: Epic, flow: SkillFlow, ticket: Ticket) -> tuple[RoleRunResult, StepOutcome]:
        index = ticket.step_index
        step = flow.step(index)
        if ticket.active_run is not None:
            result = self.execution.resume(ticket.active_run)
        else:
            run_id = f"{ticket.id}.{flow.name}.s{index}.r{ticket.run_count + 1}"
            ticket.start_run(run_id)
            self.epics.save(epic)
            result = self.execution.run_role(self._request(epic, flow, ticket, run_id))
        outcome = StepOutcome(
            ticket.id.value,
            index,
            step.skill,
            step.role.value,
            result.run_id,
            result.stop_reason.value,
            result.detail,
        )
        return result, outcome

    def _request(self, epic: Epic, flow: SkillFlow, ticket: Ticket, run_id: str) -> RoleRunRequest:
        step = flow.step(ticket.step_index)
        role = self.catalog.roles()[step.role.value]
        skill = self.catalog.skills()[step.skill]
        policy = self.settings.policies.get(step.role.value)
        tool_names = tuple(policy.allowed_tools) if policy else ()
        view = self.tickets.read(ticket.id)
        return RoleRunRequest(
            run_id=run_id,
            ticket_id=ticket.id.value,
            role=step.role.value,
            flow=flow.name,
            skill=step.skill,
            step_index=ticket.step_index,
            system=build_system(role, skill, self.catalog.shared_docs(), self.settings.always_shared),
            task=build_task(
                flow=flow,
                step_index=ticket.step_index,
                skill=skill,
                ticket=view,
                earlier=list(ticket.handoffs),
                dry_run=epic.dry_run,
            ),
            tool_names=tool_names,
            handoff_schema=HANDOFF_SCHEMA,
            max_steps=self.settings.max_steps,
            token_limit=self.settings.token_limit,
            dry_run=epic.dry_run,
        )

    def _apply(self, epic: Epic, ticket: Ticket, flow: SkillFlow, result: RoleRunResult) -> None:
        reason = result.stop_reason
        if reason is StopReason.GATE_PENDING:
            assert result.gate_id is not None
            ticket.open_gate(result.gate_id, f"persetujuan dibutuhkan di run {result.run_id}")
            return
        ticket.end_run()
        if reason is StopReason.COMPLETED and result.handoff is not None:
            step = flow.step(ticket.step_index)
            try:
                handoff = Handoff.from_mapping(
                    dict(result.handoff),
                    ticket_id=ticket.id,
                    from_role=RoleName(step.role.value),
                    step_index=ticket.step_index,
                )
            except InvalidHandoff as exc:
                self._failed(epic, ticket, f"handoff tidak valid: {exc}")
                return
            epic.record_handoff(handoff)
            if handoff.status.advances_flow:
                ticket.reset_attempts()
            else:
                self._maybe_escalate(epic, ticket, f"handoff {handoff.status}: {handoff.summary}")
            return
        self._failed(epic, ticket, f"run berhenti: {reason} {result.detail}".strip())

    def _failed(self, epic: Epic, ticket: Ticket, why: str) -> None:
        ticket.record_failed_attempt()
        self._maybe_escalate(epic, ticket, why)

    def _maybe_escalate(self, epic: Epic, ticket: Ticket, why: str) -> None:
        attempts = ticket.attempts.get(ticket.step_index, 0)
        if attempts >= self.settings.retry_limit:
            gate_id = f"{epic.epic_id}.{ticket.id}.s{ticket.step_index}.esc{ticket.run_count}"
            ticket.open_gate(gate_id, f"eskalasi setelah {attempts} percobaan: {why}")

    def _decide(self, gate_id: str, *, approved: bool, by: str, note: str) -> str:
        epic, ticket = self._find_gate(gate_id)
        if ticket.active_run is not None and gate_id.startswith(ticket.active_run + ".g"):
            self.execution.decide_gate(gate_id, approved=approved, by=by, note=note)
            ticket.close_gate(gate_id)
        else:  # escalation gate of the workflow
            check_gate_decision(
                gate_id=gate_id,
                kind="escalation",
                reason=ticket.gate_reasons.get(gate_id, "eskalasi"),
                requested_at=self.clock.now(),
                approved=approved,
                by=by,
                at=self.clock.now(),
            )
            ticket.close_gate(gate_id)
            if approved:
                ticket.reset_attempts()
            else:
                ticket.halt(f"eskalasi {gate_id} ditolak oleh {by}: {note or 'tanpa catatan'}")
        self.epics.save(epic)
        return epic.epic_id

    # ---- lookups ------------------------------------------------------------------------
    def _flow(self, name: str) -> SkillFlow:
        flows = self.catalog.flows()
        if name not in flows:
            raise WorkflowError(f"unknown flow {name}; known: {', '.join(sorted(flows))}")
        return flows[name]

    def _load(self, epic_id: str) -> Epic:
        if not self.epics.exists(epic_id):
            raise EpicNotFound(f"epic {epic_id} not found")
        return self.epics.load(epic_id)

    def _find_gate(self, gate_id: str) -> tuple[Epic, Ticket]:
        for epic_id in self.epics.epic_ids():
            epic = self.epics.load(epic_id)
            ticket = epic.ticket_with_gate(gate_id)
            if ticket is not None:
                return epic, ticket
        raise WorkflowError(f"gate {gate_id} is not pending")

    def _find_run(self, run_id: str) -> tuple[Epic, Ticket]:
        for epic_id in self.epics.epic_ids():
            epic = self.epics.load(epic_id)
            ticket = epic.ticket_with_run(run_id)
            if ticket is not None:
                return epic, ticket
        raise WorkflowError(f"run {run_id} is not active in any epic")

    def _report_state(self, epic: Epic, report: EpicReport) -> EpicReport:
        flow = self._flow(epic.flow)
        for ticket in epic.tickets.values():
            report.pending_gates.update(ticket.gate_reasons)
            if ticket.halted:
                report.halted[ticket.id.value] = ticket.halted
        report.complete = epic.is_complete(len(flow.steps))
        return report
