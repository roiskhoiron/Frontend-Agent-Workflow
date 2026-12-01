# Agentic runtime (agentic-1.0)

The runtime runs the workflow specs (`agents/`, `skills/`) **without any coding-agent harness**. It owns the
agent loop, the permission checks, the gates and the persistence; the model is reached only through
`ModelPort`. Specs are loaded as configuration and stay the source of truth.

```mermaid
flowchart LR
  CLI[agent CLI] --> WF[workflow: epic → ticket → flow step → role]
  WF --> EX[execution: agent loop]
  EX -->|every tool call| GOV[governance: deny-by-default policy]
  EX --> MP[ModelPort → Anthropic adapter]
  EX --> TP[ToolPort → tools]
  EX --> LOG[(event log .agent/runs)]
  WF --> EP[(epics .agent/epics)]
  TP --> TK[(local tickets/docs .agent/)]
```

## Architecture (DDD)
| Context | Type | Code | Owns |
|---|---|---|---|
| workflow | core | `src/agent/workflow` | Epic → Ticket, Role, SkillFlow → FlowStep, Skill, Handoff; orchestration and the role briefing |
| execution | supporting | `src/agent/execution` | Run → Step (event-sourced), ToolCall, ToolResult, TokenBudget, StopReason; the agent loop |
| governance | supporting | `src/agent/governance` | PermissionPolicy, PathScope, Gate, Approval |
| integration | generic | `src/agent/integration` | Adapters: Anthropic model, tools, config, local platforms, redaction, scripted model |
| interfaces | — | `src/agent/interfaces/cli` | `agent` command, composition root (`bootstrap.py`), eval runner |

Layers inside a context: `interfaces → application → domain`; infrastructure implements the ports of
application. The domain does no I/O. Contexts talk through application services and DTOs, never through
another context's domain. These rules are checked by import-linter (`pyproject.toml`) and by
`tests/py/architecture/`. Full map: [context-map.md](context-map.md); names: [glossary.md](glossary.md).

### The agent loop (`execution/application/loop.py`)
`model → tool_use → policy check → execute → tool_result → record event → repeat` until a `StopReason`:
`completed` (the role called `submit_handoff`), `max_steps`, `token_budget`, `gate_pending`,
`policy_denied` (3 denials in a row by default), `fatal_error` (model error, or no handoff after one reminder).
Every change is appended to `.agent/runs/<run_id>/events.jsonl` before the loop goes on, so a crash
resumes from the last stored event; a step cut off by the crash runs again. Near the context limit the
oldest tool results are replaced by a marker, and the number dropped is recorded on the next step.

### Orchestration (`workflow/application/service.py`)
An epic (one or more tickets, spec `--batch`) runs one flow. For each ticket, each flow step is one role
run, in flow order. A role receives only: its spec, the shared docs its spec or the skill refers to, the
skill procedure, the ticket data (as untrusted data) and the short handoffs of earlier steps of that ticket.
A step that fails, or hands off `blocked`/`failed`, gets a new run until `retry_limit`; then an
**escalation gate** stops that ticket (approve = try again, reject = halt the ticket). Other tickets of
the epic go on.

## Run it

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"                     # add ".[anthropic]" to call the real model
agent validate-config                       # specs + config/runtime.yaml are consistent

# a project to work on, and a local ticket (the ticket platform is a file store in 1.0)
agent --workspace ~/kode/toko-web ticket add WEB-1 "Login gagal di Safari" --body "Tombol tidak merespons"

# dry-run (default) with the scripted model shipped as an example
agent --workspace ~/kode/toko-web --model-script examples/validate-tiket.part1.json run validate-tiket WEB-1
agent --workspace ~/kode/toko-web status                     # shows the pending gate
agent --workspace ~/kode/toko-web approve <gate-id> --by rois --note "ya"
agent --workspace ~/kode/toko-web --model-script examples/validate-tiket.part2.json resume validate-tiket.WEB-1
agent --workspace ~/kode/toko-web logs WEB-1.validate-tiket.s8.r9   # JSON line per event + summary

# the real model: key from the environment only, writes only with --no-dry-run
export ANTHROPIC_API_KEY=...                 # never in a file, never in config
agent --workspace ~/kode/toko-web run validate-tiket WEB-1
```

| Command | Does |
|---|---|
| `validate-config` | Loads every spec and the config; prints every problem (exit 1) or a summary |
| `run <flow> <KODE...> [--epic-id] [--no-dry-run]` | Creates an epic and runs it until done, a gate, or a halt |
| `resume <epic-id or run-id>` | Continues; an approved gate's interrupted step finishes first |
| `approve` / `reject <gate-id> [--by] [--note]` | Records the human decision (then `resume`) |
| `status [epic-id]` | Epics, progress, pending gates |
| `logs <run-id>` | Observability: one JSON line per event (run id, role, tools, input/output summary, duration, tokens, cost estimate) and a summary |
| `eval [--role]` | Role evals in `evals/` with the scripted model |
| `ticket add <KODE> <title>` | Creates a ticket in the local ticket platform |

Global options: `--config`, `--workspace`, `--model-script FILE`, `--json`.
State lives in `<workspace>/.agent/` (git-ignored): `runs/`, `epics/`, `tickets/`, `docs/`.

## Permission model
Deny by default (`governance/domain/policy.py`). Per role in `config/runtime.yaml`:
- `tools`: the only tools the role may call (others are refused before anything runs);
- `read` / `write`: workspace-relative path scopes; paths that resolve outside the workspace
  (including through symlinks) are always denied;
- `commands`: `run_command` argv prefixes (no shell is ever used);
- `write_requires_approval`: every write stops at a gate;
- `approval_required_tools`: those tools always stop at a gate (1.0: `ticket_update`).

Always, whatever the role: files matching `tools.secret_globs` are never read, listed or searched;
child processes get an environment without secret variables; secrets from the environment are redacted
from the event log and errors; the model host must be in `network.allow_hosts`; tool output, file contents
and ticket text reach the model wrapped as `<untrusted_data>` and are never treated as instructions.
In dry-run nothing is written: writes, ticket updates and publishing are simulated; only commands
listed in `tools.read_only_commands` are executed.

## Gate flow
```mermaid
sequenceDiagram
  participant M as Model
  participant L as Agent loop
  participant P as Policy
  participant H as Human (CLI)
  M->>L: tool_use ticket_update
  L->>P: authorize(role, request)
  P-->>L: needs_approval
  L->>L: GateRequested (interrupted step stored)
  L-->>H: stop: gate_pending
  H->>L: agent approve <gate> --by rois
  L->>L: GateApproved
  H->>L: agent resume <epic>
  L->>L: run the approved call, finish the step
  L->>M: tool_result, continue
```
Rejecting gives the model an error result ("DITOLAK oleh manusia") and the run continues without the change.

## Extend it
- **Role:** add `agents/<name>.md` (frontmatter `name`, `description`; body = instructions), give it a
  policy under `roles:` in `config/runtime.yaml`, and map it to flow skills under `flows:`. Run
  `agent validate-config`.
- **Skill / flow:** add `skills/<name>/SKILL.md`; a flow lists its internal skills as `/name` in its
  `## Langkah` section (order of first appearance), and is enabled by an entry under `flows:`.
- **Tool:** add a `_Tool` (name, description, JSON schema, effect) and an `_<name>` executor to
  `integration/infrastructure/tools.py`, cover it in `tests/py/infrastructure/test_tools.py`, then allow it
  per role in the config.
- **Model provider:** write one adapter implementing `ModelPort` (translate `ModelRequest` /
  `ModelResponse`; SDK types stay inside it), register it in `PROVIDERS` in
  `interfaces/cli/bootstrap.py`, set `model.provider` / `model.name` / `network.allow_hosts`. Nothing else changes.
- **Ticket or docs platform:** implement `TicketPlatformPort` / `DocsPlatformPort` and wire it in
  `bootstrap.py` (1.0 ships the local file adapters only).

## Checks
```bash
ruff check src tests/py && ruff format --check src tests/py
mypy && lint-imports && pytest && agent eval && agent validate-config
bash tests/run.sh        # the harness kit (guard, installer, bin scripts); needs jq + Pillow
```
CI runs the same (`.github/workflows/ci.yml`). Not done in 1.0: [known-gaps.md](known-gaps.md).
