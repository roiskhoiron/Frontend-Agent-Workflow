# Changelog

## agentic-1.0 — 2026-12-01

Self-contained agentic runtime for the existing specs. The model is reached only through an API behind
`ModelPort`; the harness (loop, permissions, gates, persistence) is owned by this repository.

### Added
- `src/agent/`: runtime in four bounded contexts (workflow, execution, governance, integration) plus the
  `agent` CLI; DDD layering enforced with import-linter.
- Event-sourced `Run` aggregate; append-only event log per run (`.agent/runs/<run_id>/events.jsonl`);
  resume from the last event after a crash or a gate.
- Agent loop with a deny-by-default permission policy per role, approval gates, handoff schema,
  context trimming, step/token limits and stop reasons.
- Orchestration epic → ticket → flow step → role, with retry then escalation gate; each role gets only
  its own context.
- Spec loader for `agents/`, `skills/`, `skills/_shared/`; `config/runtime.yaml` for what the specs do not
  state in machine-readable form; `agent validate-config`.
- Tools: read_file, list_dir, search_text, write_file, run_command (allowlist), ticket_read,
  ticket_update, docs_publish; JSON-schema validation, workspace scoping, secret files, truncation,
  dry-run by default.
- Anthropic model adapter (host allowlist, timeouts, transient-only retry); local file ticket/docs platforms.
- Observability from the event log (`agent logs`): JSON line per event, token usage, cost estimate, summary.
- Evals per role with a scripted model against the real specs (`agent eval`); CI workflow.
- Docs: `docs/runtime.md`, `docs/known-gaps.md`, `docs/glossary.md`, `docs/context-map.md`,
  `docs/agentic-migration-plan.md`.

### Changed
- Harness-specific files moved to `adapters/harness/` (optional); the old paths are forwarding stubs.
- `README.md`: two ways to use the kit (standalone runtime, or inside a coding agent).

### Not included
See `docs/known-gaps.md` (live-model evals, model routing, vector retrieval, parallel agents, real
ticket/docs platform adapters, browser/git-write/deploy tools).
