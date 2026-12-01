"""Test doubles for the application layer: in-memory tools with configurable effects."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from agent.execution.application.loop import LoopDeps, LoopLimits
from agent.execution.application.ports import ToolInputError, ToolSpec
from agent.execution.domain.values import ToolCall, ToolResult
from agent.governance.application.authorizer import AccessRequest, Authorizer, PolicyConfig
from agent.integration.infrastructure.fakes import InMemoryRunRepository, ScriptedModel, TickingClock

EFFECTS = {
    "read_file": "read",
    "write_file": "write",
    "run_command": "command",
    "ticket_read": "ticket_read",
    "ticket_update": "ticket_write",
}


class FakeTools:
    def __init__(self, outputs: dict[str, str] | None = None) -> None:
        self.outputs = outputs or {}
        self.executed: list[tuple[str, dict[str, Any], bool]] = []

    def specs(self, names: Sequence[str]) -> tuple[ToolSpec, ...]:
        for n in names:
            if n not in EFFECTS:
                raise ToolInputError(f"unknown tool {n}")
        return tuple(ToolSpec(n, n, {"type": "object"}) for n in names)

    def describe(self, call: ToolCall) -> AccessRequest:
        if call.name not in EFFECTS:
            raise ToolInputError(f"unknown tool {call.name}")
        data = call.input
        if "path" in data and not isinstance(data["path"], str):
            raise ToolInputError("path must be a string")
        paths = (data["path"],) if "path" in data else ()
        command = tuple(data.get("argv", ()))
        return AccessRequest(call.name, EFFECTS[call.name], paths, command)

    def execute(self, call: ToolCall, *, dry_run: bool) -> ToolResult:
        self.executed.append((call.name, call.input, dry_run))
        return ToolResult(call.call_id, self.outputs.get(call.name, f"{call.name} ok"))


VALIDATOR_POLICY = PolicyConfig(
    allowed_tools=("read_file", "write_file", "ticket_read", "ticket_update", "run_command"),
    read_paths=(".",),
    write_paths=(".agent/work",),
    command_allowlist=(("git", "status"),),
    write_requires_approval=False,
    approval_required_tools=("ticket_update",),
)


def make_deps(
    model: ScriptedModel, tools: FakeTools | None = None, limits: LoopLimits | None = None
) -> tuple[LoopDeps, FakeTools, InMemoryRunRepository]:
    tools = tools or FakeTools()
    repo = InMemoryRunRepository()
    deps = LoopDeps(
        model=model,
        tools=tools,
        authorizer=Authorizer({"validator": VALIDATOR_POLICY}),
        runs=repo,
        clock=TickingClock(),
        limits=limits or LoopLimits(),
    )
    return deps, tools, repo
