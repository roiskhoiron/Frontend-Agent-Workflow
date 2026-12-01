from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from agent.execution.application.conversation import assistant_message, results_message
from agent.execution.application.ports import (
    Message,
    ModelError,
    ModelRequest,
    ModelUnavailable,
    TextBlock,
    ToolSpec,
)
from agent.execution.domain.values import ToolCall, ToolResult
from agent.integration.infrastructure.anthropic_model import (
    AnthropicModelAdapter,
    NetworkNotAllowed,
    is_transient,
)
from agent.integration.infrastructure.config import ModelConfig

CFG = ModelConfig("anthropic", "claude-opus-5-5", "ANTHROPIC_API_KEY", max_retries=2)


class StatusError(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"status {status}")
        self.status_code = status


class APIConnectionError(Exception):
    pass


class FakeClient:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = outcomes
        self.payloads: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **payload: Any) -> Any:
        self.payloads.append(payload)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def reply(*blocks: Any, stop: str = "tool_use") -> Any:
    return SimpleNamespace(
        content=list(blocks), usage=SimpleNamespace(input_tokens=11, output_tokens=7), stop_reason=stop
    )


def text(t: str) -> Any:
    return SimpleNamespace(type="text", text=t)


def tool_use(i: str, name: str, data: dict[str, Any]) -> Any:
    return SimpleNamespace(type="tool_use", id=i, name=name, input=data)


def req() -> ModelRequest:
    call = ToolCall.of("tu_1", "read_file", {"path": "a"})
    messages = (
        Message("user", (TextBlock("tugas"),)),
        assistant_message("", (call,)),
        results_message((ToolResult("tu_1", "isi", is_error=False),)),
    )
    return ModelRequest("sistem", messages, (ToolSpec("read_file", "baca", {"type": "object"}),), 512)


def adapter(client: FakeClient, sleeps: list[float] | None = None, **kw: Any) -> AnthropicModelAdapter:
    log = sleeps if sleeps is not None else []
    return AnthropicModelAdapter(
        CFG, allow_hosts=("api.anthropic.com",), client=client, sleep=log.append, **kw
    )


def test_request_and_response_translation() -> None:
    client = FakeClient([reply(text("baca dulu"), tool_use("tu_2", "list_dir", {"path": "."}))])
    response = adapter(client).complete(req())
    payload = client.payloads[0]
    assert (
        payload["model"] == "claude-opus-5-5"
        and payload["system"] == "sistem"
        and payload["max_tokens"] == 512
    )
    assert payload["tools"] == [
        {"name": "read_file", "description": "baca", "input_schema": {"type": "object"}}
    ]
    assistant = payload["messages"][1]
    assert assistant == {
        "role": "assistant",
        "content": [{"type": "tool_use", "id": "tu_1", "name": "read_file", "input": {"path": "a"}}],
    }
    assert payload["messages"][2]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "tu_1",
        "content": "isi",
        "is_error": False,
    }
    assert response.text == "baca dulu" and response.tool_calls[0].name == "list_dir"
    assert (response.usage.input_tokens, response.usage.output_tokens, response.stop) == (11, 7, "tool_use")


def test_transient_errors_are_retried_with_backoff() -> None:
    sleeps: list[float] = []
    client = FakeClient([APIConnectionError("reset"), StatusError(529), reply(text("ok"), stop="end_turn")])
    assert adapter(client, sleeps).complete(req()).text == "ok"
    assert sleeps == [1.0, 2.0] and len(client.payloads) == 3


def test_retries_are_bounded() -> None:
    client = FakeClient([StatusError(503), StatusError(503), StatusError(503)])
    with pytest.raises(ModelError) as err:
        adapter(client).complete(req())
    assert err.value.transient and len(client.payloads) == 3


def test_non_transient_errors_fail_at_once_and_are_redacted() -> None:
    client = FakeClient([StatusError(400), reply()])
    with pytest.raises(ModelError) as err:
        adapter(client, redact=lambda s: s.replace("400", "[x]")).complete(req())
    assert not err.value.transient and len(client.payloads) == 1 and "[x]" in str(err.value)


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (StatusError(429), True),
        (StatusError(500), True),
        (StatusError(401), False),
        (ValueError("x"), False),
    ],
)
def test_transient_classification(exc: Exception, expected: bool) -> None:
    assert is_transient(exc) is expected


def test_host_must_be_allowed() -> None:
    with pytest.raises(NetworkNotAllowed):
        AnthropicModelAdapter(CFG, allow_hosts=("example.com",), client=FakeClient([]))


def test_missing_api_key_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ModelUnavailable, match="ANTHROPIC_API_KEY is not set"):
        AnthropicModelAdapter(CFG, allow_hosts=("api.anthropic.com",))
