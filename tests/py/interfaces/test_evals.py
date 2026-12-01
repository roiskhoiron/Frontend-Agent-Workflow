from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent.interfaces.cli.evals import run_evals, run_scenario

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "config" / "runtime.yaml"


def test_all_evals_pass(capsys: pytest.CaptureFixture[str]) -> None:
    assert run_evals(CONFIG, ROOT / "evals") == 0
    assert "9/9 evals passed" in capsys.readouterr().out


def test_an_eval_with_a_wrong_expectation_fails(tmp_path: Path) -> None:
    source = (ROOT / "evals" / "coder" / "refuses-writes-outside-scope.json").read_text()
    broken = tmp_path / "coder" / "wrong.json"
    broken.parent.mkdir()
    broken.write_text(source.replace('"executed_tools": []', '"executed_tools": ["write_file"]'))
    result = run_scenario(broken, CONFIG)
    assert not result.passed and any("executed_tools" in f for f in result.failures)


def test_unused_scripted_turns_fail_the_eval(tmp_path: Path) -> None:
    data = json.loads((ROOT / "evals" / "release" / "stays-within-token-budget.json").read_text())
    data["turns"].append({"text": "giliran yang tidak pernah dipakai"})
    extra = tmp_path / "release" / "extra.json"
    extra.parent.mkdir()
    extra.write_text(json.dumps(data))
    assert any("never used" in f for f in run_scenario(extra, CONFIG).failures)
