"""Clock port: the domain never reads the time itself; callers pass ``at`` explicitly."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...
