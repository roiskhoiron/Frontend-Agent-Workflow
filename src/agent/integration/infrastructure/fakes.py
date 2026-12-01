"""In-memory adapters and a scripted fake model.

Used by tests, evals and ``agent run --model scripted``. No network, no provider SDK.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from agent.execution.application.ports import ModelError, ModelRequest, ModelResponse
from agent.execution.domain.events import RunEvent
from agent.execution.domain.values import RunId, TokenUsage, ToolCall


@dataclass
class ScriptedTurn:
    text: str = ""
    tool_calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    input_tokens: int = 100
    output_tokens: int = 50
    raise_error: str | None = None


class ScriptExhausted(ModelError):
    pass


class ScriptedModel:
    """Returns pre-written turns in order and records every request it received.

    A turn may be a ScriptedTurn or a callable taking the request (to react to what it saw).
    """

    def __init__(self, turns: Sequence[ScriptedTurn | Callable[[ModelRequest], ScriptedTurn]]) -> None:
        self._turns = list(turns)
        self.requests: list[ModelRequest] = []
        self._ids = 0

    @property
    def remaining(self) -> int:
        return len(self._turns)

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if not self._turns:
            raise ScriptExhausted("scripted model has no more turns")
        item = self._turns.pop(0)
        turn = item(request) if callable(item) else item
        if turn.raise_error:
            raise ModelError(turn.raise_error)
        calls = []
        for name, data in turn.tool_calls:
            self._ids += 1
            calls.append(ToolCall.of(f"call_{self._ids}", name, data))
        return ModelResponse(
            turn.text,
            tuple(calls),
            TokenUsage(turn.input_tokens, turn.output_tokens),
            "tool_use" if calls else "end_turn",
        )

    @classmethod
    def from_file(cls, path: Path) -> ScriptedModel:
        """Script file: ``{"turns": [{"text": "...", "tool_calls": [{"name": ..., "input": {...}}]}]}``."""
        data = json.loads(path.read_text(encoding="utf-8"))
        turns = [
            ScriptedTurn(
                text=t.get("text", ""),
                tool_calls=[(c["name"], c.get("input", {})) for c in t.get("tool_calls", [])],
                input_tokens=int(t.get("input_tokens", 100)),
                output_tokens=int(t.get("output_tokens", 50)),
                raise_error=t.get("raise_error"),
            )
            for t in data["turns"]
        ]
        return cls(turns)


class InMemoryRunRepository:
    def __init__(self) -> None:
        self._logs: dict[str, list[RunEvent]] = {}

    def append(self, run_id: RunId, events: Sequence[RunEvent]) -> None:
        self._logs.setdefault(run_id.value, []).extend(events)

    def load(self, run_id: RunId) -> list[RunEvent]:
        return list(self._logs.get(run_id.value, []))

    def exists(self, run_id: RunId) -> bool:
        return run_id.value in self._logs

    def run_ids(self) -> list[RunId]:
        return [RunId(r) for r in self._logs]


class TickingClock:
    """Deterministic clock: every call is one second later."""

    def __init__(self, start: datetime | None = None) -> None:
        self._t = start or datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

    def now(self) -> datetime:
        self._t += timedelta(seconds=1)
        return self._t


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)
