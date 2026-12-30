"""Walk the runbook in order and measure it against the recovery targets."""

from __future__ import annotations

from dataclasses import dataclass

from .inventory import Runbook, Step

SEVERITIES = ("low", "medium", "high")
_RANK = {name: position for position, name in enumerate(SEVERITIES)}

RULES = {
    "FAI001": ("the critical path is longer than the RTO", "high"),
    "FAI002": ("replication lag is longer than the RPO", "high"),
    "FAI003": ("a step has no duration estimate", "medium"),
    "FAI004": ("a step gates most of the plan", "medium"),
    "FAI005": ("the plan has almost no slack", "low"),
    "FAI006": ("a step has no owner", "low"),
}

SLACK_SHARE = 0.20


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    subject: str
    message: str

    def as_row(self) -> dict:
        return {"code": self.code, "severity": self.severity, "subject": self.subject, "message": self.message}


@dataclass(frozen=True)
class Scheduled:
    """One step with its place on the timeline."""

    step: Step
    start: int
    finish: int
    gates: int

    @property
    def slack(self) -> int:
        return self.finish - self.start - self.step.minutes


@dataclass(frozen=True)
class Plan:
    runbook: Runbook
    order: tuple[Scheduled, ...]
    critical_path: tuple[str, ...]
    duration: int
    findings: tuple[Finding, ...]

    @property
    def slack(self) -> int:
        return self.runbook.rto_minutes - self.duration

    @property
    def parallelism(self) -> float:
        """How much work the plan saves by running steps side by side."""

        return self.runbook.total_work / self.duration if self.duration else 0.0

    @property
    def counts(self) -> dict[str, int]:
        counts = {name: 0 for name in SEVERITIES}
        for finding in self.findings:
            counts[finding.severity] += 1
        return counts

    def at_or_above(self, severity: str) -> list[Finding]:
        floor = _RANK[severity]
        return [item for item in self.findings if _RANK[item.severity] >= floor]

    def as_dict(self) -> dict:
        return {
            "rto_minutes": self.runbook.rto_minutes,
            "rpo_minutes": self.runbook.rpo_minutes,
            "replication_lag_minutes": self.runbook.replication_lag_minutes,
            "duration": self.duration,
            "slack": self.slack,
            "parallelism": round(self.parallelism, 3),
            "critical_path": list(self.critical_path),
            "steps": [
                {
                    "name": item.step.name,
                    "minutes": item.step.minutes,
                    "start": item.start,
                    "finish": item.finish,
                    "gates": item.gates,
                    "owner": item.step.owner,
                }
                for item in self.order
            ],
            "counts": self.counts,
            "findings": [finding.as_row() for finding in self.findings],
        }


def schedule(runbook: Runbook) -> tuple[Scheduled, ...]:
    """Place every step as early as its dependencies allow."""

    placed: dict[str, Scheduled] = {}
    remaining = list(runbook.steps)
    while remaining:
        ready = [step for step in remaining if all(dep in placed for dep in step.depends_on)]
        if not ready:
            raise ValueError("the runbook cannot be ordered")
        for step in ready:
            start = max((placed[dep].finish for dep in step.depends_on), default=0)
            placed[step.name] = Scheduled(step, start, start + step.minutes, 0)
            remaining.remove(step)

    gates: dict[str, set[str]] = {step.name: set() for step in runbook.steps}
    for step in runbook.steps:
        for dependency in step.depends_on:
            gates[dependency].add(step.name)
    # A step gates everything that reaches it, not only its direct dependents.
    changed = True
    while changed:
        changed = False
        for name, dependents in gates.items():
            expanded = set(dependents)
            for dependent in dependents:
                expanded |= gates[dependent]
            if expanded != dependents:
                gates[name] = expanded
                changed = True

    return tuple(
        Scheduled(item.step, item.start, item.finish, len(gates[item.step.name]))
        for item in placed.values()
    )


def critical_path(runbook: Runbook, order: tuple[Scheduled, ...]) -> tuple[tuple[str, ...], int]:
    """The chain of steps that decides when the failover finishes."""

    by_name = {item.step.name: item for item in order}
    if not order:
        return (), 0
    last = max(order, key=lambda item: item.finish)
    chain = [last.step.name]
    cursor = last
    while cursor.step.depends_on:
        previous = max((by_name[name] for name in cursor.step.depends_on), key=lambda item: item.finish)
        chain.append(previous.step.name)
        cursor = previous
    return tuple(reversed(chain)), last.finish


def analyse(runbook: Runbook) -> Plan:
    """Schedule the plan, then measure it against the RTO and the RPO."""

    order = schedule(runbook)
    chain, duration = critical_path(runbook, order)
    findings: list[Finding] = []
    slack = runbook.rto_minutes - duration

    if duration > runbook.rto_minutes:
        findings.append(
            Finding(
                "FAI001",
                RULES["FAI001"][1],
                "critical path",
                f"takes {duration} minutes against an RTO of {runbook.rto_minutes}, "
                f"{duration - runbook.rto_minutes} over, along {' -> '.join(chain)}",
            )
        )
    elif 0 <= slack < SLACK_SHARE * runbook.rto_minutes:
        findings.append(
            Finding(
                "FAI005",
                RULES["FAI005"][1],
                "slack",
                f"leaves {slack} minutes of slack against an RTO of {runbook.rto_minutes}, under the "
                f"{SLACK_SHARE * 100:.0f}% a run that goes wrong needs",
            )
        )
    if runbook.replication_lag_minutes > runbook.rpo_minutes:
        findings.append(
            Finding(
                "FAI002",
                RULES["FAI002"][1],
                "replication",
                f"lags {runbook.replication_lag_minutes} minutes against an RPO of {runbook.rpo_minutes}, "
                f"so a failover right now loses {runbook.replication_lag_minutes} minutes of writes",
            )
        )

    for item in order:
        step = item.step
        if step.minutes == 0:
            findings.append(
                Finding(
                    "FAI003",
                    RULES["FAI003"][1],
                    step.name,
                    "has no duration estimate, so the plan's total is whatever someone guessed",
                )
            )
        if len(order) > 2 and item.gates * 2 > len(order) - 1:
            findings.append(
                Finding(
                    "FAI004",
                    RULES["FAI004"][1],
                    step.name,
                    f"gates {item.gates} of the {len(order) - 1} other steps, so its estimate is the one that "
                    f"decides whether the plan fits",
                )
            )
        if not step.owner:
            findings.append(
                Finding(
                    "FAI006",
                    RULES["FAI006"][1],
                    step.name,
                    "has no owner, so nobody is on the hook for running it at three in the morning",
                )
            )

    findings.sort(key=lambda finding: (-_RANK[finding.severity], finding.code, finding.subject))
    return Plan(runbook, order, chain, duration, tuple(findings))
