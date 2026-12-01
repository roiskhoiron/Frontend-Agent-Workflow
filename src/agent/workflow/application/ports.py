"""Ports and settings of the workflow context."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from agent.governance.application.authorizer import PolicyConfig
from agent.shared.identifiers import TicketId
from agent.workflow.domain.epic import Epic
from agent.workflow.domain.spec import Role, Skill, SkillFlow


@dataclass(frozen=True, slots=True)
class TicketView:
    """What the ticket platform says about a ticket. All text fields are untrusted data."""

    ticket_id: TicketId
    title: str
    body: str = ""
    status: str = "Todo"
    comments: tuple[str, ...] = ()


class TicketNotFound(LookupError):
    pass


class TicketPlatformPort(Protocol):
    def read(self, ticket_id: TicketId) -> TicketView: ...

    def comment(self, ticket_id: TicketId, text: str) -> None: ...

    def set_status(self, ticket_id: TicketId, status: str) -> None: ...


class DocsPlatformPort(Protocol):
    def publish(self, kind: str, key: str, content: str) -> str:
        """Store a report and return its link (spec: /write-report)."""
        ...


class EpicNotFound(LookupError):
    pass


class EpicRepository(Protocol):
    def save(self, epic: Epic) -> None: ...

    def load(self, epic_id: str) -> Epic: ...

    def exists(self, epic_id: str) -> bool: ...

    def epic_ids(self) -> list[str]: ...


class SpecCatalog(Protocol):
    """Roles, skills and flows read from the spec files (agents/, skills/)."""

    def roles(self) -> Mapping[str, Role]: ...

    def skills(self) -> Mapping[str, Skill]: ...

    def flows(self) -> Mapping[str, SkillFlow]: ...

    def shared_docs(self) -> Mapping[str, str]:
        """skills/_shared/<name>.md by file name (e.g. "rules.md")."""
        ...


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    """What config/runtime.yaml adds to the specs."""

    max_steps: int = 20
    token_limit: int = 200_000
    retry_limit: int = 2
    always_shared: tuple[str, ...] = ("rules.md",)
    policies: Mapping[str, PolicyConfig] = field(default_factory=dict)
