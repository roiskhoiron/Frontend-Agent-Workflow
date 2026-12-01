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
| `HandoffKind` | temuan (finding), rencana (plan), laporan uji (test report), laporan validasi, keputusan | Type of handoff | spec |
| `ValidationDecision` | Layak / Layak dengan catatan / Tidak layak | Outcome of `/validate-tiket` | spec |
| `TestOutcome` | Lulus / Gagal / Tertahan | Outcome of one test case; `BLOCKED` (Tertahan) always carries a reason | spec |
| `DispatchMode` | `--solo` / `--tim` | Who runs the roles. Runtime 1.0 runs roles one after another (solo semantics) | spec |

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

## governance (supporting)

| Code name | Spec term | Meaning | Source |
|---|---|---|---|
| `PermissionPolicy` | pagar (guard), "Tidak boleh" per role, mode audit | Deny-by-default rules per role: allowed tools, path scope, command allowlist, writes that need approval | spec |
| `PathScope` | worktree tiket, folder kerja `/tmp/...` | Directories a role may read or write | spec |
| `Gate` | berhenti dan tanya, gerbang validasi, izin | A point where a human must decide before work continues | spec |
| `GateKind` | e.g. deploy production, merge PR, unknown ticket platform, write outside scope | Why the gate exists | spec |
| `Approval` | jawaban "ya" / Tolak | A human decision on a gate: approved or rejected, by whom, when | spec |

## Domain events

`RunStarted`, `StepCompleted`, `GateRequested`, `GateApproved`, `GateRejected`, `HandoffProduced`,
`RunCompleted`, `RunFailed` (mission). Spec equivalents: "lapor ke SPV" ≈ `HandoffProduced`,
"tanya user" ≈ `GateRequested`.

## integration (generic)

| Code name | Meaning |
|---|---|
| `ModelPort` | Sends messages + tool definitions to a model, returns text and tool calls |
| `ToolPort` | Executes one tool call |
| `TicketPlatformPort` | Read ticket, comment, move status (spec `board.md` operations) |
| `DocsPlatformPort` | Publish a report and return its link (spec `/write-report`) |
| `RunRepository`, `EpicRepository` | Persistence of runs (event log) and epics |
| `Clock` | Current time (keeps the domain free of I/O) |
