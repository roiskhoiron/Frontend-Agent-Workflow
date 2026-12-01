# Agentic runtime migration plan (agentic-1.0)

Goal: turn this spec-only kit into a self-contained runtime (`src/agent/`, Python) that reaches the
model only through `ModelPort` and loads the existing specs as configuration. Branch: `develop`.

Progress log (updated at the end of every phase, so work can resume from here):

| Phase | Status | Notes |
|---|---|---|
| 0 Audit, language, plan | done (approved 2026-12-01 with the proposed defaults) | this document, `glossary.md`, `context-map.md` |
| 1 Domain model | done | Run (event-sourced), Step, value objects; PermissionPolicy, Gate, Approval; Epic, Ticket, Role, SkillFlow, Skill, Handoff; 89 unit + architecture tests |
| 2 Application layer | done | ports; agent loop (`execution/application/loop.py`); ExecutionService; WorkflowService (RunEpic, RunTicket, ResumeRun, ApproveGate, RejectGate, ValidateConfig); 125 tests total |
| 3 Infrastructure | done | spec catalog + `config/runtime.yaml`; file event log; epic store; local ticket/docs; tools; Anthropic adapter |
| 4 Interface, observability, evals | done | `agent` CLI; JSON-lines logs + summary; 9 evals; CI workflow; 182 Python tests |
| 5 Docs, release | done | `runtime.md`, `known-gaps.md`, harness files → `adapters/harness/` (stubs at old paths), README, CHANGELOG |

## Acceptance criteria (checked 2026-12-01, all commands run locally)
| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | `agent validate-config` passes on the existing specs | pass | `config valid: 15 roles, 34 skills, 5 flows, 15 policies` |
| 2 | ruff, mypy, import-linter, unit tests, evals pass locally | pass | ruff clean; mypy strict 0 issues (53 files); 5 contracts kept; 184 pytest passed; 9/9 evals |
| 3 | Domain tests run with no network, no filesystem, no model mocks | pass | `tests/py/unit` imports only domain + datetime + pytest; 75 passed under an audit hook that fails on file/socket/process access (0 events) |
| 4 | Full flow end to end in dry-run with the fake model, gate pause, approval, resume | pass | `tests/py/interfaces/test_cli_e2e.py` (all 9 steps of `validate-tiket`), also run by hand from a fresh clone |
| 5 | No import of / call to Claude Code or an agent framework in `src/` | pass | `tests/py/architecture/test_no_harness.py` |
| 6 | Provider SDK types only in integration/infrastructure | pass | import-linter contract + AST test; `anthropic` imported only in `anthropic_model.py` |
| 7 | Swapping the provider = config change + one adapter | pass | `PROVIDERS` map in `interfaces/cli/bootstrap.py`; see `runtime.md` → Extend it |
| 8 | No secrets, logs or state files tracked | pass | `.gitignore` covers `.agent/`, `.env*`, `*.log`; `git ls-files` has none |
| 9 | Glossary terms match the names in code | pass | `tests/py/architecture/test_domain_rules.py` (both directions for the domain, every glossary name exists in `src/`) |
| 10 | `docs/known-gaps.md` is honest and complete | pass (self-assessed) | review it; reviewers are welcome to add gaps |

## 1. Repository map and classification

108 tracked files on `develop` at `b2de484`.

**SPEC** = stays as Markdown and is loaded by the runtime. **HARNESS-DEPENDENT** = assumes Claude
Code / Orca / MCP / slash commands. Most spec files are both: their *content* is the source of
truth, but some *instructions inside them* name harness features. The runtime loads them as text
and replaces the harness feature as listed.

| Files | Count | Class | Harness dependency → runtime replacement |
|---|---|---|---|
| `skills/{validate-tiket,develop-tiket,rilis-tiket,branch-manager,audit-issue}/SKILL.md` | 5 | SPEC (flows) + harness refs | Slash commands → `agent run <flow> <KODE>`; "tool Skill" → orchestrator injects the skill body into the role's context; teammate / tool Agent / SendMessage / `--tim` → sequential role dispatch by the orchestrator (parallel = known gap); Orca `$ORCA_WORKTREE_ID` → workspace path from config |
| `skills/<internal>/SKILL.md` | 34 | SPEC (skills) | Same slash-command and Skill-tool replacement; MCP Atlassian / Claude Docs calls → `TicketPlatformPort` / `DocsPlatformPort` (local file adapters in 1.0); `gh`/`glab`/deploy CLIs → `run_command` allowlist (mostly not allowlisted in 1.0) |
| `agents/*.md` | 15 | SPEC (roles) | Frontmatter is the Claude Code subagent format: `name`, `description` used; `model` kept as a hint (no routing in 1.0); `tools` replaced by `PermissionPolicy` from `config/runtime.yaml` |
| `skills/_shared/{rules,board,browser,credentials,deploy-release,design-input,report-format}.md` | 7 | SPEC (shared rules) | `rules.md` describes Orca, teammates, guard hook, locks → loaded as prompt text; the enforceable subset becomes `PermissionPolicy` + `Gate` |
| `hooks/guard-frontend.sh`, `hooks/guard-adapter.sh` | 2 | HARNESS-DEPENDENT | PreToolUse hook protocol of Claude Code / Codex / Gemini / Copilot / Cursor → replaced inside the runtime by `governance` (deny-by-default policy checked before every tool call). Kept for harness users |
| `install.sh`, `launchd/*.plist`, `templates/agent-instructions.md` | 3 | HARNESS-DEPENDENT | Installs skills/hooks/instructions into coding agents → not used by the runtime. Kept for harness users (see open question 2) |
| `bin/audit-mode.sh` | 1 | HARNESS-DEPENDENT | Marks a harness process as read-only for the guard → runtime uses a read-only policy profile per run |
| `bin/{lock,port-pick,page-shot.mjs,annotate.py,compare-shot.py,release-trace,manifest-check,housekeeping}` | 8 | SPEC tooling (harness-independent) | Callable from the runtime through `run_command` only if allowlisted in config |
| `templates/env.agent.local` | 1 | SPEC (config template) | Credentials stay in env vars; runtime reads secrets from the environment only |
| `tests/*.sh` | 26 | tests of the shell kit | Keep; CI runs them next to the Python checks |
| `docs/*.md`, `README.md` | 9 | docs | Updated in Phase 5 |

**MISSING** (required by the runtime, absent today):
1. Machine-readable runtime config: provider + model, budgets (max steps, tokens), per-role `PermissionPolicy` (tools, path scope, command allowlist, write-requires-approval), step → role mapping for flow tables that have no "Siapa" column, gate kinds, retry limit. → `config/runtime.yaml` (new file; specs untouched).
2. A file format for epics and local tickets/docs (the specs only describe platforms). → `.agent/tickets/<KODE>.json`, `.agent/docs/...`, epic files under `.agent/epics/` (all git-ignored state).
3. Python package, CLI, event-log store, evals, CI workflow.

## 2. Extracted from the specs

- **Roles (15):** spv, planner, validator, pdm, product-designer, contract-runner, hoe, eskalasi, pjm, reviewer, release, coder, qa, auditor, analis.
- **Skill flows (5) and their internal skills (34):**

| Flow | Skills in order | Main role(s) per spec |
|---|---|---|
| validate-tiket | setup-board, setup-docs, read-ticket, sync-docs, reproduce-browser, check-contract, find-related, write-report, post-decision | validator (team mode: pdm, product-designer, contract-runner, hoe, pjm, eskalasi) |
| develop-tiket | setup-board, setup-docs, read-ticket, sync-docs, gate-validation, setup-worktree, matrix-env, write-plan, write-report, open-pr, implement-tdd, mock-api, review-code, test-browser, check-a11y, deploy-preview, post-summary, move-ticket (loops back from review/test to implement-tdd on failure) | spv, contract-runner, planner, release, coder, reviewer, qa ("Siapa" column) |
| rilis-tiket | setup-board, read-feedback, move-ticket, sync-docs, matrix-env, deploy-variant, post-summary, audit-pr (order as written; the flow **branches** on the feedback class: rejected → move-ticket; deploy request → sync-docs…post-summary; Done → audit-pr) | release |
| branch-manager | setup-board, setup-docs, release-trace, matrix-env, deploy-variant, run-regression, write-release-notes, write-report, prepare-release-pr, tag-release, smoke-live | release, qa |
| audit-issue | split-questions, trace-code, reproduce-browser, compare-attachments, write-report | auditor, analis (read-only) |

- **Approval gates** ("Selalu berhenti dan tanya" + flow gates): ticket platform not recorded (none); deploy to production; start of a hotfix; missing credentials; conflicting hotfixes; endpoint missing/contract mismatch before deploy; deploy lock held; validation gate (never validated / Tidak layak / docs changed); merge of ticket PR, revert PR, release choice (Konfirmasi / Tolak / Ikuti rekomendasi); moving a ticket (status change) and every write outside the role's scope.
- **Handoff artifacts:** `validate/<KODE>/<agen>.md` (temuan), `plan/<KODE>/rencana.md`, `qa/<KODE>/report.md` + screenshots, `qa/<KODE>/matriks-env.md`, `audit/<slug>/laporan.md`, `rilis/<vX.Y.Z>/{trace,regresi,rilis,smoke-live}.md`, plus the published report link and ticket comment.
- **Configured platforms:** ticket platform = **none by default** (`board.md`: ask the user); docs platform default `repo-markdown`. No real API is configured → 1.0 uses local file adapters only (as the mission requires).

## 3. Target structure

```
pyproject.toml                       # package "agent", ruff, mypy, pytest, import-linter
config/runtime.yaml                  # MISSING item 1
src/agent/
  shared/                            # TicketId, RoleName, Clock protocol (minimal)
  workflow/{domain,application,infrastructure}/
  execution/{domain,application,infrastructure}/
  governance/{domain,application}/
  integration/infrastructure/        # model adapter, tools, spec loaders, file repos, local platforms
  interfaces/cli/                    # `agent` command
tests/py/{unit,application,infrastructure}/
evals/                               # per role, fake ModelPort
.github/workflows/ci.yml
```

## 4. Implementation order (each line = one or more small commits, tests green before each)

1. Phase 1: `pyproject.toml` + tooling; shared kernel; execution domain (Run aggregate, Step, value objects, StopReason, events); governance domain (PermissionPolicy, Gate, Approval); workflow domain (Epic, Ticket, Role, SkillFlow, Skill, Handoff); glossary ↔ code test.
2. Phase 2: ports; agent loop (`execution.application`); context trimming; use cases RunTicket, ResumeRun, ApproveGate, RejectGate, RunEpic, ValidateConfig; orchestration with retry → gate; in-memory adapters + scripted fake model.
3. Phase 3: spec loaders + `config/runtime.yaml`; file event-log RunRepository + EpicRepository; local ticket/docs adapters; tools with JSON schema validation and truncation; security (path scope, secret redaction, network allowlist); AnthropicModelAdapter.
4. Phase 4: CLI (`run`, `resume`, `approve`, `reject`, `status`, `logs`, `eval`, `validate-config`; dry-run default); JSON-lines observability + run summary; evals; CI.
5. Phase 5: `docs/runtime.md`, `docs/known-gaps.md`, harness files into `adapters/` (see open question 2), README, CHANGELOG, release.

## 5. Risks
- **Flow tables are prose, not data.** Loader parses the "Langkah" table of each flow SKILL.md; a layout change breaks loading → `validate-config` fails loudly with file + line, and a test pins the parsed order.
- **Flows are not all linear.** `validate-tiket` has conditional steps (bug → reproduce-browser, feature → check-contract); `develop-tiket` loops (review/test fail → implement); `rilis-tiket` branches on the feedback class. 1.0 runs the steps in table order; a role may close a step that does not apply with a `Handoff` of status `skipped` + reason; loops and branches are expressed by the role's handoff (`next_role`) and the retry → gate policy. True branching flows are a known gap.
- **Most skills need real tools** (browser, `gh`, deploy CLIs, platform APIs) that 1.0 does not allow → in 1.0 those flows run end to end only in dry-run with the fake model; real runs stop at `policy_denied` or a gate. Documented in known-gaps.
- **Indonesian specs, English code.** Mitigated by the glossary and a test that every domain class is in it.
- **Prompt injection** through ticket text, files and tool output → everything returned to the model is wrapped as untrusted data; policy is enforced in code, never by the model.
- **Model API details.** The Anthropic adapter uses the official `anthropic` SDK (reason: avoid hand-coding the wire protocol); it is imported only in `integration/infrastructure` and is an optional extra, so tests and CI never need it or the network.

## 6. Assumptions
- Python 3.11+ (3.13 available here). Dependencies: runtime `pyyaml` (read `config/runtime.yaml`, spec frontmatter) and `jsonschema` (validate tool input); optional `anthropic`; dev `pytest`, `ruff`, `mypy`, `import-linter`, `types-PyYAML`.
- One flow step = one role run. 1.0 dispatches roles sequentially (spec "solo" semantics already allowed by `rules.md` for harnesses without subagents).
- Dry-run: write tools and `ticket_update` return what they *would* do; nothing is written outside `.agent/`.
- The end-to-end acceptance flow is `validate-tiket` (shortest complete flow with a gate: moving the ticket needs approval).
- Context trimming in 1.0 drops the oldest tool results to a stub (no model-written summary) and records the count in `StepCompleted`.

## 7. Open questions (need your answer before Phase 1)
1. **Epic ↔ spec term.** Specs have no "Epic" aggregate; the closest is a `--batch` of tickets. OK to define `Epic` = a batch of tickets run under one flow (glossary as written)?
2. **`adapters/claude-code/`.** *(Decided: moved to `adapters/harness/` with forwarding stubs, because they serve seven harnesses.)* The harness files (`install.sh`, `hooks/*`, `templates/agent-instructions.md`, `bin/audit-mode.sh`, `launchd/`) now serve seven harnesses, not only Claude Code, and installed machines point at their current paths (`~/.agent-workflow/frontend-kit/hooks/...`). Moving them breaks existing installs. Proposal: move them to `adapters/harness/` and leave thin forwarding stubs at the old paths for one release — or keep them in place and only mark them optional. Which do you prefer?
3. **Role per flow step.** Only `develop-tiket` has a "Siapa" column. Proposal: the main role per flow from the table above, stored in `config/runtime.yaml` (`validate-tiket` → validator, `rilis-tiket`/`branch-manager` → release with qa for regression/smoke, `audit-issue` → auditor with analis for compare-attachments).
4. **Language of runtime output** (CLI messages, logs): English (matches the mission) or Indonesian (matches the specs and README)? Proposal: English for code/logs, Indonesian for anything the runtime writes to tickets/docs (already dictated by `report-format.md`).
5. **Default model id** in `config/runtime.yaml`: proposal `claude-opus-5-5` with provider `anthropic`; any other?
