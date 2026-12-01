"""Append-only event log per run: ``<state_dir>/runs/<run_id>/events.jsonl``.

Each event is one JSON line, written and fsynced before the loop continues. A line cut off by a
crash (no trailing newline) is ignored on load, so the run resumes from the last complete event and
the interrupted step re-executes.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from pathlib import Path

from agent.execution.domain.events import RunEvent
from agent.execution.domain.values import RunId
from agent.execution.infrastructure.event_codec import CorruptEventLog, decode, encode


class FileRunRepository:
    def __init__(self, state_dir: Path, redact: Callable[[str], str] = lambda s: s) -> None:
        self.root = state_dir / "runs"
        self.redact = redact

    def _log(self, run_id: RunId) -> Path:
        return self.root / run_id.value / "events.jsonl"

    def append(self, run_id: RunId, events: Sequence[RunEvent]) -> None:
        if not events:
            return
        path = self._log(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = "".join(self.redact(json.dumps(encode(e), ensure_ascii=False)) + "\n" for e in events)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(lines)
            fh.flush()
            os.fsync(fh.fileno())

    def load(self, run_id: RunId) -> list[RunEvent]:
        path = self._log(run_id)
        if not path.exists():
            return []
        text = path.read_text(encoding="utf-8")
        complete = text if text.endswith("\n") else text[: text.rfind("\n") + 1]
        events = []
        for number, line in enumerate(complete.splitlines(), start=1):
            try:
                events.append(decode(json.loads(line)))
            except (json.JSONDecodeError, CorruptEventLog) as exc:
                raise CorruptEventLog(f"{path}:{number}: {exc}") from exc
        return events

    def raw_lines(self, run_id: RunId) -> list[dict[str, object]]:
        path = self._log(run_id)
        if not path.exists():
            return []
        return [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.endswith("}")
        ]

    def exists(self, run_id: RunId) -> bool:
        return self._log(run_id).exists()

    def run_ids(self) -> list[RunId]:
        if not self.root.exists():
            return []
        return [RunId(p.name) for p in sorted(self.root.iterdir()) if (p / "events.jsonl").exists()]
