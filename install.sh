#!/usr/bin/env bash
# The harness installer moved to adapters/harness/install.sh (optional: only needed to use the specs
# inside a coding agent such as Claude Code, Codex, Gemini CLI, Copilot, Cursor or OpenCode).
# This stub keeps existing instructions working. The agentic runtime (`agent` command) needs neither.
exec bash "$(cd "$(dirname "$0")" && pwd -P)/adapters/harness/install.sh" "$@"
