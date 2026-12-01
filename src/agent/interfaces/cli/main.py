"""`agent` command line: run, resume, approve, reject, status, logs, eval, validate-config, ticket.

Anything that writes is a dry-run unless `--no-dry-run` is given.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from agent.execution.application.observability import records, summary
from agent.execution.domain.values import RunId
from agent.interfaces.cli.bootstrap import App, build
from agent.shared.identifiers import TicketId
from agent.workflow.application.service import EpicReport

DEFAULT_CONFIG = Path("config/runtime.yaml")


def _print(data: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def _report(app: App, report: EpicReport, as_json: bool) -> int:
    run_summaries = [summary(app.runs.load(RunId(o.run_id)), app.pricing) for o in report.outcomes]
    data: dict[str, Any] = {
        "epic_id": report.epic_id,
        "flow": report.flow,
        "complete": report.complete,
        "steps": [asdict(o) | {"run": s} for o, s in zip(report.outcomes, run_summaries, strict=True)],
        "pending_gates": report.pending_gates,
        "halted": report.halted,
        "totals": {
            "input_tokens": sum(s["input_tokens"] for s in run_summaries),
            "output_tokens": sum(s["output_tokens"] for s in run_summaries),
            "cost_usd": round(sum(s["cost_usd"] for s in run_summaries), 6),
        },
    }
    if as_json:
        _print(data, True)
        return 0
    print(f"epic {report.epic_id} (flow {report.flow})")
    for o, s in zip(report.outcomes, run_summaries, strict=True):
        print(
            f"  {o.ticket_id} step {o.step_index + 1} /{o.skill} [{o.role}] → {o.stop_reason}"
            f"  ({s['steps']} steps, {s['input_tokens'] + s['output_tokens']} tokens, ${s['cost_usd']})"
            + (f"  {o.detail}" if o.detail else "")
        )
    for gate, reason in report.pending_gates.items():
        print(f"  GATE {gate}: {reason}")
        print(f"       agent approve {gate} --by <nama>   |   agent reject {gate} --by <nama>")
    for ticket, why in report.halted.items():
        print(f"  HALTED {ticket}: {why}")
    t = data["totals"]
    print(f"  total: {t['input_tokens']} in / {t['output_tokens']} out tokens, est. ${t['cost_usd']}")
    print("  status: " + ("selesai" if report.complete else "belum selesai"))
    return 0


def cmd_validate(app: App, args: argparse.Namespace) -> int:
    problems = app.workflow.validate_config(app.tools)
    if problems:
        print("config tidak valid:")
        for p in problems:
            print(f"  - {p}")
        return 1
    flows = app.catalog.flows()
    print(
        f"config valid: {len(app.catalog.roles())} roles, {len(app.catalog.skills())} skills, "
        f"{len(flows)} flows ({', '.join(sorted(flows))}), {len(app.config.settings.policies)} policies"
    )
    return 0


def cmd_run(app: App, args: argparse.Namespace) -> int:
    prefix = args.prefix
    ids = [TicketId.normalize(t, prefix).value for t in args.tickets]
    report = app.workflow.run_epic(args.flow, ids, epic_id=args.epic_id, dry_run=not args.no_dry_run)
    return _report(app, report, args.json)


def cmd_resume(app: App, args: argparse.Namespace) -> int:
    if app.workflow.epics.exists(args.target):
        report = app.workflow.resume(args.target)
    else:
        report = app.workflow.resume_run(args.target)
    return _report(app, report, args.json)


def cmd_decide(app: App, args: argparse.Namespace, approved: bool) -> int:
    by = args.by or getpass.getuser()
    decide = app.workflow.approve_gate if approved else app.workflow.reject_gate
    epic_id = decide(args.gate_id, by=by, note=args.note)
    verb = "disetujui" if approved else "ditolak"
    print(f"gate {args.gate_id} {verb} oleh {by}. Lanjutkan: agent resume {epic_id}")
    return 0


def cmd_status(app: App, args: argparse.Namespace) -> int:
    if args.epic_id:
        return _report(app, app.workflow.status(args.epic_id), args.json)
    epics = app.workflow.epics.epic_ids()
    rows: list[dict[str, Any]] = []
    for epic_id in epics:
        r = app.workflow.status(epic_id)
        rows.append(
            {"epic_id": epic_id, "flow": r.flow, "complete": r.complete, "pending_gates": r.pending_gates}
        )
    if args.json:
        _print(rows, True)
        return 0
    if not rows:
        print("belum ada epic")
    for row in rows:
        state = "selesai" if row["complete"] else f"{len(row['pending_gates'])} gate menunggu"
        print(f"{row['epic_id']}  [{row['flow']}]  {state}")
        for gate, reason in row["pending_gates"].items():
            print(f"    GATE {gate}: {reason}")
    return 0


def cmd_logs(app: App, args: argparse.Namespace) -> int:
    run_id = RunId(args.run_id)
    if not app.runs.exists(run_id):
        print(f"run {args.run_id} tidak ditemukan", file=sys.stderr)
        return 1
    events = app.runs.load(run_id)
    for record in records(events, app.pricing):
        print(json.dumps(record, ensure_ascii=False))
    print(json.dumps({"summary": summary(events, app.pricing)}, ensure_ascii=False))
    return 0


def cmd_ticket_add(app: App, args: argparse.Namespace) -> int:
    ticket = TicketId.normalize(args.ticket, args.prefix)
    app.tickets.create(ticket, args.title, args.body)
    print(f"tiket lokal {ticket} dibuat di {app.tickets.root}")
    return 0


def cmd_eval(app: App, args: argparse.Namespace) -> int:
    from agent.interfaces.cli.evals import run_evals

    return run_evals(app.config.path, Path(args.dir), role=args.role, as_json=args.json)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agent", description="Agentic runtime untuk workflow agen Frontend web.")
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="config/runtime.yaml")
    p.add_argument("--workspace", type=Path, help="folder project yang dikerjakan (default: dari config)")
    p.add_argument("--model-script", type=Path, help="pakai model palsu ber-skrip (JSON) alih-alih provider")
    p.add_argument("--json", action="store_true", help="keluaran JSON")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("validate-config", help="periksa spec + config")
    run = sub.add_parser("run", help="jalankan flow untuk satu atau lebih tiket (epic)")
    run.add_argument("flow")
    run.add_argument("tickets", nargs="+")
    run.add_argument("--epic-id")
    run.add_argument("--prefix", help="prefix KODE untuk #123 / 123")
    run.add_argument("--no-dry-run", action="store_true", help="benar-benar menulis (default: dry-run)")
    resume = sub.add_parser("resume", help="lanjutkan epic atau run")
    resume.add_argument("target", help="epic id atau run id")
    for name in ("approve", "reject"):
        d = sub.add_parser(name, help=f"{name} gate")
        d.add_argument("gate_id")
        d.add_argument("--by", help="nama yang memutuskan (default: user OS)")
        d.add_argument("--note", default="")
    status = sub.add_parser("status", help="status epic dan gate yang menunggu")
    status.add_argument("epic_id", nargs="?")
    logs = sub.add_parser("logs", help="log JSON per langkah dari event log sebuah run")
    logs.add_argument("run_id")
    ev = sub.add_parser("eval", help="jalankan evals dengan model palsu")
    ev.add_argument("--role")
    ev.add_argument("--dir", default="evals")
    ticket = sub.add_parser("ticket", help="tiket lokal (platform tiket berbasis file)")
    tsub = ticket.add_subparsers(dest="ticket_command", required=True)
    add = tsub.add_parser("add")
    add.add_argument("ticket")
    add.add_argument("title")
    add.add_argument("--body", default="")
    add.add_argument("--prefix")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        app = build(args.config, script=args.model_script, workspace=args.workspace)
        match args.command:
            case "validate-config":
                return cmd_validate(app, args)
            case "run":
                return cmd_run(app, args)
            case "resume":
                return cmd_resume(app, args)
            case "approve":
                return cmd_decide(app, args, True)
            case "reject":
                return cmd_decide(app, args, False)
            case "status":
                return cmd_status(app, args)
            case "logs":
                return cmd_logs(app, args)
            case "eval":
                return cmd_eval(app, args)
            case "ticket":
                return cmd_ticket_add(app, args)
    except (ValueError, LookupError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
