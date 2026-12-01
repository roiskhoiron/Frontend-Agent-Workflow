# Glossary (ubiquitous language)

The specs (`skills/`, `agents/`, `skills/_shared/`) are written in Indonesian. Code uses the English
names below. Every code name in this table must exist in `src/agent/` with this meaning, and every
domain class in `src/agent/*/domain/` must appear here (checked by a test once Phase 1 exists).

Legend for **Source**: *spec* = the term exists in the specs; *mission* = named by the runtime
mission brief; *runtime* = new, needed only by the runtime.

## workflow (core domain)

| Code name | Spec term (Indonesian) | Meaning | Source |
|---|---|---|---|
| `Ticket` | tiket | One unit of work on the ticket board, identified by a KODE | spec |
| `TicketId` | KODE (`<PREFIX>-<nomor>`, e.g. `WEB-123`) | Normalized ticket key; GitHub/GitLab `#123` becomes `<PREFIX>-123` (`board.md` → KODE tiket) | spec |
| `TicketStatus` | Todo, In Progress, Ready To Review, Done | Board column. Agents never set `DONE` (only a human does) | spec |
| `Epic` | batch (`--batch`, several KODE in one command) | Group of tickets run together under one plan. The Jira "epic" mentioned in `find-related` is a board concept and is **not** this aggregate | mission (mapped to spec "batch") |
| `Role` | peran / agen (SPV, Planner, Coder, QA, ...) | A persona defined in `agents/<name>.md`: what it may do and must not do | spec |
| `SkillFlow` | skill flow (`/validate-tiket`, `/develop-tiket`, `/rilis-tiket`, `/branch-manager`, `/audit-issue`) | A command; an ordered list of `FlowStep`s | spec |
| `FlowStep` | langkah (row in a flow's "Langkah" table) | One position in a flow: which `Skill` runs and which `Role` runs it | spec |
| `Skill` | skill internal (`/read-ticket`, `/test-browser`, ...) | One task with a single procedure, defined in `skills/<name>/SKILL.md`. Skills never call other skills | spec |
| `Handoff` | laporan, temuan, rencana, Acuan tiket, report.md | Artifact one role produces and the next role consumes: kind, inputs, outputs, status, next role | mission (covers several spec artifacts) |
| `HandoffStatus` | selesai / tidak berlaku / Tertahan / gagal | `done`, `skipped`, `blocked`, `failed`; only `done` and `skipped` advance the flow | spec |
| `TicketStatus` values | Todo, In Progress, Ready To Review, Done | see `TicketStatus` above | spec |
| `WorkflowInvariantViolated` | — | Raised when a command would break an Epic/Ticket invariant | runtime |
| `InvalidHandoff` | — | Raised when a handoff does not follow the handoff schema | runtime |

## execution (supporting)

| Code name | Spec term | Meaning | Source |
|---|---|---|---|
| `Run` | — | One execution of one `Role` on one `FlowStep` of one `Ticket`; aggregate root, persisted as an event log | runtime |
| `RunId` | — | Identifier of a run | runtime |
| `Step` | — | One loop iteration inside a run: a model turn and the tool calls it requested. Not the same as `FlowStep` | runtime |
| `ToolCall` | — | A tool the model asked to call: name + input | runtime |
| `ToolResult` | — | What the tool returned (possibly truncated, flagged as untrusted data) | runtime |
| `TokenBudget` | — | Max tokens a run may spend | runtime |
| `StopReason` | — | Why a run stopped: `completed`, `max_steps`, `token_budget`, `gate_pending`, `policy_denied`, `fatal_error` | mission |
| `Briefing` | brief ("Brief: KODE, ringkasan tiket, ..." in the flows) | System prompt, task message, allowed tool names and handoff schema given to a run; stored in `RunStarted` so a run resumes from its log alone | spec |
| `TokenUsage` | — | Input + output tokens of one model turn | runtime |
| `PartialStep` | — | A model turn interrupted by a gate: tool calls answered so far + the pending call | runtime |
| `RunStatus` | — | `running`, `awaiting_gate`, `completed`, `failed` | runtime |
| `GateDecision` | jawaban "ya" / tolak | How the run's pending gate was decided: `approved` or `rejected` | spec |
| `RunInvariantViolated` | — | Raised when a command would break a Run invariant | runtime |

## governance (supporting)

| Code name | Spec term | Meaning | Source |
|---|---|---|---|
| `PermissionPolicy` | pagar (guard), "Tidak boleh" per role, mode audit | Deny-by-default rules per role: allowed tools, path scope, command allowlist, writes that need approval | spec |
| `PathScope` | worktree tiket, folder kerja `/tmp/...` | Directories a role may read or write | spec |
| `Gate` | berhenti dan tanya, gerbang validasi, izin | A point where a human must decide before work continues | spec |
| `GateKind` | e.g. deploy production, merge PR, unknown ticket platform, write outside scope | Why the gate exists | spec |
| `Approval` | jawaban "ya" / Tolak | A human decision on a gate: approved or rejected, by whom, when | spec |
| `GateStatus` | — | `pending`, `approved`, `rejected` | runtime |
| `GateAlreadyDecided` | — | Raised when a decided gate is decided again | runtime |
| `ToolRequest` | — | What a tool call would do in workspace terms (tool, effect, paths, command), described by the tool adapter for the policy | runtime |
| `ToolEffect` | — | `read`, `write`, `command`, `ticket_read`, `ticket_write`, `handoff` | runtime |
| `Decision`, `Verdict` | diblokir / boleh / berhenti dan tanya | Result of a policy check: `allow`, `deny`, `needs_approval` + reason | spec |

## Spec vocabulary not modeled as code in 1.0
Layak / Layak dengan catatan / Tidak layak (validation decision), Lulus / Gagal / Tertahan (test
outcome), `--solo` / `--tim` (dispatch mode), Matriks env, Acuan tiket. They appear in the specs and in
the handoff text the roles write; the runtime does not branch on them (see `known-gaps.md`).

## Shared kernel
| Code name | Meaning |
|---|---|
| `DomainEvent` | Base of every domain event; carries `at` (time passed in by the caller) |
| `InvalidIdentifier` | Raised for a malformed `TicketId` or `RoleName` |
| `RoleName` | Name of a role (`agents/<name>.md`) |

## Domain events

`RunStarted`, `StepCompleted`, `GateRequested`, `GateApproved`, `GateRejected`, `HandoffProduced`,
`RunCompleted`, `RunFailed` (mission). Spec equivalents: "lapor ke SPV" ≈ `HandoffProduced`,
"tanya user" ≈ `GateRequested`.

## Application services and DTOs
| Code name | Context | Meaning |
|---|---|---|
| `WorkflowService` | workflow | Use cases RunEpic, RunTicket, ResumeRun, ApproveGate, RejectGate, ValidateConfig; orchestration epic → ticket → role |
| `EpicReport`, `StepOutcome` | workflow | What a workflow command did: one outcome per role run, pending gates, halted tickets |
| `RuntimeSettings` | workflow | Limits and per-role policies from `config/runtime.yaml` |
| `SpecCatalog` | workflow | Port: roles, skills, flows and shared docs read from the spec files |
| `TicketView` | workflow | What the ticket platform returns (untrusted text) |
| `ExecutionService` | execution | Starts, resumes and decides gates of role runs |
| `RoleRunRequest`, `RoleRunResult` | execution | Input and output of one role run |
| `LoopLimits` | execution | Max tokens per turn, context size, consecutive denials |
| `ModelRequest`, `ModelResponse`, `Message`, `ToolSpec` | execution | The runtime's own model message types (no provider types) |
| `Authorizer`, `PolicyConfig`, `AccessRequest`, `AccessDecision` | governance | Policy decisions offered to other contexts as plain data |

## integration (generic)

| Code name | Meaning |
|---|---|
| `ModelPort` | Sends messages + tool definitions to a model, returns text and tool calls |
| `ToolPort` | Executes one tool call |
| `TicketPlatformPort` | Read ticket, comment, move status (spec `board.md` operations) |
| `DocsPlatformPort` | Publish a report and return its link (spec `/write-report`) |
| `RunRepository`, `EpicRepository` | Persistence of runs (event log) and epics |
| `Clock` | Current time (keeps the domain free of I/O) |
| `ToolRegistry` | `ToolPort` adapter: the tools, their JSON schemas and executors |
| `AnthropicModelAdapter` | `ModelPort` adapter for the Anthropic Messages API |
| `ScriptedModel` | `ModelPort` fake used by tests, evals and `--model-script` |
| `FileRunRepository`, `FileEpicRepository` | Event log and epic snapshots under `.agent/` |
| `LocalTicketPlatform`, `LocalDocsPlatform` | File-based ticket and docs platforms |
| `FileSpecCatalog` | `SpecCatalog` adapter reading `agents/` and `skills/` |
