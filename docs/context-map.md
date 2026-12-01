# Context map

```mermaid
flowchart LR
  subgraph core[workflow - core domain]
    W[Epic, Ticket, Role, SkillFlow, Skill, Handoff]
  end
  subgraph sup1[execution - supporting]
    E[Run, Step, ToolCall, Budget, StopReason]
  end
  subgraph sup2[governance - supporting]
    G[PermissionPolicy, Gate, Approval]
  end
  subgraph gen[integration - generic]
    I[model provider, ticket platform, docs platform, git, filesystem]
  end
  W -- "customer/supplier: dispatch a role run (application call)" --> E
  E -- "events: RunCompleted, RunFailed, HandoffProduced, GateRequested" --> W
  E -- "conformist: asks for a policy decision per tool call" --> G
  W -- "gate requests and approvals (application call)" --> G
  E -. "ports: ModelPort, ToolPort" .-> I
  W -. "ports: TicketPlatformPort, DocsPlatformPort, EpicRepository" .-> I
  E -. "port: RunRepository" .-> I
```

| Context | Type | Owns | Talks to others through |
|---|---|---|---|
| **workflow** | core | Epic (root) → Tickets; SkillFlow → FlowSteps; Role; Skill; Handoff | Calls `execution.application.RunRole` to run a role on a flow step; reads the resulting events/handoffs; asks `governance.application` to open or decide gates |
| **execution** | supporting | Run (root) → Steps; ToolCall; ToolResult; TokenBudget; StopReason | Agent loop asks `governance.application.Authorize` for every tool call; emits domain events persisted by `RunRepository` |
| **governance** | supporting | PermissionPolicy, Gate, Approval | Pure decisions; no outbound calls |
| **integration** | generic | Adapters only: Anthropic model, local file ticket/docs platforms, file repositories, tools (filesystem, command, ticket) | Implements ports declared in the application layers; anti-corruption layer: provider SDK and file formats never leak inward |
| **shared kernel** | — | Identifiers and small value types used by more than one context (e.g. `TicketId`, `RoleName`), `Clock` protocol | Kept minimal |

## Rules
- Dependency direction inside each context: `interfaces → application → domain`; `infrastructure → application` (implements ports). Domain does no I/O and imports only the shared kernel.
- A context never imports another context's `domain` module. Cross-context data crosses as application DTOs or events.
- Enforced with import-linter contracts in `pyproject.toml`, run in CI.

## Where the specs fit
The specs are **configuration** read by `integration/infrastructure` loaders:
- `agents/*.md` → `Role` (name, description, model hint, tool hints, "Tidak boleh" list as prompt text)
- `skills/<flow>/SKILL.md` → `SkillFlow` (ordered skill references from the "Langkah" table)
- `skills/<skill>/SKILL.md` → `Skill` (name, description, body = procedure given to the model)
- `skills/_shared/*.md` → shared rules appended to every role's system prompt
- `config/runtime.yaml` (new) → what the specs do not state in machine-readable form: provider/model, budgets, per-role permission policy, step → role mapping where a flow table has no "Siapa" column, gate kinds
