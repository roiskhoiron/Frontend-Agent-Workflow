"""ModelPort adapter for the Anthropic Messages API (anti-corruption layer).

The SDK is imported only here, lazily, so tests and evals never need it. SDK objects are translated
into the runtime's own message types and never leave this module. Retries: transient errors only
(connection, timeout, 408/409/429, 5xx), with exponential backoff; everything else fails at once.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

from agent.execution.application.ports import (
    Message,
    ModelError,
    ModelRequest,
    ModelResponse,
    ModelUnavailable,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
)
from agent.execution.domain.values import TokenUsage, ToolCall
from agent.integration.infrastructure.config import ModelConfig

TRANSIENT_CLASSES = {
    "APIConnectionError",
    "APITimeoutError",
    "RateLimitError",
    "InternalServerError",
    "OverloadedError",
}


class NetworkNotAllowed(ModelUnavailable):
    pass


def is_transient(exc: Exception) -> bool:
    if type(exc).__name__ in TRANSIENT_CLASSES:
        return True
    status = getattr(exc, "status_code", None)
    return isinstance(status, int) and (status in (408, 409, 429) or status >= 500)


def to_wire(message: Message) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    for block in message.blocks:
        match block:
            case TextBlock():
                if block.text:
                    content.append({"type": "text", "text": block.text})
            case ToolUseBlock():
                content.append(
                    {
                        "type": "tool_use",
                        "id": block.call.call_id,
                        "name": block.call.name,
                        "input": block.call.input,
                    }
                )
            case ToolResultBlock():
                content.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.result.call_id,
                        "content": block.result.content,
                        "is_error": block.result.is_error,
                    }
                )
    return {"role": message.role, "content": content}


def from_wire(response: Any) -> ModelResponse:
    texts: list[str] = []
    calls: list[ToolCall] = []
    for block in response.content:
        if block.type == "text":
            texts.append(block.text)
        elif block.type == "tool_use":
            calls.append(ToolCall.of(block.id, block.name, dict(block.input)))
    usage = TokenUsage(int(response.usage.input_tokens), int(response.usage.output_tokens))
    return ModelResponse("\n".join(texts), tuple(calls), usage, str(response.stop_reason or "end_turn"))


class AnthropicModelAdapter:
    def __init__(
        self,
        config: ModelConfig,
        *,
        allow_hosts: tuple[str, ...],
        client: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        redact: Callable[[str], str] = lambda s: s,
    ) -> None:
        host = urlparse(config.base_url).hostname or ""
        if host not in allow_hosts:
            raise NetworkNotAllowed(f"model host {host!r} is not in network.allow_hosts {list(allow_hosts)}")
        self.config, self._sleep, self._redact = config, sleep, redact
        self._client = client if client is not None else self._make_client()

    def _make_client(self) -> Any:
        key = os.environ.get(self.config.api_key_env)
        if not key:
            raise ModelUnavailable(f"environment variable {self.config.api_key_env} is not set")
        try:
            import anthropic
        except ImportError:
            raise ModelUnavailable(
                "the 'anthropic' package is not installed: pip install '.[anthropic]'"
            ) from None
        return anthropic.Anthropic(
            api_key=key, base_url=self.config.base_url, timeout=self.config.timeout_seconds, max_retries=0
        )

    def complete(self, request: ModelRequest) -> ModelResponse:
        payload: dict[str, Any] = {
            "model": self.config.name,
            "max_tokens": request.max_tokens,
            "system": request.system,
            "messages": [to_wire(m) for m in request.messages],
        }
        if request.tools:
            payload["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.input_schema}
                for t in request.tools
            ]
        attempts = self.config.max_retries + 1
        for attempt in range(attempts):
            try:
                return from_wire(self._client.messages.create(**payload))
            except Exception as exc:
                transient = is_transient(exc)
                if transient and attempt + 1 < attempts:
                    self._sleep(min(2.0**attempt, 30.0))
                    continue
                detail = self._redact(f"{type(exc).__name__}: {exc}")
                raise ModelError(detail, transient=transient) from None
        raise ModelError("unreachable")  # pragma: no cover
