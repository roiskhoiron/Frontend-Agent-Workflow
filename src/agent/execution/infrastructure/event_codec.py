"""JSON encoding of run events (one JSON object per line in the event log)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from agent.execution.domain.events import (
    GateApproved,
    GateRejected,
    GateRequested,
    HandoffProduced,
    RunCompleted,
    RunEvent,
    RunFailed,
    RunStarted,
    StepCompleted,
)
from agent.execution.domain.step import Step
from agent.execution.domain.values import (
    Briefing,
    PartialStep,
    RunId,
    StopReason,
    TokenUsage,
    ToolCall,
    ToolResult,
)
from agent.shared.identifiers import RoleName, TicketId


class CorruptEventLog(ValueError):
    pass


def canonical(data: Any) -> str:
    """Same JSON form ToolCall uses, so a replayed handoff equals the original string."""
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _call(c: ToolCall) -> dict[str, Any]:
    return {"call_id": c.call_id, "name": c.name, "input": json.loads(c.input_json)}


def _result(r: ToolResult) -> dict[str, Any]:
    return {"call_id": r.call_id, "content": r.content, "is_error": r.is_error, "truncated": r.truncated}


def _usage(u: TokenUsage) -> dict[str, int]:
    return {"input_tokens": u.input_tokens, "output_tokens": u.output_tokens}


def encode(event: RunEvent) -> dict[str, Any]:
    data: dict[str, Any] = {"event": event.name, "at": event.at.isoformat(), "run_id": event.run_id.value}
    match event:
        case RunStarted():
            b = event.briefing
            data |= {
                "ticket_id": event.ticket_id.value,
                "role": event.role.value,
                "flow": event.flow,
                "skill": event.skill,
                "step_index": event.step_index,
                "max_steps": event.max_steps,
                "token_limit": event.token_limit,
                "dry_run": event.dry_run,
                "briefing": {
                    "system": b.system,
                    "task": b.task,
                    "tool_names": list(b.tool_names),
                    "handoff_schema": json.loads(b.handoff_schema_json),
                },
            }
        case StepCompleted():
            s = event.step
            data["step"] = {
                "index": s.index,
                "assistant_text": s.assistant_text,
                "tool_calls": [_call(c) for c in s.tool_calls],
                "tool_results": [_result(r) for r in s.tool_results],
                "usage": _usage(s.usage),
                "started_at": s.started_at.isoformat(),
                "finished_at": s.finished_at.isoformat(),
                "context_trimmed": s.context_trimmed,
            }
        case GateRequested():
            p = event.partial
            data |= {
                "gate_id": event.gate_id,
                "kind": event.kind,
                "reason": event.reason,
                "partial": {
                    "assistant_text": p.assistant_text,
                    "tool_calls": [_call(c) for c in p.tool_calls],
                    "results": [_result(r) for r in p.results],
                    "usage": _usage(p.usage),
                    "started_at": p.started_at.isoformat(),
                    "context_trimmed": p.context_trimmed,
                },
            }
        case GateApproved() | GateRejected():
            data |= {"gate_id": event.gate_id, "by": event.by, "note": event.note}
        case HandoffProduced():
            data["handoff"] = json.loads(event.handoff_json)
        case RunCompleted():
            pass
        case RunFailed():
            data |= {"stop_reason": event.stop_reason.value, "detail": event.detail}
    return data


def _calls(items: list[dict[str, Any]]) -> tuple[ToolCall, ...]:
    return tuple(ToolCall.of(c["call_id"], c["name"], c["input"]) for c in items)


def _results(items: list[dict[str, Any]]) -> tuple[ToolResult, ...]:
    return tuple(ToolResult(r["call_id"], r["content"], r["is_error"], r["truncated"]) for r in items)


def decode(data: dict[str, Any]) -> RunEvent:
    try:
        at, run_id, kind = datetime.fromisoformat(data["at"]), RunId(data["run_id"]), data["event"]
        if kind == "RunStarted":
            b = data["briefing"]
            return RunStarted(
                at=at,
                run_id=run_id,
                ticket_id=TicketId(data["ticket_id"]),
                role=RoleName(data["role"]),
                flow=data["flow"],
                skill=data["skill"],
                step_index=data["step_index"],
                max_steps=data["max_steps"],
                token_limit=data["token_limit"],
                dry_run=data["dry_run"],
                briefing=Briefing(
                    b["system"],
                    b["task"],
                    tuple(b["tool_names"]),
                    json.dumps(b["handoff_schema"], sort_keys=True),
                ),
            )
        if kind == "StepCompleted":
            s = data["step"]
            return StepCompleted(
                at=at,
                run_id=run_id,
                step=Step(
                    s["index"],
                    s["assistant_text"],
                    _calls(s["tool_calls"]),
                    _results(s["tool_results"]),
                    TokenUsage(**s["usage"]),
                    datetime.fromisoformat(s["started_at"]),
                    datetime.fromisoformat(s["finished_at"]),
                    s["context_trimmed"],
                ),
            )
        if kind == "GateRequested":
            p = data["partial"]
            partial = PartialStep(
                p["assistant_text"],
                _calls(p["tool_calls"]),
                _results(p["results"]),
                TokenUsage(**p["usage"]),
                datetime.fromisoformat(p["started_at"]),
                p["context_trimmed"],
            )
            return GateRequested(
                at=at,
                run_id=run_id,
                gate_id=data["gate_id"],
                kind=data["kind"],
                reason=data["reason"],
                partial=partial,
            )
        if kind == "GateApproved":
            return GateApproved(
                at=at, run_id=run_id, gate_id=data["gate_id"], by=data["by"], note=data["note"]
            )
        if kind == "GateRejected":
            return GateRejected(
                at=at, run_id=run_id, gate_id=data["gate_id"], by=data["by"], note=data["note"]
            )
        if kind == "HandoffProduced":
            return HandoffProduced(at=at, run_id=run_id, handoff_json=canonical(data["handoff"]))
        if kind == "RunCompleted":
            return RunCompleted(at=at, run_id=run_id)
        if kind == "RunFailed":
            return RunFailed(
                at=at, run_id=run_id, stop_reason=StopReason(data["stop_reason"]), detail=data["detail"]
            )
    except (KeyError, TypeError, ValueError) as exc:
        raise CorruptEventLog(f"cannot decode event: {exc}") from exc
    raise CorruptEventLog(f"unknown event {data.get('event')!r}")
