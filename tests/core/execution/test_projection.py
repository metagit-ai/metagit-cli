#!/usr/bin/env python
"""Tests for read-only execution projections."""

from __future__ import annotations

from datetime import datetime, timezone

from metagit.core.execution.models import Execution, ExecutionEvent, ExecutionObjective
from metagit.core.execution.projection import (
    ListQuery,
    dedupe_events,
    project_collection,
    project_detail,
    project_events,
    summarize_execution,
)


def _execution(**overrides: object) -> Execution:
    payload: dict[str, object] = {
        "execution_id": "EX-20261207-001",
        "name": "Nightshift",
        "original_goal": "Migrate the service",
        "repository": "metagit-cli",
        "workdir": "/work",
        "profile": "nightshift",
        "state": "running",
        "created_at": "2026-12-07T10:00:00+00:00",
        "updated_at": "2026-12-07T10:30:00+00:00",
    }
    payload.update(overrides)
    return Execution.model_validate(payload)


def _objective(**overrides: object) -> ExecutionObjective:
    payload: dict[str, object] = {
        "objective_id": "obj-001",
        "execution_id": "EX-20261207-001",
        "title": "Analyze",
        "outcome": "Map the service",
        "acceptance": ["notes exist"],
        "depends_on": [],
        "sequence": 1,
        "state": "pending",
        "weight": 1,
        "created_at": "2026-12-07T10:00:00+00:00",
        "updated_at": "2026-12-07T10:05:00+00:00",
    }
    payload.update(overrides)
    return ExecutionObjective.model_validate(payload)


def _event(**overrides: object) -> ExecutionEvent:
    payload: dict[str, object] = {
        "event_id": "evt-1",
        "execution_id": "EX-20261207-001",
        "event": "execution.created",
        "timestamp": "2026-12-07T10:00:00+00:00",
        "actor": "user",
        "to_state": "draft",
        "payload": {},
    }
    payload.update(overrides)
    return ExecutionEvent.model_validate(payload)


def test_verified_progress_ignores_running_objectives() -> None:
    passed = _objective(objective_id="obj-001", state="passed", sequence=1)
    running = _objective(objective_id="obj-002", title="Port", state="running", sequence=2)
    summary = summarize_execution(_execution(), [passed, running])
    assert summary.reported_progress is None
    assert summary.progress_available is True
    assert summary.verified_progress == 0.5
    assert summary.estimated_progress == 0.75
    assert summary.passed_objectives == 1
    assert summary.active_objective_id == "obj-002"
    assert summary.active_objective_source == "derived"
    assert summary.runtime == "nightshift"
    assert summary.runtime_source == "profile"


def test_progress_is_unavailable_without_objectives() -> None:
    summary = summarize_execution(_execution(), [])
    assert summary.progress_available is False
    assert summary.verified_progress is None
    assert summary.estimated_progress is None
    assert summary.active_objective_source == "unavailable"


def test_attention_uses_stored_states() -> None:
    blocked = _objective(state="blocked")
    summary = summarize_execution(_execution(state="blocked"), [blocked])
    assert summary.attention_required is True
    assert "execution state is blocked" in summary.attention_reasons
    assert "objective obj-001 is blocked" in summary.attention_reasons


def test_collection_filters_do_not_change_counts() -> None:
    first = summarize_execution(_execution(state="running"), [])
    second = summarize_execution(
        _execution(
            execution_id="EX-20261207-002",
            state="paused",
            profile="default",
            created_at="2026-12-07T09:00:00+00:00",
            updated_at="2026-12-07T09:10:00+00:00",
        ),
        [],
    )
    _ = (first, second)
    rows = [
        (_execution(state="running"), []),
        (
            _execution(
                execution_id="EX-20261207-002",
                state="paused",
                profile="default",
                created_at="2026-12-07T09:00:00+00:00",
                updated_at="2026-12-07T09:10:00+00:00",
            ),
            [],
        ),
    ]
    page = project_collection(rows, ListQuery(status="paused", sort="recent", limit=10))
    assert not isinstance(page, Exception)
    assert page.counts.total == 2
    assert page.counts.paused == 1
    assert page.counts.active == 1
    assert [item.id for item in page.items] == ["EX-20261207-002"]


def test_collection_cursor_and_unknown_cursor() -> None:
    rows = [
        (
            _execution(
                execution_id=f"EX-20261207-{index:03d}",
                updated_at=f"2026-12-07T10:{index:02d}:00+00:00",
            ),
            [],
        )
        for index in range(1, 4)
    ]
    page = project_collection(rows, ListQuery(sort="created", limit=1))
    assert not isinstance(page, Exception)
    assert len(page.items) == 1
    assert page.next_cursor == page.items[0].id
    nxt = project_collection(rows, ListQuery(sort="created", limit=1, cursor=page.next_cursor))
    assert not isinstance(nxt, Exception)
    assert nxt.items[0].id != page.items[0].id
    missing = project_collection(rows, ListQuery(cursor="missing"))
    assert isinstance(missing, ValueError)
    assert str(missing) == "unknown cursor"


def test_dependency_forest_places_a_shared_child_once() -> None:
    parent_a = _objective(objective_id="obj-001", sequence=1, title="Analyze")
    parent_b = _objective(objective_id="obj-002", sequence=2, title="Document")
    child = _objective(
        objective_id="obj-003",
        sequence=3,
        title="Port",
        depends_on=["obj-001", "obj-002"],
    )
    detail = project_detail(_execution(), [parent_a, parent_b, child], [])
    by_id = {item.objective_id: item for item in detail.objectives}
    assert detail.dependency_cycle is False
    assert detail.objective_roots == ["obj-001", "obj-002"]
    assert by_id["obj-001"].child_ids == ["obj-003"]
    assert by_id["obj-002"].child_ids == []
    assert by_id["obj-003"].depends_on == ["obj-001", "obj-002"]
    assert detail.git.available is False
    assert detail.evidence.available is False
    assert detail.evidence.items == []
    assert detail.resources.token_consumption is None
    assert detail.resources.elapsed_available is True


def test_dependency_cycle_drops_the_back_edge() -> None:
    first = _objective(objective_id="obj-001", sequence=1, depends_on=["obj-002"])
    second = _objective(objective_id="obj-002", sequence=2, depends_on=["obj-001"])
    detail = project_detail(_execution(), [first, second], [])
    assert detail.dependency_cycle is True
    by_id = {item.objective_id: item for item in detail.objectives}
    assert by_id["obj-001"].child_ids == ["obj-002"]
    assert by_id["obj-002"].child_ids == []


def test_event_page_dedupes_and_filters() -> None:
    created = _event(event_id="evt-1", timestamp="2026-12-07T10:00:00+00:00")
    duplicate = _event(event_id="evt-1", timestamp="2026-12-07T10:00:00+00:00")
    started = _event(
        event_id="evt-2",
        event="objective.state.changed",
        timestamp="2026-12-07T10:05:00+00:00",
        objective_id="obj-001",
        from_state="ready",
        to_state="running",
    )
    blocked = _event(
        event_id="evt-3",
        event="execution.blocked",
        timestamp="2026-12-07T10:20:00+00:00",
        from_state="running",
        to_state="blocked",
    )
    events = [created, duplicate, started, blocked]
    assert len(dedupe_events(events)) == 3
    page = project_events(
        events, limit=1, cursor=None, order="asc", event_name=None, objective_id=None, after=None, before=None
    )
    assert not isinstance(page, Exception)
    assert [item.event_id for item in page.items] == ["evt-1"]
    assert page.items[0].sequence == 0
    assert page.next_cursor == "evt-1"
    nxt = project_events(
        events,
        limit=10,
        cursor="evt-1",
        order="asc",
        event_name=None,
        objective_id=None,
        after=None,
        before=None,
    )
    assert not isinstance(nxt, Exception)
    assert [item.event_id for item in nxt.items] == ["evt-2", "evt-3"]
    scoped = project_events(
        events,
        limit=10,
        cursor=None,
        order="asc",
        event_name=None,
        objective_id="obj-001",
        after=None,
        before=None,
    )
    assert not isinstance(scoped, Exception)
    assert [item.event_id for item in scoped.items] == ["evt-2"]
    detail = project_detail(
        _execution(state="blocked"),
        [_objective(state="running")],
        events,
        now=datetime(2026, 12, 7, 10, 40, tzinfo=timezone.utc),
    )
    assert [item.event_id for item in detail.decisions] == ["evt-3"]
    assert detail.decisions[0].kind == "blocker"
    assert detail.decisions[0].source == "durable_event"
    assert detail.objectives[0].started_at == "2026-12-07T10:05:00+00:00"
    assert detail.objectives[0].verified_complete is False
    assert detail.resources.elapsed_seconds == 40 * 60
