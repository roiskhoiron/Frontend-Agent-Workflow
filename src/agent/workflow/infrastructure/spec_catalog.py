"""Reads roles, skills and flows from the existing spec files. Nothing is hardcoded here.

- ``agents/<name>.md``          → Role (frontmatter ``name``, ``description``, ``model``; body = instructions)
- ``skills/<name>/SKILL.md``    → Skill (frontmatter ``name``, ``description``; body = procedure)
- ``skills/_shared/*.md``       → shared docs, by file name
- flow skills (the names in config ``flows``) → SkillFlow: the internal skills referenced as ``/name``
  in the flow's "## Langkah" section, in order of first appearance; the role per skill comes from
  config ``flows.<flow>.role`` / ``flows.<flow>.skills``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import cached_property
from pathlib import Path

import yaml

from agent.shared.identifiers import RoleName
from agent.workflow.domain.spec import FlowStep, Role, Skill, SkillFlow

_REF = re.compile(r"(?<![\w./-])/([a-z][a-z0-9-]*)")


class SpecError(ValueError):
    pass


def split_frontmatter(path: Path) -> tuple[dict[str, object], str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise SpecError(f"{path}: missing YAML frontmatter (file must start with ---)")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise SpecError(f"{path}: frontmatter is not closed with ---")
    try:
        meta = yaml.safe_load(text[4:end]) or {}
    except yaml.YAMLError as exc:
        raise SpecError(f"{path}: invalid frontmatter: {exc}") from None
    if not isinstance(meta, dict):
        raise SpecError(f"{path}: frontmatter must be a mapping")
    return meta, text[end + 5 :]


def _text(meta: Mapping[str, object], key: str, path: Path) -> str:
    value = meta.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SpecError(f"{path}: frontmatter field '{key}' is missing or empty")
    return value


def langkah_section(body: str, path: Path) -> str:
    match = re.search(r"^## Langkah[^\n]*\n(.*?)(?=^## |\Z)", body, flags=re.M | re.S)
    if not match:
        raise SpecError(f"{path}: flow has no '## Langkah' section")
    return match.group(1)


class FileSpecCatalog:
    def __init__(self, root: Path, flow_roles: Mapping[str, tuple[str, Mapping[str, str]]]) -> None:
        self.root = root
        self.flow_roles = flow_roles

    @cached_property
    def _roles(self) -> dict[str, Role]:
        roles: dict[str, Role] = {}
        for path in sorted((self.root / "agents").glob("*.md")):
            meta, body = split_frontmatter(path)
            name = _text(meta, "name", path)
            if name != path.stem:
                raise SpecError(f"{path}: frontmatter name '{name}' differs from the file name")
            model = meta.get("model")
            roles[name] = Role(
                RoleName(name), _text(meta, "description", path), body, str(model) if model else None
            )
        return roles

    @cached_property
    def _skills(self) -> dict[str, Skill]:
        skills: dict[str, Skill] = {}
        for path in sorted((self.root / "skills").glob("*/SKILL.md")):
            if path.parent.name == "_shared":
                continue
            meta, body = split_frontmatter(path)
            name = _text(meta, "name", path)
            if name != path.parent.name:
                raise SpecError(f"{path}: frontmatter name '{name}' differs from the folder name")
            skills[name] = Skill(name, _text(meta, "description", path), body)
        return skills

    @cached_property
    def _flows(self) -> dict[str, SkillFlow]:
        flows: dict[str, SkillFlow] = {}
        flow_names = set(self.flow_roles)
        for name, (default_role, per_skill) in self.flow_roles.items():
            path = self.root / "skills" / name / "SKILL.md"
            if name not in self._skills:
                raise SpecError(f"{path}: flow '{name}' from config has no SKILL.md")
            section = langkah_section(self._skills[name].procedure, path)
            order: list[str] = []
            for ref in _REF.findall(section):
                if ref in self._skills and ref not in flow_names and ref not in order:
                    order.append(ref)
            unknown = set(per_skill) - set(order)
            if unknown:
                raise SpecError(f"config flows.{name}.skills names skills not in the flow: {sorted(unknown)}")
            steps = tuple(FlowStep(skill, RoleName(per_skill.get(skill, default_role))) for skill in order)
            if not steps:
                raise SpecError(f"{path}: no internal skill referenced in '## Langkah'")
            flows[name] = SkillFlow(name, self._skills[name].description, steps)
        return flows

    @cached_property
    def _shared(self) -> dict[str, str]:
        folder = self.root / "skills" / "_shared"
        return {p.name: p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.md"))}

    def roles(self) -> Mapping[str, Role]:
        return self._roles

    def skills(self) -> Mapping[str, Skill]:
        return {k: v for k, v in self._skills.items() if k not in self.flow_roles}

    def flows(self) -> Mapping[str, SkillFlow]:
        return self._flows

    def shared_docs(self) -> Mapping[str, str]:
        return self._shared
