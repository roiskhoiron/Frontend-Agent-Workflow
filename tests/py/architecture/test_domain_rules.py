"""Architecture checks over the source tree (these tests read files; the domain tests do not)."""

from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

import pytest

import agent.execution.domain.events
import agent.execution.domain.run
import agent.execution.domain.step
import agent.execution.domain.values
import agent.governance.domain.gate
import agent.governance.domain.policy
import agent.shared.clock
import agent.shared.events
import agent.shared.identifiers
import agent.workflow.domain.epic
import agent.workflow.domain.handoff
import agent.workflow.domain.spec

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "agent"
DOMAIN_DIRS = [SRC / "shared", *(SRC / ctx / "domain" for ctx in ("workflow", "execution", "governance"))]
FORBIDDEN_MODULES = {
    "os",
    "io",
    "pathlib",
    "subprocess",
    "socket",
    "shutil",
    "urllib",
    "http",
    "time",
    "random",
    "requests",
    "yaml",
    "jsonschema",
    "anthropic",
    "tempfile",
    "glob",
}
FORBIDDEN_CALLS = {"open", "print", "input", "now", "utcnow", "today", "time"}
DOMAIN_MODULES = [
    agent.execution.domain.events,
    agent.execution.domain.run,
    agent.execution.domain.step,
    agent.execution.domain.values,
    agent.governance.domain.gate,
    agent.governance.domain.policy,
    agent.workflow.domain.epic,
    agent.workflow.domain.handoff,
    agent.workflow.domain.spec,
    agent.shared.clock,
    agent.shared.events,
    agent.shared.identifiers,
]


def domain_files() -> list[Path]:
    return sorted(p for d in DOMAIN_DIRS for p in d.rglob("*.py"))


@pytest.mark.parametrize("path", domain_files(), ids=lambda p: str(p.relative_to(SRC)))
def test_domain_does_no_io(path: Path) -> None:
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [(node.module or "").split(".")[0]]
        else:
            names = []
        assert not FORBIDDEN_MODULES & set(names), f"{path.name}: imports {names}"
        if isinstance(node, ast.Call):
            func = node.func
            name = (
                func.id
                if isinstance(func, ast.Name)
                else func.attr
                if isinstance(func, ast.Attribute)
                else ""
            )
            assert name not in FORBIDDEN_CALLS, f"{path.name}:{node.lineno}: calls {name}()"


def glossary_names() -> set[str]:
    text = (ROOT / "docs" / "glossary.md").read_text()
    return set(re.findall(r"`([A-Z][A-Za-z]+)`", text))


def domain_classes() -> set[str]:
    names = set()
    for module in DOMAIN_MODULES:
        for name, obj in vars(module).items():
            if inspect.isclass(obj) and obj.__module__ == module.__name__ and not name.startswith("_"):
                names.add(name)
    return names


def test_every_domain_class_is_in_the_glossary() -> None:
    missing = domain_classes() - glossary_names()
    assert not missing, f"add to docs/glossary.md: {sorted(missing)}"


def test_glossary_domain_terms_exist_in_code() -> None:
    text = (ROOT / "docs" / "glossary.md").read_text()
    domain_part = text.split("## Application services")[0]
    named = set(re.findall(r"^\| `([A-Z][A-Za-z]+)`", domain_part, flags=re.M))
    named |= {
        "RunStarted",
        "StepCompleted",
        "GateRequested",
        "GateApproved",
        "GateRejected",
        "HandoffProduced",
        "RunCompleted",
        "RunFailed",
    }
    missing = named - domain_classes()
    assert not missing, f"glossary names without a domain class: {sorted(missing)}"


def test_every_glossary_code_name_is_defined_in_src() -> None:
    text = (ROOT / "docs" / "glossary.md").read_text()
    names = set()
    for line in text.splitlines():
        if line.startswith("| `"):
            first_cell = line.split("|")[1]
            names |= set(re.findall(r"`([A-Z][A-Za-z]+)`", first_cell))
    source = "\n".join(p.read_text() for p in SRC.rglob("*.py"))
    missing = sorted(n for n in names if not re.search(rf"^class {n}\b", source, flags=re.M))
    assert not missing, f"glossary names without a class in src/agent: {missing}"
