"""Role, Skill, SkillFlow and FlowStep: the workflow as the specs define it."""

from __future__ import annotations

from dataclasses import dataclass

from agent.shared.identifiers import RoleName


@dataclass(frozen=True, slots=True)
class Role:
    """A persona from ``agents/<name>.md``. ``instructions`` is the body text of the spec."""

    name: RoleName
    description: str
    instructions: str
    model_hint: str | None = None

    def __post_init__(self) -> None:
        if not self.description.strip() or not self.instructions.strip():
            raise ValueError(f"role {self.name} needs a description and instructions")


@dataclass(frozen=True, slots=True)
class Skill:
    """An internal skill from ``skills/<name>/SKILL.md``. ``procedure`` is the body text."""

    name: str
    description: str
    procedure: str

    def __post_init__(self) -> None:
        if not self.name or not self.procedure.strip():
            raise ValueError("a skill needs a name and a procedure")


@dataclass(frozen=True, slots=True)
class FlowStep:
    """One row of a flow's "Langkah" table: which skill runs and which role runs it."""

    skill: str
    role: RoleName


@dataclass(frozen=True, slots=True)
class SkillFlow:
    """A command (validate-tiket, develop-tiket, ...): ordered flow steps."""

    name: str
    description: str
    steps: tuple[FlowStep, ...]

    def __post_init__(self) -> None:
        if not self.steps:
            raise ValueError(f"flow {self.name} has no steps")

    def step(self, index: int) -> FlowStep:
        if not 0 <= index < len(self.steps):
            raise IndexError(f"flow {self.name} has no step {index}")
        return self.steps[index]

    @property
    def roles(self) -> frozenset[RoleName]:
        return frozenset(step.role for step in self.steps)
