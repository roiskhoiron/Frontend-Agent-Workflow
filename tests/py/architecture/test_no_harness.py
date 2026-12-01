"""Acceptance 5 and 6: no agent harness or framework in src/; provider SDK only in the adapter."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "agent"
FRAMEWORKS = {
    "claude_agent_sdk",
    "claude_code_sdk",
    "claude_code",
    "langchain",
    "langgraph",
    "autogen",
    "crewai",
    "llama_index",
    "semantic_kernel",
    "smolagents",
    "openai_agents",
    "agents",
}
PROVIDER_SDKS = {"anthropic", "openai", "google", "cohere", "mistralai"}
ADAPTER = SRC / "integration" / "infrastructure" / "anthropic_model.py"


def imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_no_agent_framework_or_harness_in_src() -> None:
    for path in SRC.rglob("*.py"):
        assert not imports(path) & FRAMEWORKS, path
        text = path.read_text()
        for marker in ("claude -p", "ClaudeSDKClient", 'subprocess.run(["claude"'):
            assert marker not in text, f"{path}: {marker}"


def test_provider_sdk_only_in_the_adapter() -> None:
    for path in SRC.rglob("*.py"):
        if path != ADAPTER:
            assert not imports(path) & PROVIDER_SDKS, path
