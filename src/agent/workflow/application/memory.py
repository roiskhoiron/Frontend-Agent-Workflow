"""In-memory adapters of the workflow ports (tests, evals, demos)."""

from __future__ import annotations

import copy
from collections.abc import Mapping

from agent.shared.identifiers import TicketId
from agent.workflow.application.ports import EpicNotFound, TicketNotFound, TicketView
from agent.workflow.domain.epic import Epic
from agent.workflow.domain.spec import Role, Skill, SkillFlow


class InMemoryEpicRepository:
    def __init__(self) -> None:
        self._epics: dict[str, Epic] = {}

    def save(self, epic: Epic) -> None:
        self._epics[epic.epic_id] = copy.deepcopy(epic)

    def load(self, epic_id: str) -> Epic:
        if epic_id not in self._epics:
            raise EpicNotFound(epic_id)
        return copy.deepcopy(self._epics[epic_id])

    def exists(self, epic_id: str) -> bool:
        return epic_id in self._epics

    def epic_ids(self) -> list[str]:
        return list(self._epics)


class InMemoryTicketPlatform:
    def __init__(self, tickets: Mapping[str, TicketView] | None = None) -> None:
        self.tickets = dict(tickets or {})
        self.comments: list[tuple[str, str]] = []
        self.status_changes: list[tuple[str, str]] = []

    def read(self, ticket_id: TicketId) -> TicketView:
        if ticket_id.value not in self.tickets:
            raise TicketNotFound(ticket_id.value)
        return self.tickets[ticket_id.value]

    def comment(self, ticket_id: TicketId, text: str) -> None:
        self.read(ticket_id)
        self.comments.append((ticket_id.value, text))

    def set_status(self, ticket_id: TicketId, status: str) -> None:
        self.read(ticket_id)
        self.status_changes.append((ticket_id.value, status))


class StaticCatalog:
    def __init__(
        self,
        roles: Mapping[str, Role],
        skills: Mapping[str, Skill],
        flows: Mapping[str, SkillFlow],
        shared: Mapping[str, str],
    ) -> None:
        self._roles, self._skills, self._flows, self._shared = roles, skills, flows, shared

    def roles(self) -> Mapping[str, Role]:
        return self._roles

    def skills(self) -> Mapping[str, Skill]:
        return self._skills

    def flows(self) -> Mapping[str, SkillFlow]:
        return self._flows

    def shared_docs(self) -> Mapping[str, str]:
        return self._shared
