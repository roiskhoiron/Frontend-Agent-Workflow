"""Domain unit tests: pure objects only. No network, no filesystem, no model mocks."""

from datetime import UTC, datetime, timedelta

import pytest

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def at(seconds: int) -> datetime:
    return T0 + timedelta(seconds=seconds)


@pytest.fixture
def t0() -> datetime:
    return T0
