#!/usr/bin/env python
"""Pure transition tables for execution, objective, and worker states."""

from __future__ import annotations

from metagit.core.execution.models import (
    ExecutionObjective,
    ExecutionState,
    ObjectiveState,
    ProgressSnapshot,
    WorkerState,
)

_EXECUTION_TRANSITIONS: dict[ExecutionState, frozenset[ExecutionState]] = {
    "draft": frozenset({"initializing", "cancelled"}),
    "initializing": frozenset({"planning", "failed", "cancelled"}),
    "planning": frozenset({"ready", "failed", "cancelled"}),
    "ready": frozenset({"running", "paused", "cancelled"}),
    "running": frozenset({"awaiting_approval", "blocked", "paused", "validating", "failed", "cancelled"}),
    "awaiting_approval": frozenset({"running", "planning", "paused", "cancelled", "failed"}),
    "blocked": frozenset({"planning", "ready", "running", "cancelled", "failed"}),
    "paused": frozenset({"running", "cancelled"}),
    "validating": frozenset({"finalizing", "running", "failed", "blocked"}),
    "finalizing": frozenset({"completed", "failed", "awaiting_approval"}),
    "failed": frozenset({"planning", "ready", "cancelled"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
}

_OBJECTIVE_TRANSITIONS: dict[ObjectiveState, frozenset[ObjectiveState]] = {
    "pending": frozenset({"ready", "skipped", "superseded", "blocked"}),
    "ready": frozenset({"running", "skipped", "superseded", "blocked"}),
    "running": frozenset({"handoff_pending", "validating", "failed", "blocked"}),
    "handoff_pending": frozenset({"validating", "running", "failed"}),
    "validating": frozenset({"passed", "failed", "blocked"}),
    "passed": frozenset({"superseded"}),
    "failed": frozenset({"ready", "skipped", "superseded", "blocked"}),
    "blocked": frozenset({"pending", "ready", "skipped"}),
    "skipped": frozenset(),
    "superseded": frozenset(),
}

_WORKER_TRANSITIONS: dict[WorkerState, frozenset[WorkerState]] = {
    "not_started": frozenset({"starting"}),
    "starting": frozenset({"active", "failed", "terminated"}),
    "active": frozenset({"checkpointing", "interrupted", "completed", "failed", "cancellation_requested"}),
    "checkpointing": frozenset({"active", "interrupted", "failed"}),
    "interrupted": frozenset({"starting", "failed", "terminated"}),
    "cancellation_requested": frozenset({"terminated", "failed"}),
    "completed": frozenset(),
    "failed": frozenset({"starting"}),
    "terminated": frozenset(),
    "unknown": frozenset({"starting", "terminated", "failed"}),
}

_ESTIMATED_STATES: frozenset[ObjectiveState] = frozenset({"running", "handoff_pending", "validating"})
_CLOSED_STATES: frozenset[ObjectiveState] = frozenset({"passed", "skipped", "superseded"})


def _allow(table: dict[str, frozenset[str]], current: str, target: str, *, kind: str) -> str | ValueError:
    allowed = table.get(current)
    if allowed is None or target not in allowed:
        return ValueError(f"illegal {kind} transition {current} -> {target}")
    return target


def transition_execution(
    current: ExecutionState,
    target: ExecutionState,
    *,
    acceptance_satisfied: bool = False,
) -> ExecutionState | ValueError:
    """Return ``target`` when the execution edge is legal, else ``ValueError``."""
    result = _allow(_EXECUTION_TRANSITIONS, current, target, kind="execution")
    if isinstance(result, ValueError):
        return result
    if current == "finalizing" and target == "completed" and not acceptance_satisfied:
        return ValueError("finalizing -> completed requires acceptance_satisfied")
    return target


def transition_objective(
    current: ObjectiveState,
    target: ObjectiveState,
    *,
    dependencies_satisfied: bool,
    validation_satisfied: bool,
) -> ObjectiveState | ValueError:
    """Return ``target`` when the objective edge is legal, else ``ValueError``."""
    result = _allow(_OBJECTIVE_TRANSITIONS, current, target, kind="objective")
    if isinstance(result, ValueError):
        return result
    if current in {"pending", "blocked"} and target == "ready" and not dependencies_satisfied:
        return ValueError(f"{current} -> ready requires dependencies_satisfied")
    if current == "validating" and target == "passed" and not validation_satisfied:
        return ValueError("validating -> passed requires validation_satisfied")
    return target


def transition_worker(current: WorkerState, target: WorkerState) -> WorkerState | ValueError:
    """Return ``target`` when the worker edge is legal, else ``ValueError``."""
    result = _allow(_WORKER_TRANSITIONS, current, target, kind="worker")
    if isinstance(result, ValueError):
        return result
    return target


def verified_progress(objectives: list[ExecutionObjective]) -> ProgressSnapshot:
    """Weight passed objectives fully and in-flight objectives at half."""
    verified_weight = 0
    partial_weight = 0
    total_weight = 0
    objectives_passed = 0
    objectives_remaining = 0
    acceptance_verified = 0
    acceptance_total = 0
    for objective in objectives:
        total_weight += objective.weight
        acceptance_count = len(objective.acceptance)
        acceptance_total += acceptance_count
        if objective.state == "passed":
            verified_weight += objective.weight
            objectives_passed += 1
            acceptance_verified += acceptance_count
        elif objective.state in _ESTIMATED_STATES:
            partial_weight += objective.weight
        if objective.state not in _CLOSED_STATES:
            objectives_remaining += 1
    estimated_weight = verified_weight + (partial_weight / 2)
    if total_weight == 0:
        verified_ratio = 0.0
        estimated_ratio = 0.0
    else:
        verified_ratio = verified_weight / total_weight
        estimated_ratio = estimated_weight / total_weight
    return ProgressSnapshot(
        verified_weight=verified_weight,
        estimated_weight=estimated_weight,
        verified_progress=verified_ratio,
        estimated_progress=estimated_ratio,
        objectives_passed=objectives_passed,
        objectives_remaining=objectives_remaining,
        acceptance_verified=acceptance_verified,
        acceptance_total=acceptance_total,
    )


__all__ = [
    "transition_execution",
    "transition_objective",
    "transition_worker",
    "verified_progress",
]
