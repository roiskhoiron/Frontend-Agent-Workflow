"""Base type for domain events. Every event carries the time it happened, passed in by the caller."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class DomainEvent:
    at: datetime

    @property
    def name(self) -> str:
        return type(self).__name__
