#!/usr/bin/env python
"""ExecutionService creates, transitions, and rebuilds an execution from its log."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from metagit.core.execution import (
    SCHEMA_VERSION,
    Execution,
    ExecutionObjective,
    ExecutionService,
    ProgressSnapshot,
)
from metagit.core.execution.events import ExecutionEventStore
from metagit.core.execution.paths import events_file, manifest_file, objective_file, sequence_file
from metagit.core.execution.service import _save_objective

_GOAL = "ship the framework"


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def _service(tmp_path: Path) -> ExecutionService:
    return ExecutionService(str(tmp_path))


def _create(service: ExecutionService, **overrides: object) -> Execution:
    fields: dict[str, object] = {
        "name": "demo",
        "goal": _GOAL,
        "profile": "nightshift",
        "repository": "metagit-cli",
        "workdir": "/work/metagit-cli",
        "actor": "tester",
    }
    fields.update(overrides)
    result = service.create(**fields)  # type: ignore[arg-type]
    assert isinstance(result, Execution), result
    return result


def _files(session: str, execution_id: str) -> tuple[str, str]:
    return (
        manifest_file(session, execution_id).read_text(encoding="utf-8"),
        events_file(session, execution_id).read_text(encoding="utf-8"),
    )


def _transition(service: ExecutionService, execution_id: str, *targets: str) -> Execution:
    current: Execution | None = None
    for target in targets:
        moved = service.transition(execution_id, target, actor="tester")
        assert isinstance(moved, Execution), moved
        current = moved
    assert current is not None
    return current


def _pass_objective(service: ExecutionService, execution_id: str, objective_id: str) -> ExecutionObjective:
    current: ExecutionObjective | None = None
    for target in ("ready", "running", "validating"):
        moved = service.transition_objective(execution_id, objective_id, target, actor="tester")
        assert isinstance(moved, ExecutionObjective), moved
        current = moved
    passed = service.transition_objective(
        execution_id,
        objective_id,
        "passed",
        actor="tester",
        validation_satisfied=True,
    )
    assert isinstance(passed, ExecutionObjective), passed
    assert passed.state == "passed"
    assert current is not None
    return passed


def test_create_persists_draft_and_created_event(tmp_path: Path) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    execution = _create(service)
    today = _today()
    assert execution.execution_id == f"NS-{today}-001"
    assert "/" not in execution.execution_id and ".." not in execution.execution_id
    assert execution.state == "draft"
    assert execution.original_goal == _GOAL
    assert execution.name == "demo"
    assert execution.repository == "metagit-cli"
    assert execution.workdir == "/work/metagit-cli"
    assert execution.profile == "nightshift"
    assert execution.schema_version == SCHEMA_VERSION
    assert execution.plan_revision == 0
    assert execution.active_objective_id is None
    assert execution.created_at == execution.updated_at
    stored = json.loads(manifest_file(session, execution.execution_id).read_text(encoding="utf-8"))
    assert stored["state"] == "draft"
    assert stored["original_goal"] == _GOAL
    shown = ExecutionService(session).show(execution.execution_id)
    assert shown == execution
    rows = service.events(execution.execution_id)
    assert isinstance(rows, list)
    assert len(rows) == 1
    created = rows[0]
    assert created.event == "execution.created"
    assert created.actor == "tester"
    assert created.execution_id == execution.execution_id
    assert created.to_state == "draft"
    assert created.schema_version == SCHEMA_VERSION
    before = _files(session, execution.execution_id)
    assert service.show(execution.execution_id) == execution
    assert service.events(execution.execution_id) == rows
    assert _files(session, execution.execution_id) == before
    other = _create(service, name="other", profile="migration", goal="migrate")
    assert other.execution_id == f"EX-{today}-002"
    listed = service.list_executions()
    assert isinstance(listed, list)
    assert {item.execution_id for item in listed} == {execution.execution_id, other.execution_id}
    source = Path(ExecutionService.__module__.replace(".", "/") + ".py")
    text = (Path("src") / source).read_text(encoding="utf-8")
    assert "metagit.core.aos" not in text
    assert "hermes" not in text.lower()
    assert "gitpython" not in text.lower()


def test_create_does_not_replace_an_existing_execution_directory(tmp_path: Path) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    original = _create(service)
    execution_id = original.execution_id
    manifest_before = manifest_file(session, execution_id).read_text(encoding="utf-8")
    events_before = events_file(session, execution_id).read_text(encoding="utf-8")
    sequence_file(session).unlink()
    result = service.create(
        name="intruder",
        goal="replaced goal",
        profile="nightshift",
        repository="metagit-cli",
        workdir="/work/other",
        actor="tester",
    )
    assert isinstance(result, Execution)
    assert result.execution_id != execution_id
    assert result.original_goal == "replaced goal"
    assert manifest_file(session, execution_id).read_text(encoding="utf-8") == manifest_before
    assert json.loads(manifest_before)["original_goal"] == _GOAL
    assert events_file(session, execution_id).read_text(encoding="utf-8") == events_before
    shown = service.show(execution_id)
    assert isinstance(shown, Execution)
    assert shown.original_goal == _GOAL
    assert shown.name == original.name


def test_draft_to_completed_writes_no_event(tmp_path: Path) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    execution = _create(service)
    before = _files(session, execution.execution_id)
    result = service.transition(
        execution.execution_id,
        "completed",
        actor="tester",
        acceptance_satisfied=True,
    )
    assert isinstance(result, ValueError)
    assert "draft -> completed" in str(result)
    assert _files(session, execution.execution_id) == before
    shown = service.show(execution.execution_id)
    assert isinstance(shown, Execution)
    assert shown.state == "draft"


def test_pause_and_resume_round_trip_running(tmp_path: Path) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    execution = _create(service)
    execution_id = execution.execution_id
    ready = _transition(service, execution_id, "initializing", "planning", "ready")
    assert ready.state == "ready"
    before = _files(session, execution_id)
    too_early = service.pause(execution_id, actor="tester")
    assert isinstance(too_early, ValueError)
    assert _files(session, execution_id) == before
    running = service.transition(execution_id, "running", actor="tester")
    assert isinstance(running, Execution)
    assert running.state == "running"
    paused = service.pause(execution_id, actor="tester")
    assert isinstance(paused, Execution)
    assert paused.state == "paused"
    resumed = service.resume(execution_id, actor="tester")
    assert isinstance(resumed, Execution)
    assert resumed.state == "running"
    rows = service.events(execution_id)
    assert isinstance(rows, list)
    assert [event.event for event in rows] == [
        "execution.created",
        "execution.initialized",
        "execution.state.changed",
        "execution.plan.created",
        "execution.started",
        "execution.paused",
        "execution.resumed",
    ]
    assert rows[2].from_state == "initializing"
    assert rows[2].to_state == "planning"
    assert rows[4].from_state == "ready"
    assert rows[4].to_state == "running"
    assert rows[5].event == "execution.paused"
    assert rows[6].from_state == "paused"
    assert rows[6].to_state == "running"
    resume_again = service.resume(execution_id, actor="tester")
    assert isinstance(resume_again, ValueError)
    shown = service.show(execution_id)
    assert isinstance(shown, Execution)
    assert shown.state == "running"


def test_cancelled_failed_and_blocked_append_named_events(tmp_path: Path) -> None:
    service = _service(tmp_path)
    cancelled = _create(service, name="cancel-me")
    cancelled_result = service.transition(cancelled.execution_id, "cancelled", actor="tester")
    assert isinstance(cancelled_result, Execution)
    assert cancelled_result.state == "cancelled"
    cancelled_events = service.events(cancelled.execution_id)
    assert isinstance(cancelled_events, list)
    assert cancelled_events[-1].event == "execution.cancelled"

    failed = _create(service, name="fail-me")
    _transition(service, failed.execution_id, "initializing")
    failed_result = service.transition(failed.execution_id, "failed", actor="tester")
    assert isinstance(failed_result, Execution)
    assert failed_result.state == "failed"
    failed_events = service.events(failed.execution_id)
    assert isinstance(failed_events, list)
    assert failed_events[-1].event == "execution.failed"

    blocked = _create(service, name="block-me")
    _transition(service, blocked.execution_id, "initializing", "planning", "ready", "running")
    waiting = service.transition(blocked.execution_id, "awaiting_approval", actor="tester")
    assert isinstance(waiting, Execution)
    assert waiting.state == "awaiting_approval"
    waiting_events = service.events(blocked.execution_id)
    assert isinstance(waiting_events, list)
    assert waiting_events[-1].event == "execution.state.changed"
    assert waiting_events[-1].from_state == "running"
    assert waiting_events[-1].to_state == "awaiting_approval"
    resumed_run = service.transition(blocked.execution_id, "running", actor="tester")
    assert isinstance(resumed_run, Execution)
    running_events = service.events(blocked.execution_id)
    assert isinstance(running_events, list)
    assert running_events[-1].event == "execution.state.changed"
    blocked_result = service.transition(blocked.execution_id, "blocked", actor="tester")
    assert isinstance(blocked_result, Execution)
    assert blocked_result.state == "blocked"
    blocked_events = service.events(blocked.execution_id)
    assert isinstance(blocked_events, list)
    assert blocked_events[-1].event == "execution.blocked"


def test_ready_waits_until_every_dependency_passed(tmp_path: Path) -> None:
    service = _service(tmp_path)
    execution = _create(service)
    execution_id = execution.execution_id
    first = service.add_objective(
        execution_id,
        title="First",
        outcome="one",
        acceptance=["a"],
        actor="tester",
    )
    assert isinstance(first, ExecutionObjective), first
    assert first.objective_id == "obj-001"
    assert first.sequence == 1
    assert first.state == "pending"
    second = service.add_objective(
        execution_id,
        title="Second",
        outcome="two",
        acceptance=["b"],
        depends_on=[first.objective_id],
        actor="tester",
    )
    assert isinstance(second, ExecutionObjective), second
    assert second.objective_id == "obj-002"
    assert second.sequence == 2
    assert second.depends_on == [first.objective_id]
    denied = service.transition_objective(execution_id, second.objective_id, "ready", actor="tester")
    assert isinstance(denied, ValueError)
    assert "dependencies_satisfied" in str(denied)
    listed = service.list_objectives(execution_id)
    assert isinstance(listed, list)
    assert [item.state for item in listed] == ["pending", "pending"]
    created_events = service.events(execution_id)
    assert isinstance(created_events, list)
    assert [event.event for event in created_events] == [
        "execution.created",
        "objective.created",
        "objective.created",
    ]
    assert created_events[1].objective_id == "obj-001"
    _pass_objective(service, execution_id, first.objective_id)
    ready = service.transition_objective(execution_id, second.objective_id, "ready", actor="tester")
    assert isinstance(ready, ExecutionObjective), ready
    assert ready.state == "ready"
    progress = service.progress(execution_id)
    assert isinstance(progress, ProgressSnapshot)
    assert progress.verified_progress == 0.5
    assert progress.objectives_passed == 1
    assert progress.objectives_remaining == 1
    assert progress.acceptance_verified == 1
    assert progress.acceptance_total == 2


def test_ready_allows_a_skipped_dependency(tmp_path: Path) -> None:
    service = _service(tmp_path)
    execution = _create(service)
    execution_id = execution.execution_id
    first = service.add_objective(execution_id, title="Skip", outcome="skip", acceptance=[], actor="tester")
    second = service.add_objective(
        execution_id,
        title="Next",
        outcome="go",
        acceptance=[],
        depends_on=[first.objective_id],
        actor="tester",
    )
    assert isinstance(first, ExecutionObjective)
    assert isinstance(second, ExecutionObjective)
    skipped = service.transition_objective(execution_id, first.objective_id, "skipped", actor="tester")
    assert isinstance(skipped, ExecutionObjective), skipped
    assert skipped.state == "skipped"
    ready = service.transition_objective(execution_id, second.objective_id, "ready", actor="tester")
    assert isinstance(ready, ExecutionObjective), ready
    assert ready.state == "ready"


def test_passed_requires_validation_evidence(tmp_path: Path) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    execution = _create(service)
    objective = service.add_objective(
        execution.execution_id,
        title="Check",
        outcome="checked",
        acceptance=["evidence"],
        actor="tester",
    )
    assert isinstance(objective, ExecutionObjective), objective
    for target in ("ready", "running", "validating"):
        moved = service.transition_objective(execution.execution_id, objective.objective_id, target, actor="tester")
        assert isinstance(moved, ExecutionObjective), moved
    before = _files(session, execution.execution_id)
    objective_path = objective_file(session, execution.execution_id, objective.objective_id)
    objective_before = objective_path.read_text(encoding="utf-8")
    denied = service.transition_objective(
        execution.execution_id,
        objective.objective_id,
        "passed",
        actor="tester",
        validation_satisfied=False,
    )
    assert isinstance(denied, ValueError)
    assert "validation_satisfied" in str(denied)
    assert _files(session, execution.execution_id) == before
    assert objective_path.read_text(encoding="utf-8") == objective_before
    passed = service.transition_objective(
        execution.execution_id,
        objective.objective_id,
        "passed",
        actor="tester",
        validation_satisfied=True,
    )
    assert isinstance(passed, ExecutionObjective)
    assert passed.state == "passed"
    last = service.events(execution.execution_id)
    assert isinstance(last, list)
    assert last[-1].event == "objective.state.changed"
    assert last[-1].to_state == "passed"
    assert last[-1].objective_id == objective.objective_id
    progress = service.progress(execution.execution_id)
    assert isinstance(progress, ProgressSnapshot)
    assert progress.verified_progress == 1.0
    assert progress.objectives_passed == 1
    assert progress.acceptance_verified == 1
    assert progress.acceptance_total == 1


def test_completed_requires_acceptance_evidence(tmp_path: Path) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    execution = _create(service)
    execution_id = execution.execution_id
    current = _transition(
        service,
        execution_id,
        "initializing",
        "planning",
        "ready",
        "running",
        "validating",
        "finalizing",
    )
    assert current.state == "finalizing"
    before = _files(session, execution_id)
    denied = service.transition(execution_id, "completed", actor="tester", acceptance_satisfied=False)
    assert isinstance(denied, ValueError)
    assert "acceptance_satisfied" in str(denied)
    assert _files(session, execution_id) == before
    shown = service.show(execution_id)
    assert isinstance(shown, Execution)
    assert shown.state == "finalizing"
    completed = service.transition(execution_id, "completed", actor="tester", acceptance_satisfied=True)
    assert isinstance(completed, Execution)
    assert completed.state == "completed"
    rows = service.events(execution_id)
    assert isinstance(rows, list)
    assert [event.event for event in rows] == [
        "execution.created",
        "execution.initialized",
        "execution.state.changed",
        "execution.plan.created",
        "execution.started",
        "execution.state.changed",
        "execution.state.changed",
        "execution.completed",
    ]
    assert rows[5].from_state == "running"
    assert rows[5].to_state == "validating"
    assert rows[6].from_state == "validating"
    assert rows[6].to_state == "finalizing"
    assert rows[7].event == "execution.completed"
    assert rows[7].to_state == "completed"
    assert rows[7].payload.get("acceptance_satisfied") is True


def test_add_objective_rejects_ids_that_escape_the_directory(tmp_path: Path) -> None:
    service = _service(tmp_path)
    execution = _create(service)
    for unsafe in ("../escape", "obj/001", "obj-001/../../x", ".."):
        result = service.add_objective(
            execution.execution_id,
            title="bad",
            outcome="no",
            acceptance=[],
            objective_id=unsafe,
            actor="tester",
        )
        assert isinstance(result, ValueError)
    listed = service.list_objectives(execution.execution_id)
    assert listed == []
    for unsafe in ("../escape", "a/b", ".."):
        assert isinstance(service.show(unsafe), ValueError)
        assert isinstance(service.events(unsafe), ValueError)
        assert isinstance(service.rebuild(unsafe), ValueError)
        assert isinstance(service.list_objectives(unsafe), ValueError)
    missing = service.show("NS-20261206-999")
    assert isinstance(missing, FileNotFoundError)


def test_rebuild_ignores_duplicate_event_id(tmp_path: Path) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    execution = _create(service)
    path = events_file(session, execution.execution_id)
    original = path.read_text(encoding="utf-8")
    raw = json.loads(original.strip())
    # Legal next step from draft. Dedup must drop it; an illegal target would hide a missing seen-set.
    raw["event"] = "execution.initialized"
    raw["from_state"] = None
    raw["to_state"] = "initializing"
    raw["payload"] = {}
    assert raw["event_id"] == json.loads(original.strip())["event_id"]
    text = original if original.endswith("\n") else original + "\n"
    path.write_text(text + json.dumps(raw) + "\n", encoding="utf-8")
    rebuilt = service.rebuild(execution.execution_id)
    assert isinstance(rebuilt, Execution), rebuilt
    assert rebuilt.state == "draft"
    assert rebuilt.original_goal == _GOAL
    assert rebuilt.name == execution.name
    shown = service.show(execution.execution_id)
    assert isinstance(shown, Execution)
    assert shown.state == "draft"


def test_rebuild_excludes_truncated_jsonl_tail(tmp_path: Path) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    execution = _create(service)
    moved = service.transition(execution.execution_id, "initializing", actor="tester")
    assert isinstance(moved, Execution)
    path = events_file(session, execution.execution_id)
    truncated = '{"event_id": "evt-trunc"'
    path.write_text(path.read_text(encoding="utf-8") + truncated, encoding="utf-8")
    before = path.read_text(encoding="utf-8")
    listed = service.events(execution.execution_id)
    assert isinstance(listed, list)
    assert [item.event for item in listed] == ["execution.created", "execution.initialized"]
    assert path.read_text(encoding="utf-8") == before
    rebuilt = service.rebuild(execution.execution_id)
    assert isinstance(rebuilt, Execution), rebuilt
    assert rebuilt.state == "initializing"
    remaining = path.read_text(encoding="utf-8")
    assert "evt-trunc" not in remaining
    assert ExecutionEventStore(session, execution.execution_id).quarantine() == [truncated]
    shown = service.show(execution.execution_id)
    assert isinstance(shown, Execution)
    assert shown.state == "initializing"


def test_rebuild_restores_manifest_rewritten_to_completed(tmp_path: Path) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    execution = _create(service)
    path = manifest_file(session, execution.execution_id)
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["state"] = "completed"
    path.write_text(json.dumps(raw) + "\n", encoding="utf-8")
    shown = service.show(execution.execution_id)
    assert isinstance(shown, Execution)
    assert shown.state == "completed"
    event_before = events_file(session, execution.execution_id).read_text(encoding="utf-8")
    rebuilt = service.rebuild(execution.execution_id)
    assert isinstance(rebuilt, Execution), rebuilt
    assert rebuilt.state == "draft"
    assert rebuilt.original_goal == _GOAL
    assert service.show(execution.execution_id).state == "draft"  # type: ignore[union-attr]
    assert events_file(session, execution.execution_id).read_text(encoding="utf-8") == event_before
    again = service.rebuild(execution.execution_id)
    assert isinstance(again, Execution), again
    assert again.state == "draft"
    assert events_file(session, execution.execution_id).read_text(encoding="utf-8") == event_before


def test_rebuild_rejects_a_foreign_schema_before_replay(tmp_path: Path) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    execution = _create(service)
    path = events_file(session, execution.execution_id)
    raw = json.loads(path.read_text(encoding="utf-8").strip())
    raw["schema_version"] = "9.9.9"
    foreign = json.dumps(raw) + "\n"
    path.write_text(foreign, encoding="utf-8")
    rebuilt = service.rebuild(execution.execution_id)
    assert isinstance(rebuilt, Exception)
    assert SCHEMA_VERSION in str(rebuilt)
    assert path.read_text(encoding="utf-8") == foreign
    shown = service.show(execution.execution_id)
    assert isinstance(shown, Execution)
    assert shown.state == "draft"
    assert shown.original_goal == _GOAL


def test_explicit_objective_id_does_not_block_the_next_default(tmp_path: Path) -> None:
    service = _service(tmp_path)
    execution = _create(service)
    explicit = service.add_objective(
        execution.execution_id,
        title="Second slot",
        outcome="held",
        acceptance=["kept"],
        objective_id="obj-002",
        actor="tester",
    )
    assert isinstance(explicit, ExecutionObjective), explicit
    assert explicit.objective_id == "obj-002"
    assert explicit.sequence == 1
    default = service.add_objective(
        execution.execution_id,
        title="First free",
        outcome="open",
        acceptance=["new"],
        actor="tester",
    )
    assert isinstance(default, ExecutionObjective), default
    assert default.objective_id == "obj-001"
    assert default.sequence == 2
    listed = service.list_objectives(execution.execution_id)
    assert isinstance(listed, list)
    assert [item.objective_id for item in listed] == ["obj-002", "obj-001"]


def test_add_objective_returns_objective_when_touch_fails(tmp_path: Path, monkeypatch: object) -> None:
    service = _service(tmp_path)
    execution = _create(service)

    def _fail_touch(self: ExecutionService, execution: Execution, timestamp: str) -> OSError:
        del self, execution, timestamp
        return OSError("touch failed")

    monkeypatch.setattr(ExecutionService, "_touch", _fail_touch)  # type: ignore[attr-defined]
    added = service.add_objective(
        execution.execution_id,
        title="Keep",
        outcome="stored",
        acceptance=["a"],
        actor="tester",
    )
    assert isinstance(added, ExecutionObjective), added
    assert added.objective_id == "obj-001"
    rows = service.events(execution.execution_id)
    assert isinstance(rows, list)
    assert [event.event for event in rows].count("objective.created") == 1
    shown = service.show(execution.execution_id)
    assert isinstance(shown, Execution)
    assert shown.updated_at == execution.updated_at


def test_add_objective_retry_does_not_mint_a_second_objective(tmp_path: Path, monkeypatch: object) -> None:
    service = _service(tmp_path)
    execution = _create(service)
    calls = {"n": 0}

    def _flaky(session_root: str, objective: ExecutionObjective) -> None | Exception:
        calls["n"] += 1
        if calls["n"] == 1:
            return OSError("objective write failed")
        return _save_objective(session_root, objective)

    monkeypatch.setattr("metagit.core.execution.service._save_objective", _flaky)  # type: ignore[attr-defined]
    kwargs = {
        "title": "Only once",
        "outcome": "stored",
        "acceptance": ["a"],
        "actor": "tester",
    }
    failed = service.add_objective(execution.execution_id, **kwargs)  # type: ignore[arg-type]
    assert isinstance(failed, OSError)
    repaired = service.add_objective(execution.execution_id, **kwargs)  # type: ignore[arg-type]
    assert isinstance(repaired, ExecutionObjective), repaired
    assert repaired.objective_id == "obj-001"
    listed = service.list_objectives(execution.execution_id)
    assert isinstance(listed, list)
    assert [item.objective_id for item in listed] == ["obj-001"]
    rows = service.events(execution.execution_id)
    assert isinstance(rows, list)
    assert [event.event for event in rows].count("objective.created") == 1


def test_transition_objective_returns_objective_when_touch_fails(tmp_path: Path, monkeypatch: object) -> None:
    service = _service(tmp_path)
    execution = _create(service)
    added = service.add_objective(
        execution.execution_id,
        title="Move",
        outcome="ready",
        acceptance=[],
        actor="tester",
    )
    assert isinstance(added, ExecutionObjective), added

    def _fail_touch(self: ExecutionService, execution: Execution, timestamp: str) -> OSError:
        del self, execution, timestamp
        return OSError("touch failed")

    monkeypatch.setattr(ExecutionService, "_touch", _fail_touch)  # type: ignore[attr-defined]
    moved = service.transition_objective(execution.execution_id, added.objective_id, "ready", actor="tester")
    assert isinstance(moved, ExecutionObjective), moved
    assert moved.state == "ready"
    rows = service.events(execution.execution_id)
    assert isinstance(rows, list)
    assert rows[-1].event == "objective.state.changed"
    assert rows[-1].from_state == "pending"
    assert rows[-1].to_state == "ready"


def test_create_rebuilds_a_missing_manifest_after_the_event_is_stored(tmp_path: Path, monkeypatch: object) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    real_append = ExecutionEventStore.append

    def _append_and_drop_manifest(
        self: ExecutionEventStore,
        event: object,
        *,
        handle: object = None,
    ) -> object:
        result = real_append(self, event, handle=handle)  # type: ignore[arg-type]
        if not isinstance(result, Exception):
            manifest_file(session, result.execution_id).unlink(missing_ok=True)
        return result

    monkeypatch.setattr(ExecutionEventStore, "append", _append_and_drop_manifest)  # type: ignore[attr-defined]
    created = service.create(
        name="demo",
        goal=_GOAL,
        profile="nightshift",
        repository="metagit-cli",
        workdir="/work/metagit-cli",
        actor="tester",
    )
    assert isinstance(created, Execution), created
    assert manifest_file(session, created.execution_id).is_file()
    stored = json.loads(manifest_file(session, created.execution_id).read_text(encoding="utf-8"))
    assert stored["original_goal"] == _GOAL
    rows = service.events(created.execution_id)
    assert isinstance(rows, list)
    assert [event.event for event in rows] == ["execution.created"]


def test_sequence_file_is_replaced_rather_than_rewritten(tmp_path: Path) -> None:
    session = str(tmp_path)
    service = _service(tmp_path)
    _create(service)
    path = sequence_file(session)
    first_inode = path.stat().st_ino
    _create(service, name="other", profile="migration", goal="migrate")
    assert path.stat().st_ino != first_inode
    assert json.loads(path.read_text(encoding="utf-8"))["seq"] == 2
    assert list(path.parent.glob("*.tmp")) == []


def test_overlapping_transitions_append_one_event(tmp_path: Path) -> None:
    service = _service(tmp_path)
    execution = _create(service)
    barrier = threading.Barrier(2)
    results: list[object] = []

    def _move() -> None:
        barrier.wait()
        results.append(service.transition(execution.execution_id, "initializing", actor="tester"))

    threads = [threading.Thread(target=_move) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()
    successes = [item for item in results if isinstance(item, Execution)]
    failures = [item for item in results if isinstance(item, ValueError)]
    assert len(successes) == 1
    assert len(failures) == 1
    assert successes[0].state == "initializing"
    rows = service.events(execution.execution_id)
    assert isinstance(rows, list)
    assert [event.event for event in rows] == ["execution.created", "execution.initialized"]
    assert rows[1].from_state == "draft"
    assert rows[1].to_state == "initializing"
