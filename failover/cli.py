"""Command line entry point: measure a failover runbook against its RTO and RPO."""

from __future__ import annotations

import argparse
import json
import sys

from .inventory import InventoryError, load_runbook
from .plan import SEVERITIES, Plan, analyse

EXIT_CLEAN = 0
EXIT_INPUT_ERROR = 1
EXIT_FINDINGS = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="failover",
        description="Schedule a failover runbook and measure it against the recovery targets.",
    )
    parser.add_argument("runbook", help="JSON failover runbook")
    parser.add_argument("--fail-on", choices=SEVERITIES,
                        help="exit 2 when a finding at or above this severity exists")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    return parser


def render(plan: Plan) -> str:
    runbook = plan.runbook
    lines = [
        f"rto {runbook.rto_minutes} min, rpo {runbook.rpo_minutes} min, "
        f"replication lag {runbook.replication_lag_minutes} min",
        f"{len(plan.order)} steps, {runbook.total_work} minutes of work, critical path {plan.duration} min, "
        f"slack {plan.slack} min, parallelism {plan.parallelism:.2f}x",
        "",
    ]
    for item in sorted(plan.order, key=lambda entry: (entry.start, entry.finish)):
        lines.append(
            f"  {item.step.name:<16} {item.step.minutes:>3} min  start {item.start:>3}  finish {item.finish:>3}  "
            f"gates {item.gates}"
        )
    lines.append("")
    lines.append("critical path: " + " -> ".join(plan.critical_path))
    lines.append("")
    if not plan.findings:
        lines.append("no findings: the plan fits the RTO with room to spare and the replica is inside the RPO")
        return "\n".join(lines)
    lines.append(f"{len(plan.findings)} finding(s):")
    for finding in plan.findings:
        lines.append(f"  {finding.severity:6} {finding.code}  {finding.subject}: {finding.message}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        runbook = load_runbook(args.runbook)
        plan = analyse(runbook)
    except (InventoryError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR

    if args.json:
        print(json.dumps(plan.as_dict(), indent=2))
    else:
        print(render(plan))

    if args.fail_on and plan.at_or_above(args.fail_on):
        return EXIT_FINDINGS
    return EXIT_CLEAN


if __name__ == "__main__":
    raise SystemExit(main())
