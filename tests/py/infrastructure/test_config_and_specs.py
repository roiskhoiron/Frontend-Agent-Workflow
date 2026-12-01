from __future__ import annotations

from pathlib import Path

import pytest

from agent.integration.infrastructure.config import ConfigError, load_config
from agent.workflow.infrastructure.spec_catalog import FileSpecCatalog, SpecError

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "config" / "runtime.yaml"


def test_repository_config_loads() -> None:
    cfg = load_config(CONFIG)
    assert cfg.workspace == ROOT and cfg.state_dir == ROOT / ".agent"
    assert cfg.model.provider == "anthropic" and cfg.model.api_key_env == "ANTHROPIC_API_KEY"
    assert set(cfg.settings.policies) >= {"spv", "validator", "coder", "qa", "release"}
    assert cfg.flow_roles["develop-tiket"][1]["implement-tdd"] == "coder"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("version: 1\nmodel: [", "invalid YAML"),
        ("version: 2", "version"),
        (
            CONFIG.read_text().replace("api_key_env: ANTHROPIC_API_KEY", "api_key_env: sk-ant-xxx"),
            "model.api_key_env",
        ),
        (CONFIG.read_text() + "\nsurprise: 1\n", "'surprise'"),
        (CONFIG.read_text().replace("base_url: https://", "base_url: http://"), "model.base_url"),
    ],
)
def test_invalid_config_names_file_and_field(tmp_path: Path, text: str, expected: str) -> None:
    path = tmp_path / "runtime.yaml"
    path.write_text(text)
    with pytest.raises(ConfigError) as err:
        load_config(path)
    assert str(path) in str(err.value) and expected in str(err.value)


def test_missing_config_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="file not found"):
        load_config(tmp_path / "nope.yaml")


def test_real_specs_load_into_the_catalog() -> None:
    catalog = FileSpecCatalog(ROOT, load_config(CONFIG).flow_roles)
    assert len(catalog.roles()) == 15 and len(catalog.skills()) == 34 and len(catalog.flows()) == 5
    validate = [s.skill for s in catalog.flows()["validate-tiket"].steps]
    assert validate == [
        "setup-board",
        "setup-docs",
        "read-ticket",
        "sync-docs",
        "reproduce-browser",
        "check-contract",
        "find-related",
        "write-report",
        "post-decision",
    ]
    develop = catalog.flows()["develop-tiket"]
    assert "check-a11y" in [s.skill for s in develop.steps]  # digits in skill names are parsed
    assert {s.skill: s.role.value for s in develop.steps}["review-code"] == "reviewer"
    assert "rules.md" in catalog.shared_docs()
    assert "Kamu **Validator**" in catalog.roles()["validator"].instructions


def write_spec(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def minimal_specs(root: Path) -> None:
    write_spec(root, "agents/validator.md", "---\nname: validator\ndescription: v\n---\nKamu Validator.\n")
    write_spec(root, "skills/read-ticket/SKILL.md", "---\nname: read-ticket\ndescription: r\n---\nBaca.\n")
    write_spec(
        root, "skills/mini/SKILL.md", "---\nname: mini\ndescription: m\n---\n## Langkah\n1. `/read-ticket`\n"
    )
    write_spec(root, "skills/_shared/rules.md", "aturan")


def test_spec_errors_are_clear(tmp_path: Path) -> None:
    minimal_specs(tmp_path)
    catalog = FileSpecCatalog(tmp_path, {"mini": ("validator", {})})
    assert [s.skill for s in catalog.flows()["mini"].steps] == ["read-ticket"]

    write_spec(tmp_path, "agents/qa.md", "no frontmatter")
    with pytest.raises(SpecError, match=r"qa\.md: missing YAML frontmatter"):
        FileSpecCatalog(tmp_path, {"mini": ("validator", {})}).roles()
    write_spec(tmp_path, "agents/qa.md", "---\nname: tester\ndescription: x\n---\nbody")
    with pytest.raises(SpecError, match="differs from the file name"):
        FileSpecCatalog(tmp_path, {"mini": ("validator", {})}).roles()


def test_flow_config_must_match_the_specs(tmp_path: Path) -> None:
    minimal_specs(tmp_path)
    with pytest.raises(SpecError, match=r"has no SKILL\.md"):
        FileSpecCatalog(tmp_path, {"ghost": ("validator", {})}).flows()
    with pytest.raises(SpecError, match="names skills not in the flow"):
        FileSpecCatalog(tmp_path, {"mini": ("validator", {"write-report": "spv"})}).flows()
    write_spec(tmp_path, "skills/mini/SKILL.md", "---\nname: mini\ndescription: m\n---\nno steps here\n")
    with pytest.raises(SpecError, match="no '## Langkah' section"):
        FileSpecCatalog(tmp_path, {"mini": ("validator", {})}).flows()
