#!/usr/bin/env python
"""Event log recovery and atomic manifest persistence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from metagit.core.execution import SCHEMA_VERSION, Execution, ExecutionEvent
from metagit.core.execution.events import ExecutionEventStore
from metagit.core.execution.paths import (
    events_file,
    execution_dir,
    executions_root,
    manifest_file,
    objective_file,
    sequence_file,
)
from metagit.core.execution.store import ManifestStore
from metagit.core.workspace.root_resolver import resolve_session_root

_NOW = "2026-12-06T00:00:00+00:00"


def _execution(**overrides: object) -> Execution:
    fields: dict[str, object] = {
        "execution_id": "EX-1",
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


def _event(**overrides: object) -> ExecutionEvent:
    fields: dict[str, object] = {
        "event_id": "evt-1",
        "execution_id": "EX-1",
        "event": "execution.created",
        "timestamp": _NOW,
        "actor": "tester",
        "payload": {},
    }
    fields.update(overrides)
    return ExecutionEvent(**fields)  # type: ignore[arg-type]


def test_paths_use_session_root_layout(tmp_path: Path) -> None:
    session = str(tmp_path)
    root = Path(resolve_session_root(session)) / ".metagit" / "executions"
    assert executions_root(session) == root
    assert execution_dir(session, "EX-1") == root / "EX-1"
    assert manifest_file(session, "EX-1") == root / "EX-1" / "manifest.json"
    assert events_file(session, "EX-1") == root / "EX-1" / "events.jsonl"
    assert objective_file(session, "EX-1", "obj-001") == root / "EX-1" / "objectives" / "obj-001.json"
    assert sequence_file(session) == root / ".sequence.json"


def test_append_writes_one_jsonl_event(tmp_path: Path) -> None:
    session = str(tmp_path)
    store = ExecutionEventStore(session, "EX-1")
    result = store.append(_event())
    assert isinstance(result, ExecutionEvent)
    assert result.event_id == "evt-1"
    assert result.schema_version == SCHEMA_VERSION
    listed = store.list_events()
    assert isinstance(listed, list)
    assert [item.event_id for item in listed] == ["evt-1"]
    raw_lines = events_file(session, "EX-1").read_text(encoding="utf-8").splitlines()
    assert len(raw_lines) == 1
    assert json.loads(raw_lines[0])["event"] == "execution.created"


def test_duplicate_event_id_returns_existing_event(tmp_path: Path) -> None:
    session = str(tmp_path)
    store = ExecutionEventStore(session, "EX-1")
    first = store.append(_event(event_id="evt-dup", event="execution.created", actor="tester"))
    second = store.append(_event(event_id="evt-dup", event="execution.started", actor="other"))
    assert isinstance(first, ExecutionEvent)
    assert isinstance(second, ExecutionEvent)
    assert second.event == "execution.created"
    assert second.actor == "tester"
    listed = store.list_events()
    assert isinstance(listed, list)
    assert [item.event_id for item in listed] == ["evt-dup"]
    assert len(events_file(session, "EX-1").read_text(encoding="utf-8").splitlines()) == 1


def test_append_rejects_schema_version_other_than_locked(tmp_path: Path) -> None:
    session = str(tmp_path)
    store = ExecutionEventStore(session, "EX-1")
    with pytest.raises(ValidationError):
        _event(schema_version="0.9.0")
    dumped = _event().model_dump()
    dumped["schema_version"] = "0.9.0"
    bypassed = ExecutionEvent.model_construct(**dumped)
    result = store.append(bypassed)
    assert isinstance(result, Exception)
    assert SCHEMA_VERSION in str(result)
    assert not events_file(session, "EX-1").exists()
    secret = _event().model_dump()
    secret["payload"] = {"nested": {"api_key": "hidden"}}
    rejected = store.append(ExecutionEvent.model_construct(**secret))
    assert isinstance(rejected, Exception)
    assert not events_file(session, "EX-1").exists()


def test_truncated_last_line_is_quarantined(tmp_path: Path) -> None:
    session = str(tmp_path)
    store = ExecutionEventStore(session, "EX-1")
    assert isinstance(store.append(_event(event_id="evt-1")), ExecutionEvent)
    assert isinstance(store.append(_event(event_id="evt-2", event="execution.started")), ExecutionEvent)
    path = events_file(session, "EX-1")
    truncated = '{"event_id": "evt-trunc"'
    path.write_text(path.read_text(encoding="utf-8") + truncated, encoding="utf-8")
    listed = store.list_events()
    assert isinstance(listed, list)
    assert [item.event_id for item in listed] == ["evt-1", "evt-2"]
    remaining = path.read_text(encoding="utf-8")
    assert "evt-trunc" not in remaining
    assert [json.loads(line)["event_id"] for line in remaining.splitlines() if line.strip()] == ["evt-1", "evt-2"]
    assert store.quarantine() == [truncated]
    again = store.list_events()
    assert isinstance(again, list)
    assert [item.event_id for item in again] == ["evt-1", "evt-2"]
    assert store.quarantine() == [truncated]


def test_append_quarantines_truncated_tail_before_new_event(tmp_path: Path) -> None:
    """A torn suffix is quarantined before append, and the new event stays listed."""
    session = str(tmp_path)
    store = ExecutionEventStore(session, "EX-1")
    assert isinstance(store.append(_event(event_id="evt-1")), ExecutionEvent)
    path = events_file(session, "EX-1")
    truncated = '{"event_id": "evt-trunc"'
    path.write_text(path.read_text(encoding="utf-8") + truncated, encoding="utf-8")
    appended = store.append(_event(event_id="evt-2", event="execution.started"))
    assert isinstance(appended, ExecutionEvent)
    assert appended.event_id == "evt-2"
    listed = store.list_events()
    assert isinstance(listed, list)
    assert [item.event_id for item in listed] == ["evt-1", "evt-2"]
    assert store.quarantine() == [truncated]


def test_manifest_loads_after_atomic_save(tmp_path: Path) -> None:
    session = str(tmp_path)
    store = ManifestStore(session, "EX-1")
    assert store.load() is None
    execution = _execution()
    assert store.save(execution) is None
    loaded = store.load()
    assert isinstance(loaded, Execution)
    assert loaded.model_dump() == execution.model_dump()
    path = manifest_file(session, "EX-1")
    assert json.loads(path.read_text(encoding="utf-8"))["original_goal"] == "ship the framework"
    assert list(path.parent.glob("*.tmp")) == []
    updated = execution.model_copy(update={"state": "initializing", "updated_at": "2026-12-06T01:00:00+00:00"})
    assert store.save(updated) is None
    replaced = store.load()
    assert isinstance(replaced, Execution)
    assert replaced.state == "initializing"
    assert replaced.original_goal == "ship the framework"
    assert list(path.parent.glob("*.tmp")) == []


def test_append_repairs_a_complete_event_missing_its_newline(tmp_path: Path) -> None:
    """A finished JSON object with no newline stays readable after the next append."""
    session = str(tmp_path)
    store = ExecutionEventStore(session, "EX-1")
    assert isinstance(store.append(_event(event_id="evt-1")), ExecutionEvent)
    path = events_file(session, "EX-1")
    path.write_text(path.read_text(encoding="utf-8").rstrip("\n"), encoding="utf-8")
    assert not path.read_text(encoding="utf-8").endswith("\n")
    appended = store.append(_event(event_id="evt-2", event="execution.started"))
    assert isinstance(appended, ExecutionEvent)
    assert appended.event_id == "evt-2"
    listed = store.list_events()
    assert isinstance(listed, list)
    assert [item.event_id for item in listed] == ["evt-1", "evt-2"]
    raw = path.read_text(encoding="utf-8")
    assert raw.endswith("\n")
    lines = [line for line in raw.splitlines() if line.strip()]
    assert [json.loads(line)["event_id"] for line in lines] == ["evt-1", "evt-2"]


def test_append_leaves_a_non_event_tail_unchanged(tmp_path: Path) -> None:
    session = str(tmp_path)
    store = ExecutionEventStore(session, "EX-1")
    assert isinstance(store.append(_event(event_id="evt-1")), ExecutionEvent)
    path = events_file(session, "EX-1")
    bad = '{"event_id": "evt-x"}'
    path.write_text(path.read_text(encoding="utf-8") + bad, encoding="utf-8")
    before = path.read_text(encoding="utf-8")
    assert not before.endswith("\n")
    rejected = store.append(_event(event_id="evt-2", event="execution.started"))
    assert isinstance(rejected, Exception)
    assert path.read_text(encoding="utf-8") == before
    listed = store.list_events()
    assert isinstance(listed, list)
    assert [item.event_id for item in listed] == ["evt-1"]
    assert store.quarantine() == [bad]
    assert "evt-x" not in path.read_text(encoding="utf-8")


def test_list_events_quarantines_a_final_non_event(tmp_path: Path) -> None:
    session = str(tmp_path)
    store = ExecutionEventStore(session, "EX-1")
    assert isinstance(store.append(_event(event_id="evt-1")), ExecutionEvent)
    path = events_file(session, "EX-1")
    bad = '{"event_id": "not-an-event"}'
    before = path.read_bytes()
    path.write_bytes(before + (bad + "\n").encode("utf-8"))
    inode = path.stat().st_ino
    listed = store.list_events()
    assert isinstance(listed, list)
    assert [item.event_id for item in listed] == ["evt-1"]
    assert store.quarantine() == [bad]
    assert path.read_bytes() == before
    assert path.stat().st_ino == inode


def test_list_events_keeps_a_crlf_prefix(tmp_path: Path) -> None:
    session = str(tmp_path)
    store = ExecutionEventStore(session, "EX-1")
    assert isinstance(store.append(_event(event_id="evt-1")), ExecutionEvent)
    path = events_file(session, "EX-1")
    original = path.read_bytes().replace(b"\n", b"\r\n")
    path.write_bytes(original + b'{"event_id": "not-an-event"}\r\n')
    listed = store.list_events()
    assert isinstance(listed, list)
    assert [item.event_id for item in listed] == ["evt-1"]
    assert path.read_bytes() == original
    assert original.endswith(b"\r\n")


def test_list_events_rejects_a_foreign_schema_before_replay(tmp_path: Path) -> None:
    session = str(tmp_path)
    store = ExecutionEventStore(session, "EX-1")
    first = store.append(_event(event_id="evt-1"))
    assert isinstance(first, ExecutionEvent)
    path = events_file(session, "EX-1")
    foreign = first.model_dump(mode="json")
    foreign["schema_version"] = "9.9.9"
    foreign["event_id"] = "evt-foreign"
    path.write_text(path.read_text(encoding="utf-8") + json.dumps(foreign) + "\n", encoding="utf-8")
    before = path.read_text(encoding="utf-8")
    listed = store.list_events()
    assert isinstance(listed, Exception)
    assert SCHEMA_VERSION in str(listed)
    assert path.read_text(encoding="utf-8") == before
    assert store.quarantine() == []


def test_manifest_save_rejects_a_foreign_schema(tmp_path: Path) -> None:
    session = str(tmp_path)
    store = ManifestStore(session, "EX-1")
    dumped = _execution().model_dump()
    dumped["schema_version"] = "2.0.0"
    rejected = store.save(Execution.model_construct(**dumped))
    assert isinstance(rejected, Exception)
    assert SCHEMA_VERSION in str(rejected)
    assert store.load() is None
    assert not manifest_file(session, "EX-1").exists()
