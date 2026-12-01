# Harness adapter (optional)

The agentic runtime (`agent` command, `src/agent/`) does **not** need anything in this folder. These
files are only for people who want to use the same specs *inside* a coding agent instead of the runtime:
Claude Code, OpenAI Codex, Gemini CLI, GitHub Copilot, Cursor, OpenCode, or any agent that reads
`AGENTS.md` and `.agents/skills`.

| File | Purpose |
|---|---|
| `install.sh` | Links the skills (and, for Claude Code, the roles) into the chosen agent, globally or per project, and wires the guard into that agent's pre-tool hook. Run `./install.sh --help`. |
| `hooks/guard-frontend.sh` | The guard (PreToolUse hook protocol): blocks pushes outside `origin`, protected-branch force pushes, `rm -r` outside the project, ticket status changes outside `board-status.json`, closing issues, edits in the primary worktree, and every write in audit mode. |
| `hooks/guard-adapter.sh` | Translates Codex / Gemini CLI / Copilot / Cursor hook payloads into the guard's format. |
| `templates/agent-instructions.md` | The block appended once to `CLAUDE.md` / `AGENTS.md` / `GEMINI.md`. |
| `launchd/` | macOS schedule for `bin/housekeeping.sh`. |

The old paths (`./install.sh`, `hooks/guard-frontend.sh`, `hooks/guard-adapter.sh`) are forwarding
stubs so machines installed before the move keep working; re-running the installer points them here.
In the runtime, the same rules are enforced by `src/agent/governance` (deny-by-default policy per role)
before every tool call, so no hook is needed.
