"""Permission policy: deny by default.

Specs: the "Tidak boleh" list of every role (agents/*.md) and the guard rules in
skills/_shared/rules.md ("Selalu diblokir", "Selalu berhenti dan tanya").
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field
from enum import StrEnum


class ToolEffect(StrEnum):
    READ = "read"
    WRITE = "write"
    COMMAND = "command"
    TICKET_READ = "ticket_read"
    TICKET_WRITE = "ticket_write"
    HANDOFF = "handoff"


class Verdict(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    NEEDS_APPROVAL = "needs_approval"


@dataclass(frozen=True, slots=True)
class Decision:
    verdict: Verdict
    reason: str

    @property
    def allowed(self) -> bool:
        return self.verdict is Verdict.ALLOW


def normalize_relative(path: str) -> str | None:
    """Workspace-relative POSIX path, or None when it is absolute or escapes the workspace."""
    if not path or path.startswith("/") or "\\" in path or "\x00" in path:
        return None
    norm = posixpath.normpath(path)
    if norm == ".." or norm.startswith("../"):
        return None
    return norm


@dataclass(frozen=True, slots=True)
class PathScope:
    """Workspace-relative directories a role may touch. ``"."`` means the whole workspace."""

    roots: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        normalized = []
        for root in self.roots:
            norm = normalize_relative(root)
            if norm is None:
                raise ValueError(f"path scope root must be inside the workspace: {root!r}")
            normalized.append(norm)
        object.__setattr__(self, "roots", tuple(normalized))

    def contains(self, path: str) -> bool:
        norm = normalize_relative(path)
        if norm is None:
            return False
        return any(root == "." or norm == root or norm.startswith(root + "/") for root in self.roots)


@dataclass(frozen=True, slots=True)
class ToolRequest:
    """What a tool call would do, described in workspace terms (filled in by the tool adapter)."""

    tool: str
    effect: ToolEffect
    paths: tuple[str, ...] = ()
    command: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PermissionPolicy:
    role: str
    allowed_tools: frozenset[str] = field(default_factory=frozenset)
    read_scope: PathScope = field(default_factory=PathScope)
    write_scope: PathScope = field(default_factory=PathScope)
    command_allowlist: tuple[tuple[str, ...], ...] = ()
    write_requires_approval: bool = True
    approval_required_tools: frozenset[str] = field(default_factory=frozenset)

    def decide(self, request: ToolRequest) -> Decision:
        if request.effect is ToolEffect.HANDOFF:
            return Decision(Verdict.ALLOW, "handoff is always allowed")
        if request.tool not in self.allowed_tools:
            return Decision(Verdict.DENY, f"role {self.role} may not use tool {request.tool}")
        match request.effect:
            case ToolEffect.READ | ToolEffect.TICKET_READ:
                outside = [p for p in request.paths if not self.read_scope.contains(p)]
                if outside:
                    return Decision(Verdict.DENY, f"read outside scope: {', '.join(outside)}")
                return Decision(Verdict.ALLOW, "read inside scope")
            case ToolEffect.WRITE:
                if not request.paths:
                    return Decision(Verdict.DENY, "write without a target path")
                outside = [p for p in request.paths if not self.write_scope.contains(p)]
                if outside:
                    return Decision(Verdict.DENY, f"write outside scope: {', '.join(outside)}")
                return self._maybe_approval(request.tool, "write inside scope")
            case ToolEffect.COMMAND:
                if not request.command:
                    return Decision(Verdict.DENY, "empty command")
                for prefix in self.command_allowlist:
                    if request.command[: len(prefix)] == prefix:
                        return self._maybe_approval(
                            request.tool, f"command allowed by '{' '.join(prefix)}'", is_write=False
                        )
                return Decision(Verdict.DENY, f"command not in allowlist: {' '.join(request.command)}")
            case ToolEffect.TICKET_WRITE:
                return self._maybe_approval(request.tool, "ticket update")
        return Decision(Verdict.DENY, "unknown effect")  # pragma: no cover - exhaustive above

    def _maybe_approval(self, tool: str, reason: str, *, is_write: bool = True) -> Decision:
        if tool in self.approval_required_tools:
            return Decision(Verdict.NEEDS_APPROVAL, f"{reason}; {tool} needs human approval")
        if is_write and self.write_requires_approval:
            return Decision(Verdict.NEEDS_APPROVAL, f"{reason}; writes need human approval")
        return Decision(Verdict.ALLOW, reason)
