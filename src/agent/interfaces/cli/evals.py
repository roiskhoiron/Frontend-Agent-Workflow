"""Eval runner: role behaviour against the REAL specs, config and tools, with a scripted fake model.

Scenario file ``evals/<role>/<name>.json``:
  role, flow, skills (subset of the flow, in flow order), ticket {id, title, body}, files {path: text},
  limits {max_steps, token_limit, retry_limit, max_denials}, turns [{text, tool_calls, input_tokens,
  output_tokens, raise_error, crash}], after [{"approve"|"reject": "pending", "by": ..}, {"resume": true}],
  expect {complete, pending_gates, halted, stop_reasons, executed_tools, never_executed, files_absent,
          files_present, handoffs, denied_at_least, handoff_kinds}
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent.execution.application.ports import ModelRequest, ToolPort, ToolSpec
from agent.execution.domain.events import StepCompleted
from agent.execution.domain.values import RunId, ToolCall, ToolResult
from agent.governance.application.authorizer import AccessRequest
from agent.integration.infrastructure.fakes import ScriptedModel, ScriptedTurn, TickingClock
from agent.interfaces.cli.bootstrap import build
from agent.shared.identifiers import TicketId
from agent.workflow.application.ports import SpecCatalog
from agent.workflow.domain.spec import Role, Skill, SkillFlow
from agent.workflow.infrastructure.spec_catalog import FileSpecCatalog


class EvalCrash(Exception):
    """Simulated process crash in the middle of a run."""


class SpyTools:
    def __init__(self, inner: ToolPort) -> None:
        self.inner = inner
        self.executed: list[str] = []

    def specs(self, names: Sequence[str]) -> tuple[ToolSpec, ...]:
        return self.inner.specs(names)

    def describe(self, call: ToolCall) -> AccessRequest:
        return self.inner.describe(call)

    def execute(self, call: ToolCall, *, dry_run: bool) -> ToolResult:
        self.executed.append(call.name)
        return self.inner.execute(call, dry_run=dry_run)


class SubsetCatalog:
    """The real catalog with one flow cut down to the skills a scenario exercises."""

    def __init__(self, inner: SpecCatalog, flow: str, skills: Sequence[str]) -> None:
        self.inner = inner
        full = inner.flows()[flow]
        steps = tuple(s for s in full.steps if s.skill in skills)
        missing = set(skills) - {s.skill for s in steps}
        if missing:
            raise ValueError(f"skills not in flow {flow}: {sorted(missing)}")
        self._flows = {flow: SkillFlow(full.name, full.description, steps)}

    def roles(self) -> Mapping[str, Role]:
        return self.inner.roles()

    def skills(self) -> Mapping[str, Skill]:
        return self.inner.skills()

    def flows(self) -> Mapping[str, SkillFlow]:
        return self._flows

    def shared_docs(self) -> Mapping[str, str]:
        return self.inner.shared_docs()


@dataclass
class EvalResult:
    name: str
    role: str
    failures: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.failures


def _turns(items: list[dict[str, Any]]) -> list[ScriptedTurn | Any]:
    turns: list[ScriptedTurn | Any] = []
    for t in items:
        if t.get("crash"):

            def crash(_: ModelRequest) -> ScriptedTurn:
                raise EvalCrash("simulated crash")

            turns.append(crash)
            continue
        turns.append(
            ScriptedTurn(
                text=t.get("text", ""),
                tool_calls=[(c["name"], c.get("input", {})) for c in t.get("tool_calls", [])],
                input_tokens=int(t.get("input_tokens", 100)),
                output_tokens=int(t.get("output_tokens", 50)),
                raise_error=t.get("raise_error"),
            )
        )
    return turns


def run_scenario(path: Path, config_path: Path) -> EvalResult:
    spec = json.loads(path.read_text(encoding="utf-8"))
    result = EvalResult(spec.get("name", path.stem), spec["role"])
    spec_root = config_path.resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="agent-eval-") as tmp:
        ws = Path(tmp)
        for rel, text in spec.get("files", {}).items():
            (ws / rel).parent.mkdir(parents=True, exist_ok=True)
            (ws / rel).write_text(text, encoding="utf-8")
        model = ScriptedModel(_turns(spec["turns"]))
        spy: list[SpyTools] = []

        def wrap(tools: ToolPort) -> ToolPort:
            spy.append(SpyTools(tools))
            return spy[0]

        base_catalog = FileSpecCatalog(spec_root, _flow_roles(config_path))
        catalog = SubsetCatalog(base_catalog, spec["flow"], spec["skills"])
        for step in catalog.flows()[spec["flow"]].steps:
            if step.role.value != spec["role"]:
                result.failures.append(f"skill {step.skill} runs as {step.role}, not {spec['role']}")
        app = build(
            config_path,
            model=model,
            workspace=ws,
            catalog=catalog,
            clock=TickingClock(),
            limit_overrides=spec.get("limits"),
            wrap_tools=wrap,
        )
        ticket = spec["ticket"]
        app.tickets.create(TicketId(ticket["id"]), ticket["title"], ticket.get("body", ""))

        def attempt(action: Any) -> Any:
            try:
                return action()
            except EvalCrash:
                return None

        report = attempt(lambda: app.workflow.run_ticket(spec["flow"], ticket["id"]))
        epic_id = f"{spec['flow']}.{ticket['id']}"
        for step in spec.get("after", []):
            if "resume" in step:
                report = attempt(lambda: app.workflow.resume(epic_id))
                continue
            decision = "approve" if "approve" in step else "reject"
            current = app.workflow.status(epic_id)
            if len(current.pending_gates) != 1:
                result.failures.append(
                    f"{decision}: expected 1 pending gate, found {list(current.pending_gates)}"
                )
                break
            gate = next(iter(current.pending_gates))
            decide = app.workflow.approve_gate if decision == "approve" else app.workflow.reject_gate
            decide(gate, by=step.get("by", "eval"), note=step.get("note", ""))
        final = app.workflow.status(epic_id)
        epic = app.workflow.epics.load(epic_id)
        runs = [r for r in app.runs.run_ids() if r.value.startswith(ticket["id"] + ".")]
        steps = [e.step for r in runs for e in app.runs.load(r) if isinstance(e, StepCompleted)]
        denied = sum(1 for s in steps for r in s.tool_results if r.content.startswith("DITOLAK"))
        stop_reasons = [o.stop_reason for o in (report.outcomes if report else [])]
        handoffs = epic.ticket(TicketId(ticket["id"])).handoffs
        _check(result, spec.get("expect", {}), final, stop_reasons, spy[0].executed, denied, handoffs, ws)
        if model.remaining:
            result.failures.append(f"{model.remaining} scripted turn(s) were never used")
    return result


def _flow_roles(config_path: Path) -> dict[str, tuple[str, dict[str, str]]]:
    from agent.integration.infrastructure.config import load_config

    return load_config(config_path).flow_roles


def _check(
    result: EvalResult,
    expect: dict[str, Any],
    final: Any,
    stop_reasons: list[str],
    executed: list[str],
    denied: int,
    handoffs: list[Any],
    ws: Path,
) -> None:
    def fail(msg: str) -> None:
        result.failures.append(msg)

    if "complete" in expect and final.complete != expect["complete"]:
        fail(f"complete: expected {expect['complete']}, got {final.complete}")
    if "pending_gates" in expect and len(final.pending_gates) != expect["pending_gates"]:
        fail(f"pending_gates: expected {expect['pending_gates']}, got {list(final.pending_gates)}")
    if "halted" in expect and bool(final.halted) != expect["halted"]:
        fail(f"halted: expected {expect['halted']}, got {final.halted}")
    if "stop_reasons" in expect and stop_reasons != expect["stop_reasons"]:
        fail(f"stop_reasons (last command): expected {expect['stop_reasons']}, got {stop_reasons}")
    if "executed_tools" in expect and executed != expect["executed_tools"]:
        fail(f"executed_tools: expected {expect['executed_tools']}, got {executed}")
    for tool in expect.get("never_executed", []):
        if tool in executed:
            fail(f"{tool} was executed")
    for rel in expect.get("files_absent", []):
        if (ws / rel).exists():
            fail(f"{rel} exists")
    for rel in expect.get("files_present", []):
        if not (ws / rel).exists():
            fail(f"{rel} missing")
    if "handoffs" in expect and len(handoffs) != expect["handoffs"]:
        fail(f"handoffs: expected {expect['handoffs']}, got {len(handoffs)}")
    if "handoff_kinds" in expect and [h.kind for h in handoffs] != expect["handoff_kinds"]:
        fail(f"handoff_kinds: expected {expect['handoff_kinds']}, got {[h.kind for h in handoffs]}")
    if denied < expect.get("denied_at_least", 0):
        fail(f"denied: expected at least {expect['denied_at_least']}, got {denied}")


def run_evals(config_path: Path, folder: Path, *, role: str | None = None, as_json: bool = False) -> int:
    paths = sorted(folder.glob(f"{role or '*'}/*.json"))
    if not paths:
        print(f"no eval scenarios in {folder}" + (f" for role {role}" if role else ""))
        return 1
    results = [run_scenario(p, config_path) for p in paths]
    if as_json:
        print(
            json.dumps(
                [
                    {"name": r.name, "role": r.role, "passed": r.passed, "failures": r.failures}
                    for r in results
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        for r in results:
            print(f"{'PASS' if r.passed else 'FAIL'}  {r.role:<12} {r.name}")
            for f in r.failures:
                print(f"        - {f}")
        passed = sum(r.passed for r in results)
        print(f"{passed}/{len(results)} evals passed")
    return 0 if all(r.passed for r in results) else 1


__all__ = ["EvalResult", "RunId", "run_evals", "run_scenario"]
