# Known gaps (agentic-1.0)

What 1.0 does not do, and why. Ordered roughly by impact.

## Not built in 1.0 (out of scope by decision)
| Gap | Why / next step |
|---|---|
| **No evals against a live model.** All evals and tests use the scripted fake model. The Anthropic adapter is tested against a fake client only; this release was never run against the real API. | No key in the build environment, and live evals cost money and are non-deterministic. Next: a small live eval set behind an opt-in flag, run manually with a key. |
| **No model routing.** One model for every role; the `model:` hints in `agents/*.md` (opus/sonnet/haiku/fable) are read but ignored. | Mission non-goal. Next: per-role model in config, chosen by the composition root. |
| **No vector retrieval.** Roles see the files they open with `read_file` / `search_text` only. | Mission non-goal. |
| **No parallel agents.** Roles run one after another; team mode (`--tim`: PdM, Product Designer, Contract Runner, HoE, PjM, Eskalasi in `/validate-tiket`) is not dispatched; the main role of each flow does those steps. | Mission non-goal; the specs already allow solo mode. Next: dispatch independent steps concurrently with one run per role. |

## Runtime limits that affect real use
| Gap | Detail |
|---|---|
| **Most skills cannot do their real work yet.** | The tool set is `read_file`, `list_dir`, `search_text`, `write_file`, `run_command` (read-only git by default), `ticket_read`, `ticket_update`, `docs_publish`, `submit_handoff`. There is no browser (Playwright), no `gh`/`glab`, no deploy CLI, no git writes, no worktree or Orca handling, no locks or port picking. In a real run, steps like `/reproduce-browser`, `/open-pr`, `/deploy-preview` can only hand off `skipped` or `blocked`. |
| **Ticket and docs platforms are local files** (`.agent/tickets`, `.agent/docs`). | The specs configure no platform (ticket platform is "none" until the user chooses). Jira/GitHub/GitLab adapters for `TicketPlatformPort` are not written; `board-status.json` of the harness kit is not used by the runtime. |
| **Flows run as straight lists.** | Conditional steps (`validate-tiket`: bug vs feature), loops (`develop-tiket`: review/test fail → implement again) and branches (`rilis-tiket` by feedback class) are not modeled. A role closes a step that does not apply with `skipped`; failures go through retry → escalation gate. The `rilis-tiket` order parsed from its spec is the order of first mention, which is not a meaningful sequence. |
| **Flow order is parsed from prose.** | The loader takes the `/skill` references in each flow's `## Langkah` section. A rewrite of that section can change the order; `agent validate-config` and `tests/py/infrastructure/test_config_and_specs.py` catch a missing or unknown skill, not a reordering. |
| **`ticket_update` always needs a human approval** (stricter than the specs, which let the validator move a ticket to In Progress). | Chosen because it is an outward-facing change. Configurable per role (`approval_required_tools`). |
| **Context trimming drops, it does not summarize.** | Old tool results are replaced by a marker; no model-written summary. |
| **Cost estimate uses the prices in config.** | `model.price_per_mtok` is a placeholder to be set to the real price; token counts come from the provider's usage fields. |

## Security limits
| Gap | Detail |
|---|---|
| Path check and execution are two steps. | A symlink swapped between the policy check and the execution (TOCTOU) is re-checked at execution for containment, but not atomically. |
| Redaction covers secrets in environment variables only. | Variables whose names contain KEY/TOKEN/SECRET/PASSWORD/... are redacted from logs and errors. A secret typed inside a ticket or a non-secret-named file is not detected. |
| Network allowlist is enforced for the model host. | `run_command` has no network guard of its own; it relies on the per-role command allowlist (which has no network commands in the shipped config). |
| Prompt injection is contained, not prevented. | Untrusted text is labelled, and every action is checked in code, so an injected instruction cannot get past the policy or a gate. A model can still be misled into a wrong but allowed action (for example a wrong summary). |

## Process and tooling
| Gap | Detail |
|---|---|
| Not verified on Windows. | Paths are handled as POSIX; tested on Linux. The harness kit is macOS/Linux. |
| The harness kit is kept, not replaced. | `adapters/harness/` (installer, guard hook, adapter) still serves people who run the specs inside a coding agent; it has its own shell tests. |
| No Atlassian/Claude Docs connectors in the runtime. | Those are harness features (MCP); the runtime reaches platforms only through its ports. |
| Escalation gate time. | The governance check for an escalation gate does not store when the gate was opened, so it cannot reject a decision dated before the request. |
