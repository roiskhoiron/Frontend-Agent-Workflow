import pytest

from agent.execution.domain.step import Step
from agent.execution.domain.values import (
    Briefing,
    PartialStep,
    RunId,
    StopReason,
    TokenBudget,
    TokenUsage,
    ToolCall,
    ToolResult,
)
from tests.py.unit.conftest import at


def test_token_budget_spends_and_exhausts() -> None:
    budget = TokenBudget(100).spend(TokenUsage(60, 30))
    assert (budget.used, budget.remaining, budget.exhausted) == (90, 10, False)
    assert budget.spend(TokenUsage(5, 5)).exhausted


def test_token_budget_is_immutable_value() -> None:
    budget = TokenBudget(10)
    budget.spend(TokenUsage(9, 0))
    assert budget.used == 0
    with pytest.raises(AttributeError):
        budget.used = 3  # type: ignore[misc]


@pytest.mark.parametrize(("limit", "used"), [(0, 0), (-1, 0), (10, -1)])
def test_token_budget_rejects_invalid(limit: int, used: int) -> None:
    with pytest.raises(ValueError):
        TokenBudget(limit, used)


def test_tool_call_input_cannot_be_mutated_through_accessor() -> None:
    call = ToolCall.of("c1", "write_file", {"path": "a.txt", "nested": {"x": 1}})
    data = call.input
    data["path"] = "../etc/passwd"
    data["nested"]["x"] = 2
    assert call.input == {"path": "a.txt", "nested": {"x": 1}}


def test_tool_call_requires_object_input() -> None:
    with pytest.raises(ValueError):
        ToolCall("c1", "x", "[1, 2]")


def test_run_id_format() -> None:
    assert str(RunId("WEB-1.validate-tiket.s0.a1")) == "WEB-1.validate-tiket.s0.a1"
    with pytest.raises(ValueError):
        RunId("../escape")


def test_gate_pending_is_the_only_non_terminal_stop_reason() -> None:
    assert [r for r in StopReason if not r.is_terminal] == [StopReason.GATE_PENDING]


def test_step_requires_one_result_per_call_in_order() -> None:
    calls = (ToolCall.of("a", "read_file", {}), ToolCall.of("b", "read_file", {}))
    with pytest.raises(ValueError):
        Step(1, "", calls, (ToolResult("b", ""), ToolResult("a", "")), TokenUsage(), at(0), at(1))
    step = Step(1, "", calls, (ToolResult("a", ""), ToolResult("b", "")), TokenUsage(), at(0), at(2))
    assert step.duration_ms == 2000 and not step.is_final


def test_step_cannot_end_before_it_starts() -> None:
    with pytest.raises(ValueError):
        Step(1, "", (), (), TokenUsage(), at(5), at(1))


def test_partial_step_answers_pending_call_in_order() -> None:
    calls = (ToolCall.of("a", "read_file", {}), ToolCall.of("b", "write_file", {}))
    partial = PartialStep("", calls, (ToolResult("a", "ok"),), TokenUsage(1, 1), at(0))
    assert partial.pending_call.call_id == "b"
    assert [r.call_id for r in partial.answer(ToolResult("b", "done"))] == ["a", "b"]
    with pytest.raises(ValueError):
        partial.answer(ToolResult("a", "again"))
    with pytest.raises(ValueError):
        PartialStep("", calls, (ToolResult("a", ""), ToolResult("b", "")), TokenUsage(), at(0))


def test_briefing_requires_text_and_object_schema() -> None:
    with pytest.raises(ValueError):
        Briefing(" ", "task", (), "{}")
    with pytest.raises(ValueError):
        Briefing("sys", "task", (), "[]")
