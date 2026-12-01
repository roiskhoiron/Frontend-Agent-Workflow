"""Loads and validates config/runtime.yaml. Errors name the file and the exact field."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from agent.execution.application.loop import LoopLimits
from agent.governance.application.authorizer import PolicyConfig
from agent.workflow.application.ports import RuntimeSettings


class ConfigError(ValueError):
    pass


_STR_LIST = {"type": "array", "items": {"type": "string"}}
_ARGV_LIST = {"type": "array", "items": {"type": "array", "items": {"type": "string"}, "minItems": 1}}

SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["version", "model", "workspace", "state_dir", "limits", "flows", "roles"],
    "patternProperties": {"^x-": {}},
    "additionalProperties": False,
    "properties": {
        "version": {"const": 1},
        "model": {
            "type": "object",
            "required": ["provider", "name", "api_key_env"],
            "additionalProperties": False,
            "properties": {
                "provider": {"type": "string"},
                "name": {"type": "string", "minLength": 1},
                "api_key_env": {"type": "string", "pattern": "^[A-Z_][A-Z0-9_]*$"},
                "base_url": {"type": "string", "pattern": "^https://"},
                "timeout_seconds": {"type": "number", "exclusiveMinimum": 0},
                "max_retries": {"type": "integer", "minimum": 0, "maximum": 10},
                "max_tokens_per_turn": {"type": "integer", "minimum": 1},
                "price_per_mtok": {
                    "type": "object",
                    "required": ["input", "output"],
                    "properties": {"input": {"type": "number"}, "output": {"type": "number"}},
                },
            },
        },
        "network": {
            "type": "object",
            "properties": {"allow_hosts": _STR_LIST},
            "additionalProperties": False,
        },
        "workspace": {"type": "string"},
        "state_dir": {"type": "string"},
        "limits": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                k: {"type": "integer", "minimum": 1}
                for k in ("max_steps", "token_limit", "retry_limit", "context_char_limit", "max_denials")
            },
        },
        "tools": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "max_output_chars": {"type": "integer", "minimum": 100},
                "command_timeout_seconds": {"type": "number", "exclusiveMinimum": 0},
                "read_only_commands": _ARGV_LIST,
                "secret_globs": _STR_LIST,
            },
        },
        "shared_docs": {"type": "object", "properties": {"always": _STR_LIST}, "additionalProperties": False},
        "flows": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": {
                "type": "object",
                "required": ["role"],
                "additionalProperties": False,
                "properties": {
                    "role": {"type": "string"},
                    "skills": {"type": "object", "additionalProperties": {"type": "string"}},
                },
            },
        },
        "roles": {
            "type": "object",
            "additionalProperties": {
                "type": "object",
                "required": ["tools"],
                "additionalProperties": False,
                "properties": {
                    "tools": _STR_LIST,
                    "read": _STR_LIST,
                    "write": _STR_LIST,
                    "commands": _ARGV_LIST,
                    "write_requires_approval": {"type": "boolean"},
                    "approval_required_tools": _STR_LIST,
                },
            },
        },
    },
}


@dataclass(frozen=True, slots=True)
class ModelConfig:
    provider: str
    name: str
    api_key_env: str
    base_url: str = "https://api.anthropic.com"
    timeout_seconds: float = 120.0
    max_retries: int = 3
    max_tokens_per_turn: int = 4096
    price_input_per_mtok: float = 0.0
    price_output_per_mtok: float = 0.0


DEFAULT_SECRET_GLOBS = (".env", ".env.*", "*.pem", "*.key")


@dataclass(frozen=True, slots=True)
class ToolsConfig:
    max_output_chars: int = 20_000
    command_timeout_seconds: float = 60.0
    read_only_commands: tuple[tuple[str, ...], ...] = ()
    secret_globs: tuple[str, ...] = DEFAULT_SECRET_GLOBS


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    path: Path
    workspace: Path
    state_dir: Path
    model: ModelConfig
    allow_hosts: tuple[str, ...]
    settings: RuntimeSettings
    limits: LoopLimits
    tools: ToolsConfig
    flow_roles: dict[str, tuple[str, dict[str, str]]] = field(default_factory=dict)


def load_config(path: Path, *, workspace_override: Path | None = None) -> RuntimeConfig:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{path}: file not found") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML: {exc}") from None
    validator = jsonschema.Draft202012Validator(SCHEMA)
    errors = sorted(validator.iter_errors(raw), key=lambda e: list(e.absolute_path))
    if errors:
        lines = [
            f"{path}: {'.'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}" for e in errors
        ]
        raise ConfigError("\n".join(lines))

    base = path.resolve().parent.parent if path.parent.name == "config" else path.resolve().parent
    workspace = (workspace_override or (base / raw["workspace"])).resolve()
    m = raw["model"]
    price = m.get("price_per_mtok", {"input": 0.0, "output": 0.0})
    model = ModelConfig(
        provider=m["provider"],
        name=m["name"],
        api_key_env=m["api_key_env"],
        base_url=m.get("base_url", "https://api.anthropic.com"),
        timeout_seconds=float(m.get("timeout_seconds", 120)),
        max_retries=int(m.get("max_retries", 3)),
        max_tokens_per_turn=int(m.get("max_tokens_per_turn", 4096)),
        price_input_per_mtok=float(price["input"]),
        price_output_per_mtok=float(price["output"]),
    )
    lim = raw["limits"]
    t = raw.get("tools", {})
    policies = {
        role: PolicyConfig(
            allowed_tools=tuple(spec["tools"]),
            read_paths=tuple(spec.get("read", ())),
            write_paths=tuple(spec.get("write", ())),
            command_allowlist=tuple(tuple(c) for c in spec.get("commands", ())),
            write_requires_approval=bool(spec.get("write_requires_approval", True)),
            approval_required_tools=tuple(spec.get("approval_required_tools", ("ticket_update",))),
        )
        for role, spec in raw["roles"].items()
    }
    return RuntimeConfig(
        path=path,
        workspace=workspace,
        state_dir=(workspace / raw["state_dir"]).resolve(),
        model=model,
        allow_hosts=tuple(raw.get("network", {}).get("allow_hosts", ())),
        settings=RuntimeSettings(
            max_steps=int(lim.get("max_steps", 20)),
            token_limit=int(lim.get("token_limit", 200_000)),
            retry_limit=int(lim.get("retry_limit", 2)),
            always_shared=tuple(raw.get("shared_docs", {}).get("always", ("rules.md",))),
            policies=policies,
        ),
        limits=LoopLimits(
            max_tokens_per_turn=model.max_tokens_per_turn,
            context_char_limit=int(lim.get("context_char_limit", 120_000)),
            max_denials=int(lim.get("max_denials", 3)),
        ),
        tools=ToolsConfig(
            max_output_chars=int(t.get("max_output_chars", 20_000)),
            command_timeout_seconds=float(t.get("command_timeout_seconds", 60)),
            read_only_commands=tuple(tuple(c) for c in t.get("read_only_commands", ())),
            secret_globs=tuple(t.get("secret_globs", DEFAULT_SECRET_GLOBS)),
        ),
        flow_roles={name: (f["role"], dict(f.get("skills", {}))) for name, f in raw["flows"].items()},
    )
