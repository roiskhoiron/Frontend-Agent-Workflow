"""Acceptance: the full validate-tiket flow end to end in dry-run with the fake model, through the CLI,
including a gate pause, an approval and a resume."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent.interfaces.cli.main import main

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "config" / "runtime.yaml"


def agent(ws: Path, *args: str, script: str | None = None) -> int:
    base = ["--config", str(CONFIG), "--workspace", str(ws)]
    if script:
        base += ["--model-script", str(ROOT / "examples" / script)]
    return main([*base, *args])


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    (tmp_path / "README.md").write_text("# Demo login\n")
    (tmp_path / "app.ts").write_text("export const login = () => 'ok'\n")
    return tmp_path


def test_validate_config_passes_on_the_repository_specs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--config", str(CONFIG), "validate-config"]) == 0
    assert "config valid: 15 roles, 34 skills, 5 flows" in capsys.readouterr().out


def test_full_flow_with_gate_approval_and_resume(ws: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert agent(ws, "ticket", "add", "WEB-1", "Login gagal", "--body", "Tombol tidak merespons") == 0
    assert agent(ws, "run", "validate-tiket", "WEB-1", script="validate-tiket.part1.json") == 0
    out = capsys.readouterr().out
    assert "step 8 /write-report [validator] → completed" in out and "gate_pending" in out

    assert agent(ws, "--json", "status", "validate-tiket.WEB-1") == 0
    status = json.loads(capsys.readouterr().out)
    assert not status["complete"]
    (gate,) = status["pending_gates"]
    assert gate == "WEB-1.validate-tiket.s8.r9.g1"

    assert agent(ws, "resume", "validate-tiket.WEB-1", script="validate-tiket.part2.json") == 0
    assert "status: belum selesai" in capsys.readouterr().out  # still waiting: nobody approved yet

    assert agent(ws, "approve", gate, "--by", "rois", "--note", "ya") == 0
    assert "disetujui oleh rois" in capsys.readouterr().out
    assert agent(ws, "--json", "resume", "validate-tiket.WEB-1", script="validate-tiket.part2.json") == 0
    final = json.loads(capsys.readouterr().out)
    assert final["complete"] and final["pending_gates"] == {}
    assert [s["stop_reason"] for s in final["steps"]] == ["completed"]

    ticket = json.loads((ws / ".agent" / "tickets" / "WEB-1.json").read_text())
    assert ticket["status"] == "Todo" and ticket["comments"] == []  # dry-run: nothing changed
    assert not (ws / ".agent" / "docs").exists()

    assert agent(ws, "logs", "WEB-1.validate-tiket.s8.r9") == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    events = [line.get("event") for line in lines[:-1]]
    assert events == [
        "RunStarted",
        "GateRequested",
        "GateApproved",
        "StepCompleted",
        "HandoffProduced",
        "StepCompleted",
        "RunCompleted",
    ]
    assert lines[-1]["summary"]["stop_reason"] == "completed" and lines[-1]["summary"]["cost_usd"] > 0


def test_no_dry_run_really_moves_the_ticket(ws: Path, capsys: pytest.CaptureFixture[str]) -> None:
    agent(ws, "ticket", "add", "WEB-1", "Login gagal")
    agent(ws, "run", "validate-tiket", "WEB-1", "--no-dry-run", script="validate-tiket.part1.json")
    gate = _gate(ws, capsys)
    assert gate == "WEB-1.validate-tiket.s8.r9.g1"
    assert agent(ws, "approve", gate, "--by", "rois") == 0
    agent(ws, "resume", "validate-tiket.WEB-1", script="validate-tiket.part2.json")
    ticket = json.loads((ws / ".agent" / "tickets" / "WEB-1.json").read_text())
    assert ticket["status"] == "In Progress" and len(ticket["comments"]) == 1
    assert (ws / ".agent" / "docs" / "validasi" / "WEB-1.md").exists()


def _gate(ws: Path, capsys: pytest.CaptureFixture[str]) -> str:
    capsys.readouterr()
    agent(ws, "--json", "status", "validate-tiket.WEB-1")
    return str(next(iter(json.loads(capsys.readouterr().out)["pending_gates"])))


def test_errors_are_reported_with_exit_code_2(ws: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert agent(ws, "run", "validate-tiket", "WEB-404", script="validate-tiket.part2.json") == 2
    assert "WEB-404" in capsys.readouterr().err
    assert agent(ws, "approve", "nope.g1", "--by", "rois") == 2
    assert agent(ws, "logs", "unknown-run") == 1


def test_missing_api_key_stops_the_command_and_the_run_stays_resumable(
    ws: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    agent(ws, "ticket", "add", "WEB-1", "Login gagal")
    assert agent(ws, "run", "validate-tiket", "WEB-1") == 2
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err
    agent(ws, "--json", "status", "validate-tiket.WEB-1")
    status = json.loads(capsys.readouterr().out)
    assert status["pending_gates"] == {}  # no retries, no escalation
    assert agent(ws, "resume", "validate-tiket.WEB-1", script="validate-tiket.part1.json") == 0
    assert "gate_pending" in capsys.readouterr().out  # same run continued once a model was available
