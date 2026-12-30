"""Read the failover runbook and refuse anything it cannot trust."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


class InventoryError(ValueError):
    """Raised when the runbook cannot be read."""


@dataclass(frozen=True)
class Step:
    """One step of a failover, and what has to finish before it starts."""

    name: str
    minutes: int
    depends_on: tuple[str, ...]
    owner: str


@dataclass(frozen=True)
class Runbook:
    """A whole failover plan with its recovery targets."""

    rto_minutes: int
    rpo_minutes: int
    replication_lag_minutes: int
    steps: tuple[Step, ...]

    def step(self, name: str) -> Step | None:
        for item in self.steps:
            if item.name == name:
                return item
        return None

    @property
    def total_work(self) -> int:
        """Minutes of work in the plan if every step ran one after another."""

        return sum(step.minutes for step in self.steps)


def _require(payload: dict, key: str, where: str):
    if key not in payload:
        raise InventoryError(f"{where} is missing {key}")
    return payload[key]


def _text(value, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InventoryError(f"{where} must be a non-empty string")
    return value.strip()


def _whole(value, where: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InventoryError(f"{where} is not a number")
    number = int(value)
    if number != value:
        raise InventoryError(f"{where} must be a whole number")
    if number < minimum:
        raise InventoryError(f"{where} must be at least {minimum}")
    return number


def _step(payload: dict, position: int) -> Step:
    where = f"step {position}"
    if not isinstance(payload, dict):
        raise InventoryError(f"{where} must be a JSON object")
    name = _text(_require(payload, "name", where), f"{where} name")
    depends = payload.get("depends_on", [])
    if not isinstance(depends, list):
        raise InventoryError(f"{name} depends_on must be a list")
    return Step(
        name=name,
        minutes=_whole(payload.get("minutes", 0), f"{name} minutes"),
        depends_on=tuple(_text(entry, f"{name} dependency") for entry in depends),
        owner=_text(payload.get("owner", ""), f"{name} owner") if payload.get("owner") else "",
    )


def _check_cycles(steps: tuple[Step, ...]) -> None:
    """Refuse a plan whose steps wait on each other in a loop."""

    graph = {step.name: step.depends_on for step in steps}
    state: dict[str, int] = {}

    def visit(name: str) -> None:
        mark = state.get(name, 0)
        if mark == 1:
            raise InventoryError(f"{name} is part of a dependency cycle")
        if mark == 2:
            return
        state[name] = 1
        for dependency in graph.get(name, ()):
            visit(dependency)
        state[name] = 2

    for name in graph:
        visit(name)


def load_runbook(path: str | Path) -> Runbook:
    """Read the failover runbook from a JSON file."""

    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except json.JSONDecodeError as exc:
        raise InventoryError(f"the runbook is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise InventoryError("the runbook must be a JSON object")

    rto = _whole(_require(payload, "rto_minutes", "the runbook"), "rto_minutes", minimum=1)
    rpo = _whole(_require(payload, "rpo_minutes", "the runbook"), "rpo_minutes", minimum=1)
    lag = _whole(payload.get("replication_lag_minutes", 0), "replication_lag_minutes")

    raw_steps = _require(payload, "steps", "the runbook")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise InventoryError("the runbook needs a non-empty steps list")

    steps: list[Step] = []
    seen: set[str] = set()
    for position, entry in enumerate(raw_steps, start=1):
        step = _step(entry, position)
        if step.name in seen:
            raise InventoryError(f"step {step.name} appears twice")
        seen.add(step.name)
        steps.append(step)

    for step in steps:
        for dependency in step.depends_on:
            if dependency not in seen:
                raise InventoryError(f"{step.name} waits on {dependency}, which is not in the runbook")
            if dependency == step.name:
                raise InventoryError(f"{step.name} waits on itself")

    _check_cycles(tuple(steps))
    return Runbook(rto, rpo, lag, tuple(steps))
