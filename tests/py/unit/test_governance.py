import pytest

from agent.governance.domain.gate import Approval, Gate, GateAlreadyDecided, GateKind, GateStatus
from agent.governance.domain.policy import (
    PathScope,
    PermissionPolicy,
    ToolEffect,
    ToolRequest,
    Verdict,
    normalize_relative,
)
from tests.py.unit.conftest import at

POLICY = PermissionPolicy(
    role="coder",
    allowed_tools=frozenset({"read_file", "write_file", "run_command", "ticket_update"}),
    read_scope=PathScope((".",)),
    write_scope=PathScope(("src", ".agent/work")),
    command_allowlist=(("git", "status"), ("git", "diff")),
    write_requires_approval=False,
    approval_required_tools=frozenset({"ticket_update"}),
)


def req(tool: str, effect: ToolEffect, *paths: str, command: tuple[str, ...] = ()) -> ToolRequest:
    return ToolRequest(tool, effect, paths, command)


def test_deny_by_default() -> None:
    empty = PermissionPolicy(role="pdm")
    assert empty.decide(req("read_file", ToolEffect.READ, "README.md")).verdict is Verdict.DENY


def test_tool_not_listed_is_denied() -> None:
    assert POLICY.decide(req("list_dir", ToolEffect.READ, ".")).verdict is Verdict.DENY


@pytest.mark.parametrize("path", ["../secret", "/etc/passwd", "src/../../x", "a\\b", "", "a\x00b"])
def test_paths_outside_workspace_are_never_in_scope(path: str) -> None:
    assert not PathScope((".",)).contains(path)
    assert normalize_relative(path) is None


def test_scope_matches_whole_path_segments() -> None:
    scope = PathScope(("src",))
    assert scope.contains("src") and scope.contains("src/a/b.ts") and scope.contains("src/./x")
    assert not scope.contains("srcx/a.ts") and not scope.contains("docs/a.md")


def test_scope_root_must_be_inside_workspace() -> None:
    with pytest.raises(ValueError):
        PathScope(("../outside",))


def test_write_inside_scope_allowed_outside_denied() -> None:
    assert POLICY.decide(req("write_file", ToolEffect.WRITE, "src/app.ts")).verdict is Verdict.ALLOW
    decision = POLICY.decide(req("write_file", ToolEffect.WRITE, "src/a.ts", "docs/x.md"))
    assert decision.verdict is Verdict.DENY and "docs/x.md" in decision.reason


def test_write_without_path_is_denied() -> None:
    assert POLICY.decide(req("write_file", ToolEffect.WRITE)).verdict is Verdict.DENY


def test_write_requires_approval_when_configured() -> None:
    strict = PermissionPolicy(
        role="release", allowed_tools=frozenset({"write_file"}), write_scope=PathScope(("docs",))
    )
    assert strict.decide(req("write_file", ToolEffect.WRITE, "docs/a.md")).verdict is Verdict.NEEDS_APPROVAL


def test_ticket_update_needs_approval() -> None:
    assert POLICY.decide(req("ticket_update", ToolEffect.TICKET_WRITE)).verdict is Verdict.NEEDS_APPROVAL


def test_commands_only_from_allowlist_prefix() -> None:
    ok = POLICY.decide(req("run_command", ToolEffect.COMMAND, command=("git", "status", "--short")))
    assert ok.verdict is Verdict.ALLOW
    for command in (("git", "push", "upstream", "main"), ("git",), ("rm", "-rf", "."), ()):
        assert POLICY.decide(req("run_command", ToolEffect.COMMAND, command=command)).verdict is Verdict.DENY


def test_handoff_always_allowed() -> None:
    empty = PermissionPolicy(role="pdm")
    assert empty.decide(req("submit_handoff", ToolEffect.HANDOFF)).verdict is Verdict.ALLOW


def test_read_outside_read_scope_denied() -> None:
    policy = PermissionPolicy(
        role="qa", allowed_tools=frozenset({"read_file"}), read_scope=PathScope(("src",))
    )
    assert policy.decide(req("read_file", ToolEffect.READ, "src/a")).allowed
    assert not policy.decide(req("read_file", ToolEffect.READ, ".env")).allowed


def test_gate_is_decided_once() -> None:
    gate = Gate("g1", GateKind.TOOL_APPROVAL, "ticket_update", at(0))
    gate.decide(Approval(True, "rois", at(5), "ya"))
    assert gate.status is GateStatus.APPROVED and not gate.is_pending
    with pytest.raises(GateAlreadyDecided):
        gate.decide(Approval(False, "rois", at(6)))


def test_gate_rejection_and_time_order() -> None:
    gate = Gate("g2", GateKind.ESCALATION, "retry limit", at(10))
    with pytest.raises(ValueError):
        gate.decide(Approval(True, "rois", at(5)))
    gate.decide(Approval(False, "rois", at(11)))
    assert gate.status is GateStatus.REJECTED


def test_approval_names_who_decided() -> None:
    with pytest.raises(ValueError):
        Approval(True, " ", at(0))
