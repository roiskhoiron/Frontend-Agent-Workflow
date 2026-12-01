"""Secrets come from environment variables only and are redacted from everything written to disk
or shown in logs."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping

SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH)", re.I)
MIN_SECRET_LEN = 6


class Redactor:
    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        source = os.environ if env is None else env
        values = {v for k, v in source.items() if SECRET_NAME.search(k) and len(v) >= MIN_SECRET_LEN}
        self._values = sorted(values, key=len, reverse=True)

    def __call__(self, text: str) -> str:
        for value in self._values:
            if value in text:
                text = text.replace(value, "[REDACTED]")
        return text


def safe_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Environment for child processes: secrets removed."""
    source = os.environ if env is None else env
    return {k: v for k, v in source.items() if not SECRET_NAME.search(k)}
