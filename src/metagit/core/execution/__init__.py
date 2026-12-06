#!/usr/bin/env python
"""Execution aggregate models and pure state transitions."""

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

__all__ = [
    "SCHEMA_VERSION",
    "Execution",
    "ExecutionEvent",
    "ExecutionObjective",
    "ExecutionState",
    "ObjectiveState",
    "ProgressSnapshot",
    "WorkerState",
    "transition_execution",
    "transition_objective",
    "transition_worker",
    "verified_progress",
]
