"""Ports of the execution context and the message types the agent loop speaks.

Provider SDK types never appear here; adapters translate to and from these dataclasses.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from agent.execution.domain.events import RunEvent
from agent.execution.domain.values import RunId, TokenUsage, ToolCall, ToolResult
from agent.governance.application.authorizer import AccessRequest


@dataclass(frozen=True, slots=True)
class TextBlock:
    text: str


@dataclass(frozen=True, slots=True)
class ToolUseBlock:
    call: ToolCall


@dataclass(frozen=True, slots=True)
class ToolResultBlock:
    result: ToolResult


Block = TextBlock | ToolUseBlock | ToolResultBlock


@dataclass(frozen=True, slots=True)
class Message:
    role: Literal["user", "assistant"]
    blocks: tuple[Block, ...]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ModelRequest:
    system: str
    messages: tuple[Message, ...]
    tools: tuple[ToolSpec, ...]
    max_tokens: int


@dataclass(frozen=True, slots=True)
class ModelResponse:
    text: str
    tool_calls: tuple[ToolCall, ...]
    usage: TokenUsage
    stop: str = "end_turn"


class ModelError(Exception):
    """The model could not answer. ``transient`` errors were already retried by the adapter."""

    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


class ModelUnavailable(RuntimeError):
    """The model cannot be used at all (missing API key, SDK not installed, host not allowed).

    Not a failure of the role's work: the command stops, nothing is retried or escalated, and the run
    stays resumable once the configuration is fixed.
    """


class ModelPort(Protocol):
    def complete(self, request: ModelRequest) -> ModelResponse: ...


class ToolInputError(ValueError):
    """The tool input does not match the tool's JSON schema (or names an unknown tool)."""


class ToolPort(Protocol):
    def specs(self, names: Sequence[str]) -> tuple[ToolSpec, ...]:
        """Definitions of the named tools, in the given order. Unknown names raise ToolInputError."""
        ...

    def describe(self, call: ToolCall) -> AccessRequest:
        """Validate the input and say what the call would do (for the policy). Raises ToolInputError."""
        ...

    def execute(self, call: ToolCall, *, dry_run: bool) -> ToolResult:
        """Run an allowed call. In dry-run nothing outside the runtime's state folder changes."""
        ...


class RunRepository(Protocol):
    def append(self, run_id: RunId, events: Sequence[RunEvent]) -> None: ...

    def load(self, run_id: RunId) -> list[RunEvent]: ...

    def exists(self, run_id: RunId) -> bool: ...

    def run_ids(self) -> list[RunId]: ...
