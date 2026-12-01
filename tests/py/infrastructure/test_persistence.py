from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agent.execution.domain.run import Run, RunStatus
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
from agent.execution.infrastructure.event_codec import CorruptEventLog
from agent.execution.infrastructure.file_run_repository import FileRunRepository
from agent.integration.infrastructure.local_platforms import (
    LocalDocsPlatform,
    LocalTicketPlatform,
    PlatformError,
)
from agent.integration.infrastructure.redaction import Redactor, safe_env
from agent.shared.identifiers import RoleName, TicketId
from agent.workflow.application.ports import EpicNotFound, TicketNotFound
from agent.workflow.domain.epic import Epic
from agent.workflow.domain.handoff import Handoff, HandoffStatus
from agent.workflow.infrastructure.file_epic_repository import FileEpicRepository

T = datetime(2026, 12, 1, tzinfo=UTC)


def t(s: int) -> datetime:
    return T + timedelta(seconds=s)


def full_run() -> Run:
    run = Run.start(
        run_id=RunId("WEB-1.mini.s0.r1"),
        ticket_id=TicketId("WEB-1"),
        role=RoleName("validator"),
        flow="mini",
        skill="read-ticket",
        step_index=0,
        max_steps=5,
        token_limit=1000,
        dry_run=True,
        briefing=Briefing("sistem ✓", "tugas", ("read_file",), '{"type": "object"}'),
        at=t(0),
    )
    calls = (
        ToolCall.of("a", "read_file", {"path": "x"}),
        ToolCall.of("b", "ticket_update", {"status": "Todo"}),
    )
    partial = PartialStep("teks", calls, (ToolResult("a", "isi"),), TokenUsage(3, 4), t(1), 2)
    run.request_gate(kind="tool_approval", reason="ticket_update", partial=partial, at=t(2))
    run.approve_gate(run.pending_gate.gate_id, by="rois", note="ya", at=t(3))  # type: ignore[union-attr]
    run.record_step(
        Step(
            1,
            "teks",
            calls,
            (ToolResult("a", "isi"), ToolResult("b", "ok", truncated=True)),
            TokenUsage(3, 4),
            t(1),
            t(4),
            2,
        ),
        at=t(4),
    )
    run.produce_handoff('{"kind":"temuan","outputs":["a.md"],"status":"done","summary":"s"}', at=t(5))
    run.complete(at=t(6))
    return run


def test_event_log_round_trip_rebuilds_the_run(tmp_path: Path) -> None:
    repo = FileRunRepository(tmp_path)
    run = full_run()
    repo.append(run.id, list(run.events))  # type: ignore[arg-type]
    copy = Run.replay(repo.load(RunId("WEB-1.mini.s0.r1")))
    assert copy.status is RunStatus.COMPLETED and copy.events == run.events
    assert copy.handoff_json == run.handoff_json and copy.briefing == run.briefing
    assert repo.run_ids() == [RunId("WEB-1.mini.s0.r1")] and repo.exists(RunId("WEB-1.mini.s0.r1"))


def test_log_is_append_only_jsonl(tmp_path: Path) -> None:
    repo = FileRunRepository(tmp_path)
    run = full_run()
    events = list(run.events)
    repo.append(run.id, events[:2])  # type: ignore[arg-type]
    repo.append(run.id, events[2:])  # type: ignore[arg-type]
    lines = (tmp_path / "runs" / "WEB-1.mini.s0.r1" / "events.jsonl").read_text().splitlines()
    assert [json.loads(line)["event"] for line in lines] == [e.name for e in events]


def test_partial_last_line_from_a_crash_is_ignored(tmp_path: Path) -> None:
    repo = FileRunRepository(tmp_path)
    run = full_run()
    repo.append(run.id, list(run.events)[:2])  # type: ignore[arg-type]
    log = tmp_path / "runs" / "WEB-1.mini.s0.r1" / "events.jsonl"
    log.write_text(log.read_text() + '{"event": "GateApp')
    loaded = Run.replay(repo.load(RunId("WEB-1.mini.s0.r1")))
    assert loaded.status is RunStatus.AWAITING_GATE and loaded.stop_reason is StopReason.GATE_PENDING


def test_corrupt_complete_line_is_an_error(tmp_path: Path) -> None:
    repo = FileRunRepository(tmp_path)
    log = tmp_path / "runs" / "r1" / "events.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text('{"event": "Nope", "at": "2026-12-01T00:00:00+00:00", "run_id": "r1"}\n')
    with pytest.raises(CorruptEventLog, match=r"events\.jsonl:1"):
        repo.load(RunId("r1"))


def test_secrets_are_redacted_before_writing(tmp_path: Path) -> None:
    secret = "sk-ant-SUPERSECRET123"
    repo = FileRunRepository(tmp_path, Redactor({"ANTHROPIC_API_KEY": secret, "HOME": "/root"}))
    run = Run.start(
        run_id=RunId("r1"),
        ticket_id=TicketId("WEB-1"),
        role=RoleName("qa"),
        flow="f",
        skill="s",
        step_index=0,
        max_steps=1,
        token_limit=10,
        dry_run=True,
        briefing=Briefing(f"kunci {secret}", "tugas", (), "{}"),
        at=t(0),
    )
    repo.append(run.id, run.pull_new_events())  # type: ignore[arg-type]
    text = (tmp_path / "runs" / "r1" / "events.jsonl").read_text()
    assert secret not in text and "[REDACTED]" in text
    assert "ANTHROPIC_API_KEY" not in safe_env({"ANTHROPIC_API_KEY": secret, "PATH": "/bin"})


def test_epic_repository_round_trip_and_safe_ids(tmp_path: Path) -> None:
    repo = FileEpicRepository(tmp_path)
    epic = Epic("mini.WEB-1", "mini", dry_run=False)
    ticket = epic.add_ticket(TicketId("WEB-1"), "judul")
    ticket.record_handoff(
        Handoff(
            "temuan",
            TicketId("WEB-1"),
            RoleName("validator"),
            0,
            HandoffStatus.DONE,
            "s",
            ("in",),
            ("a.md",),
            RoleName("spv"),
        )
    )
    ticket.start_run("r2")
    ticket.open_gate("g1", "alasan")
    ticket.attempts[1] = 1
    repo.save(epic)
    copy = repo.load("mini.WEB-1")
    assert copy == epic and repo.epic_ids() == ["mini.WEB-1"]
    for bad in ("../x", "a/b", ""):
        with pytest.raises(ValueError):
            repo.save(Epic(bad or "x/y", "mini"))
    with pytest.raises(EpicNotFound):
        repo.load("missing")


def test_local_ticket_platform(tmp_path: Path) -> None:
    tickets = LocalTicketPlatform(tmp_path)
    web1 = TicketId("WEB-1")
    tickets.create(web1, "Login gagal", "isi")
    with pytest.raises(PlatformError):
        tickets.create(web1, "lagi")
    tickets.comment(web1, "halo")
    tickets.set_status(web1, "In Progress")
    view = tickets.read(web1)
    assert (view.title, view.status, view.comments) == ("Login gagal", "In Progress", ("halo",))
    with pytest.raises(PlatformError, match="not allowed"):
        tickets.set_status(web1, "Done")
    with pytest.raises(TicketNotFound):
        tickets.read(TicketId("WEB-9"))


def test_local_docs_platform(tmp_path: Path) -> None:
    docs = LocalDocsPlatform(tmp_path)
    link = docs.publish("validasi", "WEB-1", "# Laporan")
    assert Path(link).read_text() == "# Laporan" and link.endswith("docs/validasi/WEB-1.md")
    with pytest.raises(PlatformError):
        docs.publish("validasi", "../../etc/x", "x")
