#!/usr/bin/env python
"""Execution aggregate models, transitions, and the execution service."""

from metagit.core.execution.models import (
    SCHEMA_VERSION,
    Execution,
    ExecutionEvent,
    ExecutionObjective,
    ExecutionState,
    ObjectiveState,
    ProgressSnapshot,
    WorkerState,
)
from metagit.core.execution.transitions import (
    transition_execution,
    transition_objective,
    transition_worker,
    verified_progress,
)

# service.py imports the names above from this package, so this import stays last.
from metagit.core.execution.service import ExecutionService  # isort: skip

__all__ = [
    "SCHEMA_VERSION",
    "Execution",
    "ExecutionEvent",
    "ExecutionObjective",
    "ExecutionService",
    "ExecutionState",
    "ObjectiveState",
    "ProgressSnapshot",
    "WorkerState",
    "transition_execution",
    "transition_objective",
    "transition_worker",
    "verified_progress",
]
