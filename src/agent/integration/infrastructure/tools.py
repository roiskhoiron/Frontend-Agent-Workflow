"""Tool adapters: name, description, JSON schema and executor for every tool a role may use.

Security rules enforced here (in addition to the role policy):
- input is validated against the tool's JSON schema before anything else;
- paths are resolved inside the workspace (symlinks included); anything that escapes it is reported
  to the policy as an outside path and therefore denied, and is re-checked before execution;
- files matching ``secret_globs`` are never read, listed or searched;
- ``run_command`` never uses a shell; child processes get an environment without secrets;
- in dry-run nothing is written: writes, ticket updates and publishing are simulated, and only
  commands listed as read-only are executed;
- large output is truncated and says so.
"""

from __future__ import annotations

import fnmatch
import os
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema

from agent.execution.application.ports import ToolInputError, ToolSpec
from agent.execution.domain.values import ToolCall, ToolResult
from agent.governance.application.authorizer import AccessRequest
from agent.integration.infrastructure.redaction import safe_env
from agent.shared.identifiers import InvalidIdentifier, TicketId
from agent.workflow.application.ports import DocsPlatformPort, TicketNotFound, TicketPlatformPort

SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache"}


@dataclass(frozen=True, slots=True)
class _Tool:
    name: str
    description: str
    schema: dict[str, Any]
    effect: str


def _obj(props: dict[str, Any], required: Sequence[str]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


_PATH = {"type": "string", "minLength": 1, "maxLength": 1000}
_TICKET = {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9]*-[0-9]+$"}

TOOLS: dict[str, _Tool] = {
    t.name: t
    for t in (
        _Tool(
            "read_file",
            "Baca isi berkas teks di workspace (path relatif).",
            _obj({"path": _PATH}, ["path"]),
            "read",
        ),
        _Tool(
            "list_dir",
            "Daftar isi folder di workspace (path relatif, default '.').",
            _obj({"path": _PATH}, []),
            "read",
        ),
        _Tool(
            "search_text",
            "Cari teks literal (bukan regex) di berkas teks di bawah path.",
            _obj(
                {
                    "text": {"type": "string", "minLength": 2, "maxLength": 200},
                    "path": _PATH,
                    "max_results": {"type": "integer", "minimum": 1, "maximum": 200},
                },
                ["text"],
            ),
            "read",
        ),
        _Tool(
            "write_file",
            "Tulis berkas teks di workspace (menimpa isi lama).",
            _obj({"path": _PATH, "content": {"type": "string", "maxLength": 500_000}}, ["path", "content"]),
            "write",
        ),
        _Tool(
            "run_command",
            "Jalankan perintah dari allowlist role ini (argv, tanpa shell).",
            _obj(
                {
                    "argv": {
                        "type": "array",
                        "items": {"type": "string", "maxLength": 500},
                        "minItems": 1,
                        "maxItems": 50,
                    }
                },
                ["argv"],
            ),
            "command",
        ),
        _Tool(
            "ticket_read",
            "Baca tiket dari platform tiket.",
            _obj({"ticket_id": _TICKET}, ["ticket_id"]),
            "ticket_read",
        ),
        _Tool(
            "ticket_update",
            "Komentari tiket dan/atau geser statusnya (Todo, In Progress, Ready To Review).",
            {
                **_obj(
                    {
                        "ticket_id": _TICKET,
                        "comment": {"type": "string", "minLength": 1, "maxLength": 20_000},
                        "status": {"enum": ["Todo", "In Progress", "Ready To Review"]},
                    },
                    ["ticket_id"],
                ),
                "anyOf": [{"required": ["comment"]}, {"required": ["status"]}],
            },
            "ticket_write",
        ),
        _Tool(
            "docs_publish",
            "Terbitkan laporan ke platform dokumentasi; mengembalikan link.",
            _obj(
                {
                    "kind": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,40}$"},
                    "key": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9_.+-]{0,100}$"},
                    "content": {"type": "string", "minLength": 1, "maxLength": 500_000},
                },
                ["kind", "key", "content"],
            ),
            "write",
        ),
    )
}


def truncate(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit] + f"\n[dipotong oleh runtime: {limit} dari {len(text)} karakter ditampilkan]", True


class ToolRegistry:
    def __init__(
        self,
        *,
        workspace: Path,
        state_dir: Path,
        tickets: TicketPlatformPort,
        docs: DocsPlatformPort,
        read_only_commands: Sequence[Sequence[str]] = (),
        secret_globs: Sequence[str] = (".env", ".env.*", "*.pem", "*.key"),
        max_output_chars: int = 20_000,
        command_timeout: float = 60.0,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self.root = workspace.resolve()
        self.state_dir = state_dir.resolve()
        self.tickets, self.docs = tickets, docs
        self.read_only = tuple(tuple(c) for c in read_only_commands)
        self.secret_globs = tuple(secret_globs)
        self.max_chars = max_output_chars
        self.timeout = command_timeout
        self.runner = runner

    # ---- ToolPort -----------------------------------------------------------------------
    def specs(self, names: Sequence[str]) -> tuple[ToolSpec, ...]:
        unknown = [n for n in names if n not in TOOLS]
        if unknown:
            raise ToolInputError(f"unknown tool(s): {', '.join(unknown)}")
        return tuple(ToolSpec(n, TOOLS[n].description, TOOLS[n].schema) for n in names)

    def describe(self, call: ToolCall) -> AccessRequest:
        tool = TOOLS.get(call.name)
        if tool is None:
            raise ToolInputError(f"unknown tool {call.name}")
        data = call.input
        try:
            jsonschema.validate(data, tool.schema)
        except jsonschema.ValidationError as exc:
            raise ToolInputError(exc.message) from None
        if call.name == "run_command":
            return AccessRequest(call.name, tool.effect, (), tuple(data["argv"]))
        if call.name == "docs_publish":
            target = self.docs_path(data["kind"], data["key"])
            return AccessRequest(call.name, tool.effect, (self._relative(target),))
        if call.name in ("ticket_read", "ticket_update"):
            return AccessRequest(call.name, tool.effect)
        path = self._relative(self.root / data.get("path", "."))
        if self._is_secret(path):
            raise ToolInputError(f"DITOLAK: {path} adalah berkas rahasia dan tidak pernah dibaca/ditulis")
        return AccessRequest(call.name, tool.effect, (path,))

    def execute(self, call: ToolCall, *, dry_run: bool) -> ToolResult:
        self.describe(call)  # validates again; never trust a call that skipped describe
        data = call.input
        try:
            content = getattr(self, f"_{call.name}")(data, dry_run)
        except (OSError, ValueError, TicketNotFound, InvalidIdentifier, subprocess.SubprocessError) as exc:
            return ToolResult(call.call_id, f"GAGAL: {exc}", is_error=True)
        text, cut = truncate(content, self.max_chars)
        return ToolResult(call.call_id, text, truncated=cut)

    # ---- helpers ------------------------------------------------------------------------
    def docs_path(self, kind: str, key: str) -> Path:
        return self.state_dir / "docs" / kind / f"{key}.md"

    def _relative(self, candidate: Path) -> str:
        resolved = Path(os.path.realpath(candidate))
        rel = os.path.relpath(resolved, self.root)
        return rel.replace(os.sep, "/")  # "../x" when outside the workspace: the policy denies it

    def _inside(self, rel: str) -> Path:
        if rel.startswith("..") or os.path.isabs(rel):
            raise ValueError(f"path outside the workspace: {rel}")
        path = (self.root / rel).resolve()
        if path != self.root and self.root not in path.parents:
            raise ValueError(f"path outside the workspace: {rel}")
        return path

    def _is_secret(self, rel: str) -> bool:
        name = rel.rsplit("/", 1)[-1]
        return any(fnmatch.fnmatch(name, g) for g in self.secret_globs)

    def _target(self, data: dict[str, Any]) -> tuple[str, Path]:
        rel = self._relative(self.root / data.get("path", "."))
        return rel, self._inside(rel)

    # ---- executors ----------------------------------------------------------------------
    def _read_file(self, data: dict[str, Any], dry_run: bool) -> str:
        _, path = self._target(data)
        raw = path.read_bytes()
        if b"\x00" in raw[:4096]:
            return f"(berkas biner, {len(raw)} byte, tidak ditampilkan)"
        return raw.decode("utf-8", errors="replace")

    def _list_dir(self, data: dict[str, Any], dry_run: bool) -> str:
        rel, path = self._target(data)
        entries = []
        for child in sorted(path.iterdir()):
            if child.name in SKIP_DIRS or self._is_secret(child.name):
                continue
            entries.append(child.name + ("/" if child.is_dir() else ""))
        return f"{rel}:\n" + "\n".join(entries)

    def _search_text(self, data: dict[str, Any], dry_run: bool) -> str:
        rel, base = self._target(data)
        needle, limit = data["text"], int(data.get("max_results", 50))
        hits: list[str] = []
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(
                d for d in dirnames if d not in SKIP_DIRS and Path(dirpath, d) != self.state_dir
            )
            for name in sorted(filenames):
                if self._is_secret(name):
                    continue
                file = Path(dirpath, name)
                try:
                    lines = file.read_text(encoding="utf-8").splitlines()
                except (UnicodeDecodeError, OSError):
                    continue
                for number, line in enumerate(lines, start=1):
                    if needle in line:
                        hits.append(f"{os.path.relpath(file, self.root)}:{number}: {line.strip()[:300]}")
                        if len(hits) >= limit:
                            return "\n".join(hits) + f"\n[berhenti di {limit} hasil]"
        return "\n".join(hits) or f"tidak ada '{needle}' di {rel}"

    def _write_file(self, data: dict[str, Any], dry_run: bool) -> str:
        rel, path = self._target(data)
        size = len(data["content"].encode("utf-8"))
        if dry_run:
            return f"DRY-RUN: akan menulis {size} byte ke {rel} (tidak ditulis)"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data["content"], encoding="utf-8")
        return f"ditulis {size} byte ke {rel}"

    def _run_command(self, data: dict[str, Any], dry_run: bool) -> str:
        argv = tuple(data["argv"])
        if dry_run and not any(argv[: len(p)] == p for p in self.read_only):
            return f"DRY-RUN: akan menjalankan {' '.join(argv)} (tidak dijalankan)"
        done = self.runner(
            list(argv),
            cwd=self.root,
            env=safe_env(),
            capture_output=True,
            text=True,
            timeout=self.timeout,
            check=False,
        )
        return f"exit {done.returncode}\n--- stdout\n{done.stdout}\n--- stderr\n{done.stderr}"

    def _ticket_read(self, data: dict[str, Any], dry_run: bool) -> str:
        view = self.tickets.read(TicketId.normalize(data["ticket_id"]))
        comments = "\n---\n".join(view.comments) or "(tidak ada)"
        return (
            f"{view.ticket_id} | {view.status}\njudul: {view.title}\n\n{view.body}\n\nkomentar:\n{comments}"
        )

    def _ticket_update(self, data: dict[str, Any], dry_run: bool) -> str:
        ticket_id = TicketId.normalize(data["ticket_id"])
        self.tickets.read(ticket_id)
        done = []
        if dry_run:
            return f"DRY-RUN: {ticket_id} akan diperbarui {sorted(k for k in data if k != 'ticket_id')}"
        if "comment" in data:
            self.tickets.comment(ticket_id, data["comment"])
            done.append("komentar ditambahkan")
        if "status" in data:
            self.tickets.set_status(ticket_id, data["status"])
            done.append(f"status → {data['status']}")
        return f"{ticket_id}: " + ", ".join(done)

    def _docs_publish(self, data: dict[str, Any], dry_run: bool) -> str:
        if dry_run:
            return f"DRY-RUN: laporan {data['kind']}/{data['key']} akan diterbitkan (tidak diterbitkan)"
        return f"diterbitkan: {self.docs.publish(data['kind'], data['key'], data['content'])}"
