from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from agent.execution.application.ports import ToolInputError
from agent.execution.domain.values import ToolCall
from agent.governance.application.authorizer import Authorizer, PolicyConfig
from agent.integration.infrastructure.local_platforms import LocalDocsPlatform, LocalTicketPlatform
from agent.integration.infrastructure.tools import TOOLS, ToolRegistry, truncate
from agent.shared.identifiers import TicketId

POLICY = PolicyConfig(
    allowed_tools=tuple(TOOLS),
    read_paths=(".",),
    write_paths=("src", ".agent/work", ".agent/docs"),
    command_allowlist=(("git", "status"), ("echo",)),
    write_requires_approval=False,
    approval_required_tools=(),
)


class Runner:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append({"argv": argv, **kw})
        return subprocess.CompletedProcess(argv, 0, "OUT", "")


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.ts").write_text("export const login = () => 'ok'\n")
    (tmp_path / ".env").write_text("API_TOKEN=rahasia\n")
    (tmp_path / "README.md").write_text("halo login\n")
    return tmp_path


def registry(ws: Path, runner: Runner | None = None, max_chars: int = 20_000) -> ToolRegistry:
    tickets = LocalTicketPlatform(ws / ".agent")
    tickets.create(TicketId("WEB-1"), "Login gagal", "isi tiket")
    return ToolRegistry(
        workspace=ws,
        state_dir=ws / ".agent",
        tickets=tickets,
        docs=LocalDocsPlatform(ws / ".agent"),
        read_only_commands=(("git", "status"),),
        max_output_chars=max_chars,
        runner=runner or Runner(),
    )


def call(name: str, **data: Any) -> ToolCall:
    return ToolCall.of("c1", name, data)


def decide(reg: ToolRegistry, c: ToolCall) -> str:
    return Authorizer({"coder": POLICY}).authorize("coder", reg.describe(c)).verdict


def test_specs_have_schemas_and_unknown_tools_fail(ws: Path) -> None:
    reg = registry(ws)
    specs = reg.specs(["read_file", "ticket_update"])
    assert [s.name for s in specs] == ["read_file", "ticket_update"] and specs[0].input_schema[
        "type"
    ] == "object"
    with pytest.raises(ToolInputError):
        reg.specs(["teleport"])


@pytest.mark.parametrize(
    "bad",
    [
        call("read_file"),
        call("read_file", path=3),
        call("read_file", path="a", extra=1),
        call("run_command", argv=[]),
        call("ticket_update", ticket_id="WEB-1"),
        call("teleport"),
    ],
)
def test_input_is_validated_against_the_schema(ws: Path, bad: ToolCall) -> None:
    with pytest.raises(ToolInputError):
        registry(ws).describe(bad)


@pytest.mark.parametrize("path", ["../outside.txt", "src/../../x", "/etc/passwd"])
def test_paths_outside_the_workspace_are_denied(ws: Path, path: str) -> None:
    reg = registry(ws)
    assert decide(reg, call("read_file", path=path)) == "deny"
    assert decide(reg, call("write_file", path=path, content="x")) == "deny"
    result = reg.execute(call("read_file", path=path), dry_run=True)
    assert result.is_error and "outside the workspace" in result.content


def test_symlink_escape_is_denied(ws: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside")
    (outside / "secret.txt").write_text("di luar")
    os.symlink(outside, ws / "src" / "link")
    reg = registry(ws)
    assert reg.describe(call("read_file", path="src/link/secret.txt")).paths[0].startswith("..")
    assert decide(reg, call("read_file", path="src/link/secret.txt")) == "deny"


def test_secret_files_are_never_read_listed_or_searched(ws: Path) -> None:
    reg = registry(ws)
    with pytest.raises(ToolInputError, match="rahasia"):
        reg.describe(call("read_file", path=".env"))
    listing = reg.execute(call("list_dir", path="."), dry_run=True).content
    assert "README.md" in listing and ".env" not in listing
    hits = reg.execute(call("search_text", text="API_TOKEN"), dry_run=True).content
    assert ".env" not in hits and "tidak ada" in hits


def test_read_list_and_search(ws: Path) -> None:
    reg = registry(ws)
    assert "login" in reg.execute(call("read_file", path="src/app.ts"), dry_run=True).content
    hits = reg.execute(call("search_text", text="login", path="."), dry_run=True).content
    assert "src/app.ts:1:" in hits and "README.md:1:" in hits


def test_write_is_simulated_in_dry_run_and_real_otherwise(ws: Path) -> None:
    reg = registry(ws)
    dry = reg.execute(call("write_file", path="src/new.ts", content="x"), dry_run=True)
    assert "DRY-RUN" in dry.content and not (ws / "src" / "new.ts").exists()
    assert decide(reg, call("write_file", path="docs/x.md", content="x")) == "deny"
    real = reg.execute(call("write_file", path="src/new.ts", content="x"), dry_run=False)
    assert not real.is_error and (ws / "src" / "new.ts").read_text() == "x"


def test_run_command_without_shell_and_secret_free_env(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-zzzzzzzz")
    runner = Runner()
    reg = registry(ws, runner)
    assert decide(reg, call("run_command", argv=["git", "push", "upstream", "main"])) == "deny"
    out = reg.execute(call("run_command", argv=["git", "status"]), dry_run=True)
    assert "OUT" in out.content
    sent = runner.calls[0]
    assert (
        sent["argv"] == ["git", "status"] and "shell" not in sent and "ANTHROPIC_API_KEY" not in sent["env"]
    )
    sim = reg.execute(call("run_command", argv=["echo", "hi"]), dry_run=True)
    assert "DRY-RUN" in sim.content and len(runner.calls) == 1  # not read-only: not run in dry-run


def test_ticket_tools(ws: Path) -> None:
    reg = registry(ws)
    assert "Login gagal" in reg.execute(call("ticket_read", ticket_id="WEB-1"), dry_run=True).content
    dry = reg.execute(call("ticket_update", ticket_id="WEB-1", status="In Progress"), dry_run=True)
    assert "DRY-RUN" in dry.content
    assert reg.tickets.read(TicketId("WEB-1")).status == "Todo"
    reg.execute(
        call("ticket_update", ticket_id="WEB-1", status="In Progress", comment="aku cek"), dry_run=False
    )
    view = reg.tickets.read(TicketId("WEB-1"))
    assert view.status == "In Progress" and view.comments == ("aku cek",)
    missing = reg.execute(call("ticket_read", ticket_id="WEB-9"), dry_run=True)
    assert missing.is_error
    with pytest.raises(ToolInputError):
        reg.describe(call("ticket_update", ticket_id="WEB-1", status="Done"))


def test_docs_publish_is_scoped_to_the_docs_folder(ws: Path) -> None:
    reg = registry(ws)
    request = reg.describe(call("docs_publish", kind="validasi", key="WEB-1", content="# L"))
    assert request.paths == (".agent/docs/validasi/WEB-1.md",)
    out = reg.execute(call("docs_publish", kind="validasi", key="WEB-1", content="# L"), dry_run=False)
    assert (
        ws / ".agent" / "docs" / "validasi" / "WEB-1.md"
    ).read_text() == "# L" and "diterbitkan" in out.content


def test_large_output_is_truncated_and_says_so(ws: Path) -> None:
    (ws / "big.txt").write_text("x" * 500)
    result = registry(ws, max_chars=100).execute(call("read_file", path="big.txt"), dry_run=True)
    assert result.truncated and "dipotong oleh runtime: 100 dari 500" in result.content
    assert truncate("abc", 10) == ("abc", False)
