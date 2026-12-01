"""Governance application service: answers "may this role do this?" for other contexts.

Other contexts send plain DTOs; the domain PermissionPolicy stays inside governance.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from agent.governance.domain.gate import Approval, Gate, GateKind
from agent.governance.domain.policy import PathScope, PermissionPolicy, ToolEffect, ToolRequest


@dataclass(frozen=True, slots=True)
class PolicyConfig:
    """Per-role policy as written in config/runtime.yaml (plain data)."""

    allowed_tools: Sequence[str] = ()
    read_paths: Sequence[str] = ()
    write_paths: Sequence[str] = ()
    command_allowlist: Sequence[Sequence[str]] = ()
    write_requires_approval: bool = True
    approval_required_tools: Sequence[str] = field(default_factory=lambda: ("ticket_update",))


@dataclass(frozen=True, slots=True)
class AccessRequest:
    tool: str
    effect: str  # one of ToolEffect values
    paths: tuple[str, ...] = ()
    command: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AccessDecision:
    verdict: str  # "allow" | "deny" | "needs_approval"
    reason: str

    @property
    def allowed(self) -> bool:
        return self.verdict == "allow"

    @property
    def needs_approval(self) -> bool:
        return self.verdict == "needs_approval"


def build_policy(role: str, config: PolicyConfig) -> PermissionPolicy:
    return PermissionPolicy(
        role=role,
        allowed_tools=frozenset(config.allowed_tools),
        read_scope=PathScope(tuple(config.read_paths)),
        write_scope=PathScope(tuple(config.write_paths)),
        command_allowlist=tuple(tuple(c) for c in config.command_allowlist),
        write_requires_approval=config.write_requires_approval,
        approval_required_tools=frozenset(config.approval_required_tools),
    )


class Authorizer:
    """Deny by default: a role without a policy may do nothing except hand off."""

    def __init__(self, policies: Mapping[str, PolicyConfig]) -> None:
        self._policies = {role: build_policy(role, cfg) for role, cfg in policies.items()}

    def authorize(self, role: str, request: AccessRequest) -> AccessDecision:
        try:
            effect = ToolEffect(request.effect)
        except ValueError:
            return AccessDecision("deny", f"unknown tool effect {request.effect!r}")
        policy = self._policies.get(role, PermissionPolicy(role=role))
        decision = policy.decide(ToolRequest(request.tool, effect, request.paths, request.command))
        return AccessDecision(decision.verdict.value, decision.reason)


def check_gate_decision(
    *, gate_id: str, kind: str, reason: str, requested_at: datetime, approved: bool, by: str, at: datetime
) -> None:
    """Apply the Gate invariants (pending, decided by someone, not before it was requested).

    Raises the governance errors; callers record the decision in their own log only if this passes.
    """
    gate = Gate(gate_id, GateKind(kind), reason, requested_at)
    gate.decide(Approval(approved, by, at))
