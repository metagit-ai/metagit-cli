#!/usr/bin/env python
"""State-machine transitions and verified progress for executions."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from metagit.core.execution import (
    SCHEMA_VERSION,
    Execution,
    ExecutionEvent,
    ExecutionObjective,
    ExecutionState,
    ObjectiveState,
    ProgressSnapshot,
    WorkerState,
    transition_execution,
    transition_objective,
    transition_worker,
    verified_progress,
)

_NOW = "2026-12-06T00:00:00+00:00"

EXECUTION_STATES: tuple[ExecutionState, ...] = (
    "draft",
    "initializing",
    "planning",
    "ready",
    "running",
    "awaiting_approval",
    "blocked",
    "paused",
    "validating",
    "finalizing",
    "failed",
    "completed",
    "cancelled",
)

EXECUTION_ALLOWED: dict[ExecutionState, set[ExecutionState]] = {
    "draft": {"initializing", "cancelled"},
    "initializing": {"planning", "failed", "cancelled"},
    "planning": {"ready", "failed", "cancelled"},
    "ready": {"running", "paused", "cancelled"},
    "running": {"awaiting_approval", "blocked", "paused", "validating", "failed", "cancelled"},
    "awaiting_approval": {"running", "planning", "paused", "cancelled", "failed"},
    "blocked": {"planning", "ready", "running", "cancelled", "failed"},
    "paused": {"running", "cancelled"},
    "validating": {"finalizing", "running", "failed", "blocked"},
    "finalizing": {"completed", "failed", "awaiting_approval"},
    "failed": {"planning", "ready", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}

OBJECTIVE_STATES: tuple[ObjectiveState, ...] = (
    "pending",
    "ready",
    "running",
    "handoff_pending",
    "validating",
    "passed",
    "failed",
    "blocked",
    "skipped",
    "superseded",
)

OBJECTIVE_ALLOWED: dict[ObjectiveState, set[ObjectiveState]] = {
    "pending": {"ready", "skipped", "superseded", "blocked"},
    "ready": {"running", "skipped", "superseded", "blocked"},
    "running": {"handoff_pending", "validating", "failed", "blocked"},
    "handoff_pending": {"validating", "running", "failed"},
    "validating": {"passed", "failed", "blocked"},
    "passed": {"superseded"},
    "failed": {"ready", "skipped", "superseded", "blocked"},
    "blocked": {"pending", "ready", "skipped"},
    "skipped": set(),
    "superseded": set(),
}

WORKER_STATES: tuple[WorkerState, ...] = (
    "not_started",
    "starting",
    "active",
    "checkpointing",
    "interrupted",
    "cancellation_requested",
    "completed",
    "failed",
    "terminated",
    "unknown",
)

WORKER_ALLOWED: dict[WorkerState, set[WorkerState]] = {
    "not_started": {"starting"},
    "starting": {"active", "failed", "terminated"},
    "active": {"checkpointing", "interrupted", "completed", "failed", "cancellation_requested"},
    "checkpointing": {"active", "interrupted", "failed"},
    "interrupted": {"starting", "failed", "terminated"},
    "cancellation_requested": {"terminated", "failed"},
    "completed": set(),
    "failed": {"starting"},
    "terminated": set(),
    "unknown": {"starting", "terminated", "failed"},
}


def _pairs(states: tuple[str, ...], allowed: dict[str, set[str]]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    permitted: list[tuple[str, str]] = []
    rejected: list[tuple[str, str]] = []
    for current in states:
        for target in states:
            pair = (current, target)
            if target in allowed[current]:
                permitted.append(pair)
            else:
                rejected.append(pair)
    return permitted, rejected


_EXECUTION_OK, _EXECUTION_NO = _pairs(EXECUTION_STATES, EXECUTION_ALLOWED)
_OBJECTIVE_OK, _OBJECTIVE_NO = _pairs(OBJECTIVE_STATES, OBJECTIVE_ALLOWED)
_WORKER_OK, _WORKER_NO = _pairs(WORKER_STATES, WORKER_ALLOWED)


def _edge_id(pair: tuple[str, str]) -> str:
    return f"{pair[0]}->{pair[1]}"


def _execution(**overrides: object) -> Execution:
    fields: dict[str, object] = {
        "execution_id": "ex-1",
        "name": "demo",
        "original_goal": "ship the framework",
        "repository": "metagit-cli",
        "workdir": "/work/metagit-cli",
        "profile": "nightshift",
        "state": "draft",
        "created_at": _NOW,
        "updated_at": _NOW,
    }
    fields.update(overrides)
    return Execution(**fields)  # type: ignore[arg-type]


def _objective(**overrides: object) -> ExecutionObjective:
    fields: dict[str, object] = {
        "objective_id": "obj-1",
        "execution_id": "ex-1",
        "title": "Add models",
        "outcome": "State machines exist",
        "acceptance": [],
        "depends_on": [],
        "sequence": 1,
        "state": "pending",
        "created_at": _NOW,
        "updated_at": _NOW,
    }
    fields.update(overrides)
    return ExecutionObjective(**fields)  # type: ignore[arg-type]


def _event(**overrides: object) -> ExecutionEvent:
    fields: dict[str, object] = {
        "event_id": "evt-1",
        "execution_id": "ex-1",
        "event": "execution.created",
        "timestamp": _NOW,
        "actor": "tester",
        "payload": {},
    }
    fields.update(overrides)
    return ExecutionEvent(**fields)  # type: ignore[arg-type]


def test_schema_version_is_validated_on_assignment() -> None:
    execution = _execution()
    event = _event()
    with pytest.raises(ValidationError):
        execution.schema_version = "2.0.0"  # type: ignore[assignment]
    with pytest.raises(ValidationError):
        event.schema_version = "2.0.0"  # type: ignore[assignment]
    with pytest.raises(ValidationError):
        event.payload = {"api_key": "hidden"}
    assert execution.schema_version == "1.0.0"
    assert event.schema_version == "1.0.0"
    assert event.payload == {}


def test_schema_version_is_locked() -> None:
    assert SCHEMA_VERSION == "1.0.0"
    execution = _execution()
    assert execution.schema_version == "1.0.0"
    assert execution.plan_revision == 0
    assert execution.active_objective_id is None
    objective = _objective()
    assert objective.weight == 1
    event = _event()
    assert event.schema_version == "1.0.0"
    assert event.objective_id is None
    assert event.from_state is None
    assert event.to_state is None
    assert event.causation_id is None


def test_original_goal_cannot_be_replaced() -> None:
    execution = _execution()
    execution.state = "initializing"
    execution.plan_revision = 1
    execution.name = "renamed"
    assert execution.state == "initializing"
    assert execution.plan_revision == 1
    with pytest.raises(ValidationError):
        execution.original_goal = "a different goal"
    assert execution.original_goal == "ship the framework"
    with pytest.raises(ValueError):
        execution.model_copy(update={"original_goal": "a different goal"})


def test_copy_rejects_replaced_original_goal() -> None:
    execution = _execution()
    with pytest.raises(ValueError):
        execution.copy(update={"original_goal": "replaced"})
    assert execution.original_goal == "ship the framework"
    copied = execution.copy(update={"name": "renamed"})
    assert copied.name == "renamed"
    assert copied.original_goal == "ship the framework"


def test_event_name_must_be_non_empty() -> None:
    with pytest.raises(ValidationError):
        _event(event="")
    with pytest.raises(ValidationError):
        _event(event="   ")
    assert _event(event=" execution.created ").event == "execution.created"


@pytest.mark.parametrize(
    "key",
    ["token", "Access_Token", "secret", "password", "api_key", "my_api_key_id"],
)
def test_event_rejects_sensitive_payload_keys(key: str) -> None:
    with pytest.raises(ValidationError):
        _event(payload={key: "value"})


def test_event_rejects_nested_sensitive_payload_keys() -> None:
    with pytest.raises(ValidationError):
        _event(payload={"meta": {"refresh_token": "abc"}})
    with pytest.raises(ValidationError):
        _event(payload={"steps": [{"user_password": "abc"}]})


def test_event_allows_ordinary_payload() -> None:
    event = _event(payload={"note": "planning", "revision": 1})
    assert event.payload == {"note": "planning", "revision": 1}


@pytest.mark.parametrize("current,target", _EXECUTION_OK, ids=_edge_id)
def test_execution_allows_listed_transition(current: ExecutionState, target: ExecutionState) -> None:
    acceptance_satisfied = current == "finalizing" and target == "completed"
    result = transition_execution(current, target, acceptance_satisfied=acceptance_satisfied)
    assert result == target
    assert not isinstance(result, ValueError)


@pytest.mark.parametrize("current,target", _EXECUTION_NO, ids=_edge_id)
def test_execution_rejects_unlisted_transition(current: ExecutionState, target: ExecutionState) -> None:
    result = transition_execution(current, target, acceptance_satisfied=True)
    assert isinstance(result, ValueError)


def test_finalizing_completed_requires_acceptance() -> None:
    rejected = transition_execution("finalizing", "completed")
    assert isinstance(rejected, ValueError)
    rejected_explicit = transition_execution("finalizing", "completed", acceptance_satisfied=False)
    assert isinstance(rejected_explicit, ValueError)
    assert transition_execution("finalizing", "completed", acceptance_satisfied=True) == "completed"


def test_acceptance_flag_does_not_skip_the_execution_table() -> None:
    result = transition_execution("draft", "completed", acceptance_satisfied=True)
    assert isinstance(result, ValueError)
    result_terminal = transition_execution("completed", "running", acceptance_satisfied=True)
    assert isinstance(result_terminal, ValueError)


def test_execution_rejects_unknown_states() -> None:
    assert isinstance(transition_execution("draft", "nope"), ValueError)  # type: ignore[arg-type]
    assert isinstance(transition_execution("nope", "cancelled"), ValueError)  # type: ignore[arg-type]


@pytest.mark.parametrize("current,target", _OBJECTIVE_OK, ids=_edge_id)
def test_objective_allows_listed_transition(current: ObjectiveState, target: ObjectiveState) -> None:
    dependencies_satisfied = current in {"pending", "blocked"} and target == "ready"
    validation_satisfied = current == "validating" and target == "passed"
    result = transition_objective(
        current,
        target,
        dependencies_satisfied=dependencies_satisfied,
        validation_satisfied=validation_satisfied,
    )
    assert result == target
    assert not isinstance(result, ValueError)


@pytest.mark.parametrize("current,target", _OBJECTIVE_NO, ids=_edge_id)
def test_objective_rejects_unlisted_transition(current: ObjectiveState, target: ObjectiveState) -> None:
    result = transition_objective(
        current,
        target,
        dependencies_satisfied=True,
        validation_satisfied=True,
    )
    assert isinstance(result, ValueError)


@pytest.mark.parametrize("current", ["pending", "blocked"])
def test_ready_requires_dependencies(current: ObjectiveState) -> None:
    rejected = transition_objective(
        current,
        "ready",
        dependencies_satisfied=False,
        validation_satisfied=True,
    )
    assert isinstance(rejected, ValueError)
    assert (
        transition_objective(
            current,
            "ready",
            dependencies_satisfied=True,
            validation_satisfied=False,
        )
        == "ready"
    )


def test_failed_ready_does_not_require_dependencies() -> None:
    assert (
        transition_objective(
            "failed",
            "ready",
            dependencies_satisfied=False,
            validation_satisfied=False,
        )
        == "ready"
    )


def test_validating_passed_requires_validation() -> None:
    rejected = transition_objective(
        "validating",
        "passed",
        dependencies_satisfied=True,
        validation_satisfied=False,
    )
    assert isinstance(rejected, ValueError)
    assert (
        transition_objective(
            "validating",
            "passed",
            dependencies_satisfied=False,
            validation_satisfied=True,
        )
        == "passed"
    )


def test_objective_flags_do_not_skip_the_table() -> None:
    result = transition_objective(
        "pending",
        "passed",
        dependencies_satisfied=True,
        validation_satisfied=True,
    )
    assert isinstance(result, ValueError)


def test_objective_rejects_unknown_states() -> None:
    assert isinstance(
        transition_objective(
            "pending",
            "nope",  # type: ignore[arg-type]
            dependencies_satisfied=True,
            validation_satisfied=True,
        ),
        ValueError,
    )
    assert isinstance(
        transition_objective(
            "nope",  # type: ignore[arg-type]
            "ready",
            dependencies_satisfied=True,
            validation_satisfied=True,
        ),
        ValueError,
    )


@pytest.mark.parametrize("current,target", _WORKER_OK, ids=_edge_id)
def test_worker_allows_listed_transition(current: WorkerState, target: WorkerState) -> None:
    result = transition_worker(current, target)
    assert result == target
    assert not isinstance(result, ValueError)


@pytest.mark.parametrize("current,target", _WORKER_NO, ids=_edge_id)
def test_worker_rejects_unlisted_transition(current: WorkerState, target: WorkerState) -> None:
    assert isinstance(transition_worker(current, target), ValueError)


def test_worker_rejects_unknown_states() -> None:
    assert isinstance(transition_worker("active", "nope"), ValueError)  # type: ignore[arg-type]
    assert isinstance(transition_worker("nope", "failed"), ValueError)  # type: ignore[arg-type]


def test_verified_progress_passed_and_running() -> None:
    snapshot = verified_progress(
        [
            _objective(objective_id="a", state="passed", weight=2, acceptance=["one", "two"]),
            _objective(objective_id="b", state="running", weight=2, acceptance=["three"]),
        ]
    )
    assert isinstance(snapshot, ProgressSnapshot)
    assert snapshot.verified_weight == 2
    assert snapshot.estimated_weight == 3
    assert snapshot.verified_progress == 0.5
    assert snapshot.estimated_progress == 0.75
    assert snapshot.objectives_passed == 1
    assert snapshot.objectives_remaining == 1
    assert snapshot.acceptance_verified == 2
    assert snapshot.acceptance_total == 3


def test_verified_progress_empty() -> None:
    snapshot = verified_progress([])
    assert snapshot.verified_weight == 0
    assert snapshot.estimated_weight == 0
    assert snapshot.verified_progress == 0.0
    assert snapshot.estimated_progress == 0.0
    assert snapshot.objectives_passed == 0
    assert snapshot.objectives_remaining == 0
    assert snapshot.acceptance_verified == 0
    assert snapshot.acceptance_total == 0


@pytest.mark.parametrize("state", ["running", "handoff_pending", "validating"])
def test_inflight_states_count_half_toward_estimate_only(state: ObjectiveState) -> None:
    snapshot = verified_progress(
        [
            _objective(objective_id="a", state="passed", weight=2),
            _objective(objective_id="b", state=state, weight=2),
        ]
    )
    assert snapshot.verified_weight == 2
    assert snapshot.estimated_weight == 3
    assert snapshot.verified_progress == 0.5
    assert snapshot.estimated_progress == 0.75
    assert snapshot.objectives_passed == 1
    assert snapshot.objectives_remaining == 1


@pytest.mark.parametrize("state", ["pending", "ready", "failed", "blocked"])
def test_idle_states_do_not_add_estimated_weight(state: ObjectiveState) -> None:
    snapshot = verified_progress(
        [
            _objective(objective_id="a", state="passed", weight=2),
            _objective(objective_id="b", state=state, weight=2),
        ]
    )
    assert snapshot.verified_progress == 0.5
    assert snapshot.estimated_progress == 0.5
    assert snapshot.verified_weight == 2
    assert snapshot.objectives_remaining == 1


def test_progress_counts_acceptance_and_remaining() -> None:
    snapshot = verified_progress(
        [
            _objective(objective_id="a", state="passed", weight=1, acceptance=["p"]),
            _objective(objective_id="b", state="skipped", weight=1, acceptance=["s"]),
            _objective(objective_id="c", state="superseded", weight=1, acceptance=["u"]),
            _objective(objective_id="d", state="blocked", weight=1, acceptance=["b1", "b2"]),
        ]
    )
    assert snapshot.objectives_passed == 1
    assert snapshot.objectives_remaining == 1
    assert snapshot.acceptance_verified == 1
    assert snapshot.acceptance_total == 5
    assert snapshot.verified_weight == 1
    assert snapshot.estimated_weight == 1
    assert snapshot.verified_progress == 0.25
    assert snapshot.estimated_progress == 0.25
