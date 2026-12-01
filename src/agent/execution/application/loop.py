"""The agent loop: model → tool_use → policy check → execute → tool_result → record event → repeat.

It stops with a StopReason: completed, max_steps, token_budget, gate_pending, policy_denied,
fatal_error. Every change goes to the Run aggregate and is appended to the run's event log at once,
so an interrupted loop resumes from the last stored event.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import jsonschema

from agent.execution.application.conversation import HANDOFF_TOOL, rebuild, trim, untrusted
from agent.execution.application.ports import (
    Message,
    ModelError,
    ModelPort,
    ModelRequest,
    RunRepository,
    TextBlock,
    ToolInputError,
    ToolPort,
    ToolSpec,
)
from agent.execution.domain.run import GateDecision, Run
from agent.execution.domain.step import Step
from agent.execution.domain.values import PartialStep, StopReason, TokenUsage, ToolCall, ToolResult
from agent.governance.application.authorizer import Authorizer
from agent.shared.clock import Clock


@dataclass(frozen=True, slots=True)
class LoopLimits:
    max_tokens_per_turn: int = 4096
    context_char_limit: int = 120_000
    max_denials: int = 3  # consecutive policy denials before the run stops with policy_denied


@dataclass(frozen=True, slots=True)
class LoopDeps:
    model: ModelPort
    tools: ToolPort
    authorizer: Authorizer
    runs: RunRepository
    clock: Clock
    limits: LoopLimits = LoopLimits()


class _NeedsGate(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _save(run: Run, deps: LoopDeps) -> None:
    assert run.id is not None
    deps.runs.append(run.id, run.pull_new_events())


def _handoff_spec(schema: dict[str, Any]) -> ToolSpec:
    return ToolSpec(
        HANDOFF_TOOL,
        "Serahkan hasil langkah ini (handoff) ke role berikutnya. Wajib dipanggil tepat sekali.",
        schema,
    )


class _Turn:
    """Processes the tool calls of one model turn against the policy."""

    def __init__(self, run: Run, deps: LoopDeps) -> None:
        self.run, self.deps = run, deps
        assert run.briefing is not None and run.role is not None
        self.role = run.role.value
        self.schema: dict[str, Any] = json.loads(run.briefing.handoff_schema_json)
        self.tool_names = frozenset(run.briefing.tool_names)
        self.denials = 0

    def answer(self, call: ToolCall, *, approved: bool = False) -> ToolResult:
        if call.name == HANDOFF_TOOL:
            return self._handoff(call)
        if call.name not in self.tool_names:
            self.denials += 1
            return ToolResult(
                call.call_id, f"DITOLAK: tool {call.name} tidak tersedia untuk langkah ini", True
            )
        try:
            request = self.deps.tools.describe(call)
        except ToolInputError as exc:
            return ToolResult(call.call_id, f"INPUT TIDAK VALID: {exc}", True)
        decision = self.deps.authorizer.authorize(self.role, request)
        if decision.verdict == "deny":
            self.denials += 1
            return ToolResult(call.call_id, f"DITOLAK oleh kebijakan: {decision.reason}", True)
        if decision.needs_approval and not approved:
            raise _NeedsGate(decision.reason)
        self.denials = 0
        result = self.deps.tools.execute(call, dry_run=self.run.dry_run)
        return ToolResult(
            result.call_id, untrusted(call.name, result.content), result.is_error, result.truncated
        )

    def _handoff(self, call: ToolCall) -> ToolResult:
        if self.run.handoff_json is not None:
            return ToolResult(call.call_id, "Handoff sudah diserahkan; tidak bisa dua kali.", True)
        try:
            jsonschema.validate(call.input, self.schema)
        except jsonschema.ValidationError as exc:
            return ToolResult(call.call_id, f"HANDOFF TIDAK VALID: {exc.message}", True)
        self.run.produce_handoff(call.input_json, at=self.deps.clock.now())
        _save(self.run, self.deps)
        return ToolResult(call.call_id, "Handoff diterima.")

    def process(
        self,
        text: str,
        calls: tuple[ToolCall, ...],
        done: tuple[ToolResult, ...],
        usage: TokenUsage,
        started: datetime,
        trimmed: int,
    ) -> tuple[ToolResult, ...] | None:
        """Answer the calls after ``done``. Returns all results, or None when a gate stopped the turn."""
        results = list(done)
        for call in calls[len(done) :]:
            try:
                results.append(self.answer(call))
            except _NeedsGate as gate:
                partial = PartialStep(text, calls, tuple(results), usage, started, trimmed)
                self.run.request_gate(
                    kind="tool_approval",
                    reason=f"{call.name}: {gate.reason}",
                    partial=partial,
                    at=self.deps.clock.now(),
                )
                _save(self.run, self.deps)
                return None
        return tuple(results)


def _finish_interrupted_step(run: Run, deps: LoopDeps, turn: _Turn) -> StopReason | None:
    resolved = run.take_resolved_gate()
    if resolved is None:
        return None
    gate, decision, by, note = resolved
    partial = gate.partial
    call = partial.pending_call
    if decision is GateDecision.APPROVED:
        first = turn.answer(call, approved=True)
    else:
        first = ToolResult(call.call_id, f"DITOLAK oleh manusia ({by}): {note or 'tanpa catatan'}", True)
    results = turn.process(
        partial.assistant_text,
        partial.tool_calls,
        partial.answer(first),
        partial.usage,
        partial.started_at,
        partial.context_trimmed,
    )
    if results is None:
        return StopReason.GATE_PENDING
    step = Step(
        run.next_step_index,
        partial.assistant_text,
        partial.tool_calls,
        results,
        partial.usage,
        partial.started_at,
        deps.clock.now(),
        partial.context_trimmed,
    )
    run.record_step(step, at=deps.clock.now())
    _save(run, deps)
    return None


def drive(run: Run, deps: LoopDeps) -> StopReason:
    """Run (or resume) the loop until a StopReason. The run must be RUNNING."""
    assert run.briefing is not None
    briefing = run.briefing
    turn = _Turn(run, deps)
    tools = (*deps.tools.specs(briefing.tool_names), _handoff_spec(turn.schema))
    opening = Message("user", (TextBlock(briefing.task),))

    stopped = _finish_interrupted_step(run, deps, turn)
    if stopped is not None:
        return stopped
    nudged = bool(run.steps and run.steps[-1].is_final)

    while True:
        if run.handoff_json is not None:
            run.complete(at=deps.clock.now())
            _save(run, deps)
            return StopReason.COMPLETED
        if turn.denials >= deps.limits.max_denials:
            return _fail(
                run, deps, StopReason.POLICY_DENIED, f"{turn.denials} permintaan berturut-turut ditolak"
            )
        limit = run.limit_reached()
        if limit is not None:
            return _fail(run, deps, limit, f"batas tercapai: {limit}")

        messages, trimmed = trim(rebuild(opening, run.steps), deps.limits.context_char_limit)
        request = ModelRequest(briefing.system, tuple(messages), tools, deps.limits.max_tokens_per_turn)
        started = deps.clock.now()
        try:
            response = deps.model.complete(request)
        except ModelError as exc:
            return _fail(run, deps, StopReason.FATAL_ERROR, f"model error: {exc}")

        if not response.tool_calls:
            step = Step(
                run.next_step_index, response.text, (), (), response.usage, started, deps.clock.now(), trimmed
            )
            run.record_step(step, at=deps.clock.now())
            _save(run, deps)
            if run.handoff_json is None:
                if nudged:
                    return _fail(run, deps, StopReason.FATAL_ERROR, "model berhenti tanpa handoff")
                nudged = True
            continue

        results = turn.process(response.text, response.tool_calls, (), response.usage, started, trimmed)
        if results is None:
            return StopReason.GATE_PENDING
        step = Step(
            run.next_step_index,
            response.text,
            response.tool_calls,
            results,
            response.usage,
            started,
            deps.clock.now(),
            trimmed,
        )
        run.record_step(step, at=deps.clock.now())
        _save(run, deps)


def _fail(run: Run, deps: LoopDeps, reason: StopReason, detail: str) -> StopReason:
    run.fail(reason, detail, at=deps.clock.now())
    _save(run, deps)
    return reason


__all__ = ["LoopDeps", "LoopLimits", "drive"]
