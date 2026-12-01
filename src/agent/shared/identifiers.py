"""Identifiers shared by more than one bounded context (shared kernel, kept minimal)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_TICKET = re.compile(r"^[A-Z][A-Z0-9]*-[0-9]+$")
_ROLE = re.compile(r"^[a-z][a-z0-9-]*$")


class InvalidIdentifier(ValueError):
    """Raised when an identifier does not match the format the specs define."""


@dataclass(frozen=True, slots=True)
class TicketId:
    """KODE of a ticket: ``<PREFIX>-<nomor>`` (skills/_shared/board.md, "KODE tiket")."""

    value: str

    def __post_init__(self) -> None:
        if not _TICKET.match(self.value):
            raise InvalidIdentifier(f"KODE tiket harus berbentuk <PREFIX>-<nomor>, bukan {self.value!r}")

    @classmethod
    def normalize(cls, raw: str, prefix: str | None = None) -> TicketId:
        """Accept ``WEB-123``, ``web-123``, ``#123`` or ``123`` (the last two need the board prefix)."""
        text = raw.strip()
        if text.startswith("#") or text.isdigit():
            if not prefix:
                raise InvalidIdentifier(f"{raw!r} butuh prefix KODE dari memory project")
            return cls(f"{prefix.upper()}-{text.lstrip('#')}")
        return cls(text.upper())

    @property
    def number(self) -> int:
        return int(self.value.rsplit("-", 1)[1])

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class RoleName:
    """Name of a role as in ``agents/<name>.md`` (spv, planner, coder, qa, ...)."""

    value: str

    def __post_init__(self) -> None:
        if not _ROLE.match(self.value):
            raise InvalidIdentifier(f"nama role tidak valid: {self.value!r}")

    def __str__(self) -> str:
        return self.value
