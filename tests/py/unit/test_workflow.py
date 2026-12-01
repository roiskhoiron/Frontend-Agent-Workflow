import pytest

from agent.shared.identifiers import RoleName, TicketId
from agent.workflow.domain.epic import Epic, TicketStatus, WorkflowInvariantViolated
from agent.workflow.domain.handoff import Handoff, HandoffStatus, InvalidHandoff
from agent.workflow.domain.spec import FlowStep, Role, Skill, SkillFlow

WEB1 = TicketId("WEB-1")
VALIDATOR = RoleName("validator")


def handoff(step: int, status: HandoffStatus = HandoffStatus.DONE, ticket: TicketId = WEB1) -> Handoff:
    return Handoff("temuan", ticket, VALIDATOR, step, status, "ringkas", outputs=("a.md",))


def flow() -> SkillFlow:
    return SkillFlow(
        "validate-tiket", "", (FlowStep("read-ticket", VALIDATOR), FlowStep("post-decision", VALIDATOR))
    )


def test_flow_needs_steps_and_bounds_are_checked() -> None:
    with pytest.raises(ValueError):
        SkillFlow("x", "", ())
    with pytest.raises(IndexError):
        flow().step(5)
    assert flow().roles == frozenset({VALIDATOR})


def test_role_and_skill_need_text() -> None:
    with pytest.raises(ValueError):
        Role(VALIDATOR, "", "body")
    with pytest.raises(ValueError):
        Skill("read-ticket", "d", " ")


def test_done_handoff_needs_outputs_and_summary() -> None:
    with pytest.raises(InvalidHandoff):
        Handoff("temuan", WEB1, VALIDATOR, 0, HandoffStatus.DONE, "x")
    with pytest.raises(InvalidHandoff):
        Handoff("temuan", WEB1, VALIDATOR, 0, HandoffStatus.SKIPPED, " ")
    assert Handoff("temuan", WEB1, VALIDATOR, 0, HandoffStatus.SKIPPED, "tidak berlaku").outputs == ()


def test_handoff_from_mapping_round_trip_and_rejects_unknown_fields() -> None:
    data = {"kind": "temuan", "status": "done", "summary": "s", "outputs": ["a.md"], "next_role": "spv"}
    h = Handoff.from_mapping(data, ticket_id=WEB1, from_role=VALIDATOR, step_index=0)
    assert h.next_role == RoleName("spv") and h.to_mapping()["outputs"] == ["a.md"]
    with pytest.raises(InvalidHandoff):
        Handoff.from_mapping({**data, "extra": 1}, ticket_id=WEB1, from_role=VALIDATOR, step_index=0)
    with pytest.raises(InvalidHandoff):
        Handoff.from_mapping({**data, "status": "selesai"}, ticket_id=WEB1, from_role=VALIDATOR, step_index=0)


def test_ticket_advances_only_on_done_or_skipped() -> None:
    epic = Epic("e1", "validate-tiket")
    ticket = epic.add_ticket(WEB1)
    epic.record_handoff(handoff(0, HandoffStatus.BLOCKED))
    assert ticket.step_index == 0 and ticket.attempts == {0: 1}
    epic.record_handoff(handoff(0, HandoffStatus.SKIPPED))
    epic.record_handoff(handoff(1))
    assert ticket.finished(2) and epic.is_complete(2)


def test_handoff_must_match_ticket_and_step() -> None:
    epic = Epic("e1", "validate-tiket")
    epic.add_ticket(WEB1)
    with pytest.raises(WorkflowInvariantViolated):
        epic.record_handoff(handoff(1))
    with pytest.raises(WorkflowInvariantViolated):
        epic.ticket(WEB1).record_handoff(handoff(0, ticket=TicketId("WEB-2")))


def test_ticket_cannot_be_done_while_gate_pending() -> None:
    epic = Epic("e1", "validate-tiket")
    ticket = epic.add_ticket(WEB1)
    ticket.open_gate("g1")
    with pytest.raises(WorkflowInvariantViolated):
        ticket.move_to(TicketStatus.DONE)
    with pytest.raises(WorkflowInvariantViolated):
        ticket.record_handoff(handoff(0))
    with pytest.raises(WorkflowInvariantViolated):
        ticket.open_gate("g1")
    ticket.close_gate("g1")
    ticket.move_to(TicketStatus.DONE)
    assert ticket.status is TicketStatus.DONE
    with pytest.raises(WorkflowInvariantViolated):
        ticket.close_gate("g1")


def test_epic_next_ticket_skips_blocked_and_finished() -> None:
    epic = Epic("e1", "validate-tiket")
    a, b = epic.add_ticket(WEB1), epic.add_ticket(TicketId("WEB-2"))
    a.open_gate("g1")
    assert epic.next_ticket(2) is b
    b.step_index = 2
    assert epic.next_ticket(2) is None and epic.blocked_tickets() == [a]
    with pytest.raises(WorkflowInvariantViolated):
        epic.add_ticket(WEB1)


def test_epic_requires_id_and_flow() -> None:
    with pytest.raises(WorkflowInvariantViolated):
        Epic("", "validate-tiket")


def test_attempts_counting_and_reset() -> None:
    epic = Epic("e1", "validate-tiket")
    ticket = epic.add_ticket(WEB1)
    assert ticket.record_failed_attempt() == 1 and ticket.record_failed_attempt() == 2
    ticket.reset_attempts()
    assert ticket.attempts == {}


def test_run_lifecycle_on_ticket() -> None:
    epic = Epic("e1", "validate-tiket")
    ticket = epic.add_ticket(WEB1)
    ticket.start_run("r1")
    assert (ticket.run_count, epic.ticket_with_run("r1")) == (1, ticket)
    with pytest.raises(WorkflowInvariantViolated):
        ticket.start_run("r2")
    ticket.end_run()
    ticket.start_run("r2")
    assert ticket.run_count == 2


def test_gate_reason_is_kept_while_open_and_found_by_id() -> None:
    epic = Epic("e1", "validate-tiket")
    ticket = epic.add_ticket(WEB1)
    ticket.open_gate("g1", "deploy production")
    assert ticket.gate_reasons == {"g1": "deploy production"} and epic.ticket_with_gate("g1") is ticket
    ticket.close_gate("g1")
    assert ticket.gate_reasons == {} and epic.ticket_with_gate("g1") is None


def test_halted_ticket_is_skipped_and_cannot_start_runs() -> None:
    epic = Epic("e1", "validate-tiket")
    ticket = epic.add_ticket(WEB1)
    ticket.open_gate("esc1")
    with pytest.raises(WorkflowInvariantViolated):
        ticket.halt("ditolak")
    ticket.close_gate("esc1")
    ticket.halt("ditolak")
    assert epic.next_ticket(2) is None
    with pytest.raises(WorkflowInvariantViolated):
        ticket.start_run("r9")
