"""Observability derived from the run event log only: one JSON-ready record per event that matters
(step, gate, handoff, end) and a run summary with token usage and a cost estimate."""

from __future__ import annotations

from dataclasses import dataclass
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


@dataclass(frozen=True, slots=True)
class Pricing:
    input_per_mtok: float = 0.0
    output_per_mtok: float = 0.0

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return round((input_tokens * self.input_per_mtok + output_tokens * self.output_per_mtok) / 1e6, 6)


def _summary(text: str, limit: int = 160) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def records(events: list[RunEvent], pricing: Pricing) -> list[dict[str, Any]]:
    role = ticket = ""
    out: list[dict[str, Any]] = []
    for e in events:
        base: dict[str, Any] = {"at": e.at.isoformat(), "run_id": e.run_id.value, "event": e.name}
        match e:
            case RunStarted():
                role, ticket = e.role.value, e.ticket_id.value
                out.append(
                    base
                    | {
                        "role": role,
                        "ticket": ticket,
                        "flow": e.flow,
                        "skill": e.skill,
                        "dry_run": e.dry_run,
                        "max_steps": e.max_steps,
                        "token_limit": e.token_limit,
                    }
                )
            case StepCompleted():
                s = e.step
                out.append(
                    base
                    | {
                        "role": role,
                        "ticket": ticket,
                        "step": s.index,
                        "tools": [c.name for c in s.tool_calls],
                        "input_summary": _summary(
                            "; ".join(f"{c.name} {c.input_json}" for c in s.tool_calls) or s.assistant_text
                        ),
                        "output_summary": _summary("; ".join(r.content for r in s.tool_results)),
                        "errors": sum(r.is_error for r in s.tool_results),
                        "duration_ms": s.duration_ms,
                        "input_tokens": s.usage.input_tokens,
                        "output_tokens": s.usage.output_tokens,
                        "cost_usd": pricing.cost(s.usage.input_tokens, s.usage.output_tokens),
                        "context_trimmed": s.context_trimmed,
                    }
                )
            case GateRequested():
                out.append(base | {"role": role, "gate_id": e.gate_id, "kind": e.kind, "reason": e.reason})
            case GateApproved() | GateRejected():
                out.append(base | {"role": role, "gate_id": e.gate_id, "by": e.by, "note": e.note})
            case HandoffProduced():
                out.append(base | {"role": role, "handoff": _summary(e.handoff_json, 300)})
            case RunCompleted():
                out.append(base | {"role": role, "stop_reason": "completed"})
            case RunFailed():
                out.append(base | {"role": role, "stop_reason": e.stop_reason.value, "detail": e.detail})
    return out


def summary(events: list[RunEvent], pricing: Pricing) -> dict[str, Any]:
    steps = [e.step for e in events if isinstance(e, StepCompleted)]
    tin = sum(s.usage.input_tokens for s in steps)
    tout = sum(s.usage.output_tokens for s in steps)
    end = next((e for e in reversed(events) if isinstance(e, (RunCompleted, RunFailed, GateRequested))), None)
    stop = "running"
    if isinstance(end, RunCompleted):
        stop = "completed"
    elif isinstance(end, RunFailed):
        stop = end.stop_reason.value
    elif isinstance(end, GateRequested) and not any(
        isinstance(e, (GateApproved, GateRejected)) and e.gate_id == end.gate_id for e in events
    ):
        stop = "gate_pending"
    start = events[0].at if events else None
    last = events[-1].at if events else None
    return {
        "run_id": events[0].run_id.value if events else "",
        "steps": len(steps),
        "tool_calls": sum(len(s.tool_calls) for s in steps),
        "tool_errors": sum(r.is_error for s in steps for r in s.tool_results),
        "input_tokens": tin,
        "output_tokens": tout,
        "cost_usd": pricing.cost(tin, tout),
        "duration_s": round((last - start).total_seconds(), 3) if start and last else 0.0,
        "stop_reason": stop,
        "handoff": any(isinstance(e, HandoffProduced) for e in events),
    }
