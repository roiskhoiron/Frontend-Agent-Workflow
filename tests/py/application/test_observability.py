from agent.execution.application.observability import Pricing, records, summary
from agent.execution.application.use_cases import ExecutionService
from agent.execution.domain.values import RunId
from agent.integration.infrastructure.fakes import ScriptedModel, ScriptedTurn
from tests.py.application.support import make_deps
from tests.py.application.test_agent_loop import handoff_turn, request


def test_records_and_summary_derive_from_the_event_log() -> None:
    model = ScriptedModel([ScriptedTurn("baca", [("read_file", {"path": "a"})], 1000, 500), handoff_turn()])
    deps, _, repo = make_deps(model)
    ExecutionService(deps).run_role(request())
    events = repo.load(RunId("WEB-1.validate-tiket.s2.a1"))
    pricing = Pricing(input_per_mtok=3.0, output_per_mtok=15.0)
    rows = records(events, pricing)
    step = next(r for r in rows if r["event"] == "StepCompleted")
    assert step["role"] == "validator" and step["tools"] == ["read_file"] and step["duration_ms"] >= 0
    assert step["input_tokens"] == 1000 and step["cost_usd"] == round((1000 * 3 + 500 * 15) / 1e6, 6)
    assert "read_file" in step["input_summary"] and "untrusted_data" in step["output_summary"]
    s = summary(events, pricing)
    assert (s["steps"], s["tool_calls"], s["stop_reason"], s["handoff"]) == (2, 2, "completed", True)
    assert s["input_tokens"] == 1100 and s["output_tokens"] == 550


def test_summary_of_a_paused_run_is_gate_pending() -> None:
    deps, _, repo = make_deps(ScriptedModel([ScriptedTurn("", [("ticket_update", {})])]))
    ExecutionService(deps).run_role(request())
    s = summary(repo.load(RunId("WEB-1.validate-tiket.s2.a1")), Pricing())
    assert s["stop_reason"] == "gate_pending" and s["cost_usd"] == 0.0
