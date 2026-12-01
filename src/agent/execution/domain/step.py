"""Step: one loop iteration of a run (a model turn plus the tool calls it asked for)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from agent.execution.domain.values import TokenUsage, ToolCall, ToolResult


@dataclass(frozen=True, slots=True)
class Step:
    index: int
    assistant_text: str
    tool_calls: tuple[ToolCall, ...]
    tool_results: tuple[ToolResult, ...]
    usage: TokenUsage
    started_at: datetime
    finished_at: datetime
    context_trimmed: int = 0

    def __post_init__(self) -> None:
        if self.index < 1:
            raise ValueError("step index starts at 1")
        if [c.call_id for c in self.tool_calls] != [r.call_id for r in self.tool_results]:
            raise ValueError("every tool call needs exactly one result, in order")
        if self.finished_at < self.started_at:
            raise ValueError("a step cannot finish before it starts")
        if self.context_trimmed < 0:
            raise ValueError("context_trimmed cannot be negative")

    @property
    def duration_ms(self) -> int:
        return int((self.finished_at - self.started_at).total_seconds() * 1000)

    @property
    def is_final(self) -> bool:
        """The model answered without asking for a tool."""
        return not self.tool_calls
