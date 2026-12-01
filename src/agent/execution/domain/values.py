"""Immutable value objects of the execution context."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")


class StopReason(StrEnum):
    COMPLETED = "completed"
    MAX_STEPS = "max_steps"
    TOKEN_BUDGET = "token_budget"
    GATE_PENDING = "gate_pending"
    POLICY_DENIED = "policy_denied"
    FATAL_ERROR = "fatal_error"

    @property
    def is_terminal(self) -> bool:
        return self is not StopReason.GATE_PENDING


@dataclass(frozen=True, slots=True)
class RunId:
    value: str

    def __post_init__(self) -> None:
        if not _RUN_ID.match(self.value):
            raise ValueError(f"run id tidak valid: {self.value!r}")

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0

    def __post_init__(self) -> None:
        if self.input_tokens < 0 or self.output_tokens < 0:
            raise ValueError("token usage cannot be negative")

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True, slots=True)
class TokenBudget:
    """Maximum tokens (input + output) a run may spend."""

    limit: int
    used: int = 0

    def __post_init__(self) -> None:
        if self.limit <= 0:
            raise ValueError("token budget limit must be positive")
        if self.used < 0:
            raise ValueError("used tokens cannot be negative")

    @property
    def remaining(self) -> int:
        return max(self.limit - self.used, 0)

    @property
    def exhausted(self) -> bool:
        return self.used >= self.limit

    def spend(self, usage: TokenUsage) -> TokenBudget:
        return TokenBudget(self.limit, self.used + usage.total)


def _canonical(data: Any) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A tool the model asked for. Input is kept as canonical JSON so the object stays immutable."""

    call_id: str
    name: str
    input_json: str = "{}"

    def __post_init__(self) -> None:
        if not self.call_id or not self.name:
            raise ValueError("tool call needs an id and a name")
        if not isinstance(json.loads(self.input_json), dict):
            raise ValueError("tool input must be a JSON object")

    @classmethod
    def of(cls, call_id: str, name: str, data: dict[str, Any]) -> ToolCall:
        return cls(call_id, name, _canonical(data))

    @property
    def input(self) -> dict[str, Any]:
        """A fresh copy every time; mutating it never changes the call."""
        value: dict[str, Any] = json.loads(self.input_json)
        return value


@dataclass(frozen=True, slots=True)
class ToolResult:
    call_id: str
    content: str
    is_error: bool = False
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class PartialStep:
    """A model turn whose tool calls are not all answered yet (a gate interrupted it)."""

    assistant_text: str
    tool_calls: tuple[ToolCall, ...]
    results: tuple[ToolResult, ...]
    usage: TokenUsage
    started_at: datetime
    context_trimmed: int = 0

    def __post_init__(self) -> None:
        if len(self.results) >= len(self.tool_calls):
            raise ValueError("a partial step must have at least one unanswered tool call")
        for call, result in zip(self.tool_calls, self.results, strict=False):
            if call.call_id != result.call_id:
                raise ValueError("results must answer tool calls in order")

    @property
    def pending_call(self) -> ToolCall:
        return self.tool_calls[len(self.results)]

    def answer(self, result: ToolResult) -> tuple[ToolResult, ...]:
        if result.call_id != self.pending_call.call_id:
            raise ValueError("result does not answer the pending call")
        return (*self.results, result)


@dataclass(frozen=True, slots=True)
class Briefing:
    """Everything the model is told when a run starts. Stored in RunStarted so a run can resume
    from its event log alone."""

    system: str
    task: str
    tool_names: tuple[str, ...]
    handoff_schema_json: str

    def __post_init__(self) -> None:
        if not self.system.strip() or not self.task.strip():
            raise ValueError("a briefing needs a system prompt and a task")
        if not isinstance(json.loads(self.handoff_schema_json), dict):
            raise ValueError("handoff schema must be a JSON object")
