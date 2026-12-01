import pytest

from agent.execution.domain.events import (
    GateApproved,
    GateRejected,
    GateRequested,
    HandoffProduced,
    RunCompleted,
    RunFailed,
    RunStarted,
    StepCompleted,
)
from agent.execution.domain.run import GateDecision, Run, RunInvariantViolated, RunStatus
from agent.execution.domain.step import Step
from agent.execution.domain.values import (
    Briefing,
    PartialStep,
    RunId,
    StopReason,
    TokenUsage,
    ToolCall,
    ToolResult,
)
from agent.shared.identifiers import RoleName, TicketId
from tests.py.unit.conftest import at

BRIEF = Briefing("sistem", "tugas", ("read_file",), '{"type": "object"}')


def new_run(max_steps: int = 3, token_limit: int = 1000) -> Run:
    return Run.start(
        run_id=RunId("r1"),
        ticket_id=TicketId("WEB-1"),
        role=RoleName("validator"),
        flow="validate-tiket",
        skill="read-ticket",
        step_index=2,
        max_steps=max_steps,
        token_limit=token_limit,
        dry_run=True,
        briefing=BRIEF,
        at=at(0),
    )


def step(index: int, tokens: int = 10, calls: tuple[ToolCall, ...] = ()) -> Step:
    results = tuple(ToolResult(c.call_id, "ok") for c in calls)
    return Step(index, "text", calls, results, TokenUsage(tokens, 0), at(index), at(index + 1))


def partial() -> PartialStep:
    calls = (ToolCall.of("a", "read_file", {"path": "x"}), ToolCall.of("b", "ticket_update", {}))
    return PartialStep("", calls, (ToolResult("a", "isi"),), TokenUsage(5, 5), at(1))


def test_start_raises_run_started() -> None:
    run = new_run()
    events = run.pull_new_events()
    assert [type(e) for e in events] == [RunStarted]
    assert run.status is RunStatus.RUNNING and run.next_step_index == 1
    assert run.pull_new_events() == []


def test_steps_must_be_consecutive() -> None:
    run = new_run()
    with pytest.raises(RunInvariantViolated):
        run.record_step(step(2), at=at(2))
    run.record_step(step(1), at=at(2))
    assert len(run.steps) == 1


def test_cannot_add_step_after_completed() -> None:
    run = new_run()
    run.record_step(step(1), at=at(1))
    run.produce_handoff('{"kind":"x"}', at=at(2))
    run.complete(at=at(3))
    with pytest.raises(RunInvariantViolated):
        run.record_step(step(2), at=at(4))


def test_cannot_add_step_after_failed() -> None:
    run = new_run()
    run.fail(StopReason.FATAL_ERROR, "boom", at=at(1))
    with pytest.raises(RunInvariantViolated):
        run.record_step(step(1), at=at(2))
    with pytest.raises(RunInvariantViolated):
        run.fail(StopReason.FATAL_ERROR, "again", at=at(3))


def test_max_steps_is_enforced() -> None:
    run = new_run(max_steps=1)
    run.record_step(step(1), at=at(1))
    assert run.limit_reached() is StopReason.MAX_STEPS
    with pytest.raises(RunInvariantViolated):
        run.record_step(step(2), at=at(2))


def test_token_budget_is_tracked_from_steps() -> None:
    run = new_run(token_limit=15)
    run.record_step(step(1, tokens=20), at=at(1))
    assert run.limit_reached() is StopReason.TOKEN_BUDGET


def test_complete_requires_a_handoff_and_handoff_is_unique() -> None:
    run = new_run()
    with pytest.raises(RunInvariantViolated):
        run.complete(at=at(1))
    run.produce_handoff("{}", at=at(1))
    with pytest.raises(RunInvariantViolated):
        run.produce_handoff("{}", at=at(2))
    run.complete(at=at(3))
    assert (run.status, run.stop_reason) == (RunStatus.COMPLETED, StopReason.COMPLETED)


def test_fail_rejects_non_failure_reasons() -> None:
    run = new_run()
    for reason in (StopReason.COMPLETED, StopReason.GATE_PENDING):
        with pytest.raises(RunInvariantViolated):
            run.fail(reason, "x", at=at(1))


def test_gate_pauses_run_and_blocks_steps() -> None:
    run = new_run()
    gate_id = run.request_gate(kind="tool_approval", reason="ticket_update", partial=partial(), at=at(2))
    assert gate_id == "r1.g1"
    assert (run.status, run.stop_reason) == (RunStatus.AWAITING_GATE, StopReason.GATE_PENDING)
    with pytest.raises(RunInvariantViolated):
        run.record_step(step(1), at=at(3))
    with pytest.raises(RunInvariantViolated):
        run.request_gate(kind="tool_approval", reason="again", partial=partial(), at=at(3))


def test_approval_must_target_the_pending_gate() -> None:
    run = new_run()
    with pytest.raises(RunInvariantViolated):
        run.approve_gate("r1.g1", by="rois", at=at(1))
    run.request_gate(kind="tool_approval", reason="x", partial=partial(), at=at(2))
    with pytest.raises(RunInvariantViolated):
        run.approve_gate("r1.g9", by="rois", at=at(3))
    run.approve_gate("r1.g1", by="rois", note="ya", at=at(3))
    resolved = run.take_resolved_gate()
    assert resolved is not None and resolved[1] is GateDecision.APPROVED
    assert resolved[0].pending_call.name == "ticket_update"
    assert run.status is RunStatus.RUNNING
    with pytest.raises(RunInvariantViolated):
        run.reject_gate("r1.g1", by="rois", at=at(4))


def test_rejection_resumes_run_with_rejected_decision() -> None:
    run = new_run()
    run.request_gate(kind="tool_approval", reason="x", partial=partial(), at=at(2))
    run.reject_gate("r1.g1", by="rois", at=at(3))
    resolved = run.take_resolved_gate()
    assert resolved is not None and resolved[1] is GateDecision.REJECTED


def test_recording_the_step_clears_the_resolved_gate() -> None:
    run = new_run()
    run.request_gate(kind="tool_approval", reason="x", partial=partial(), at=at(2))
    run.approve_gate("r1.g1", by="rois", at=at(3))
    run.record_step(step(1), at=at(4))
    assert run.take_resolved_gate() is None


def test_replay_rebuilds_the_same_state() -> None:
    run = new_run()
    run.record_step(step(1, tokens=7), at=at(1))
    run.request_gate(kind="tool_approval", reason="x", partial=partial(), at=at(2))
    run.approve_gate("r1.g1", by="rois", at=at(3))
    run.record_step(step(2, tokens=3), at=at(4))
    run.produce_handoff('{"kind":"temuan"}', at=at(5))
    run.complete(at=at(6))
    log = list(run.events)
    assert [type(e) for e in log] == [
        RunStarted,
        StepCompleted,
        GateRequested,
        GateApproved,
        StepCompleted,
        HandoffProduced,
        RunCompleted,
    ]
    copy = Run.replay(log)
    assert copy.status is RunStatus.COMPLETED
    assert copy.budget is not None and copy.budget.used == 10
    assert [s.index for s in copy.steps] == [1, 2]
    assert copy.handoff_json == '{"kind":"temuan"}'
    assert copy.gate_count == 1 and copy.pull_new_events() == []
    assert copy.briefing == BRIEF


def test_replay_of_a_paused_run_keeps_the_pending_gate() -> None:
    run = new_run()
    run.request_gate(kind="tool_approval", reason="x", partial=partial(), at=at(2))
    copy = Run.replay(list(run.events))
    assert copy.pending_gate is not None and copy.pending_gate.gate_id == "r1.g1"


def test_replay_of_failed_and_rejected_runs() -> None:
    run = new_run()
    run.request_gate(kind="tool_approval", reason="x", partial=partial(), at=at(2))
    run.reject_gate("r1.g1", by="rois", at=at(3))
    run.fail(StopReason.POLICY_DENIED, "denied", at=at(4))
    copy = Run.replay(list(run.events))
    assert isinstance(copy.events[-1], RunFailed) and isinstance(copy.events[-2], GateRejected)
    assert (copy.status, copy.stop_reason, copy.failure_detail) == (
        RunStatus.FAILED,
        StopReason.POLICY_DENIED,
        "denied",
    )


def test_replay_requires_run_started_first() -> None:
    with pytest.raises(RunInvariantViolated):
        Run.replay([])


@pytest.mark.parametrize(("max_steps", "limit"), [(0, 10), (1, 0)])
def test_start_validates_limits(max_steps: int, limit: int) -> None:
    with pytest.raises((RunInvariantViolated, ValueError)):
        new_run(max_steps=max_steps, token_limit=limit)
