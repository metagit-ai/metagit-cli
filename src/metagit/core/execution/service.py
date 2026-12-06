#!/usr/bin/env python
"""Write and rebuild execution manifests from the append-only event log."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any
from uuid import uuid4

from pydantic import ValidationError

from metagit.core.execution import (
    Execution,
    ExecutionEvent,
    ExecutionObjective,
    ProgressSnapshot,
    transition_execution,
    transition_objective,
    verified_progress,
)
from metagit.core.execution.events import (
    ExecutionEventStore,
    locked_event_log,
    parse_events_readonly,
)
from metagit.core.execution.paths import (
    events_file,
    execution_dir,
    executions_root,
    manifest_file,
    objective_file,
    sequence_file,
)
from metagit.core.execution.store import ManifestStore

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment,misc]

_LOGGER = logging.getLogger(__name__)
_CLOSED_DEPENDENCY_STATES = frozenset({"passed", "skipped"})
_UNSAFE_ID_PARTS = ("/", "\\", "..")
_MAX_DAILY_SEQUENCE = 999
_MAX_OBJECTIVE_SEQUENCE = 9999


def _reject_unsafe_id(value: str, *, kind: str) -> ValueError | None:
    """Return ``ValueError`` when ``value`` could escape the execution directory."""
    if not value or value in {".", ".."} or value.startswith(".") or any(part in value for part in _UNSAFE_ID_PARTS):
        return ValueError(f"invalid {kind} {value!r}")
    return None


def _timestamp() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def _atomic_write(path: Path, payload: dict[str, Any]) -> None | Exception:
    """Replace ``path`` by writing a temp file, fsyncing, and renaming."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
        file_descriptor, temporary_name = tempfile.mkstemp(
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(file_descriptor, "wb") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, path)
        finally:
            with contextlib.suppress(FileNotFoundError):
                temporary_path.unlink()
        return None
    except Exception as exc:  # noqa: BLE001
        return exc


def _next_sequence(path: Path, today: str) -> int | Exception:
    """Lock the sequence counter and return the next number for ``today``.

    ``.sequence.json`` is replaced by a temp file, fsync, and rename. The flock
    stays on ``.sequence.lock`` so the rename does not drop the locked inode.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = path.with_name(".sequence.lock")
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            if fcntl is not None:
                with contextlib.suppress(OSError, AttributeError):
                    fcntl.flock(lock_fd, fcntl.LOCK_EX)
            try:
                raw = _read_sequence(path, today)
                if isinstance(raw, Exception):
                    return raw
                seq = int(raw.get("seq", 0)) + 1
                written = _atomic_write(path, {"date": today, "seq": seq})
                if isinstance(written, Exception):
                    return written
                return seq
            finally:
                if fcntl is not None:
                    with contextlib.suppress(OSError, AttributeError):
                        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)
    except Exception as exc:  # noqa: BLE001
        return exc


def _read_sequence(path: Path, today: str) -> dict[str, Any] | Exception:
    """Return the sequence document, or a zeroed counter when it is absent."""
    try:
        if not path.is_file():
            return {"date": today, "seq": 0}
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            return {"date": today, "seq": 0}
        loaded = json.loads(text)
        if not isinstance(loaded, dict):
            return ValueError("sequence file must be a JSON object")
        if loaded.get("date") != today:
            return {"date": today, "seq": 0}
        return loaded
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
        return exc


def _execution_event_name(current: str, target: str) -> str:
    """Return the audit event name for an execution transition."""
    if target == "paused":
        return "execution.paused"
    if current == "paused" and target == "running":
        return "execution.resumed"
    if current == "ready" and target == "running":
        return "execution.started"
    named = {
        "initializing": "execution.initialized",
        "ready": "execution.plan.created",
        "blocked": "execution.blocked",
        "completed": "execution.completed",
        "failed": "execution.failed",
        "cancelled": "execution.cancelled",
    }
    return named.get(target, "execution.state.changed")


def _make_event(
    *,
    execution_id: str,
    event: str,
    actor: str,
    timestamp: str,
    objective_id: str | None = None,
    from_state: str | None = None,
    to_state: str | None = None,
    payload: dict[str, Any] | None = None,
) -> ExecutionEvent:
    """Build one execution event with a new id."""
    return ExecutionEvent(
        event_id=f"evt-{uuid4().hex}",
        execution_id=execution_id,
        event=event,
        timestamp=timestamp,
        actor=actor,
        objective_id=objective_id,
        from_state=from_state,
        to_state=to_state,
        payload={} if payload is None else payload,
    )


def _dependencies_satisfied(
    objective: ExecutionObjective,
    objectives: dict[str, ExecutionObjective],
) -> bool:
    """Return True when every dependency is ``passed`` or ``skipped``."""
    for dependency_id in objective.depends_on:
        dependency = objectives.get(dependency_id)
        if dependency is None or dependency.state not in _CLOSED_DEPENDENCY_STATES:
            return False
    return True


def _log_objective_occupancy(events: list[ExecutionEvent]) -> tuple[set[str], list[int]]:
    """Return objective ids and stored sequences already present in the log."""
    ids: set[str] = set()
    sequences: list[int] = []
    for event in events:
        if event.objective_id:
            ids.add(event.objective_id)
        if event.event != "objective.created":
            continue
        sequence = event.payload.get("sequence")
        if isinstance(sequence, int):
            sequences.append(sequence)
    return ids, sequences


def _smallest_free_objective_id(occupied: set[str]) -> str | ValueError:
    """Return the smallest ``obj-{n:03d}`` that is not already taken."""
    for number in range(1, _MAX_OBJECTIVE_SEQUENCE + 1):
        candidate = f"obj-{number:03d}"
        if candidate not in occupied:
            return candidate
    return ValueError("cannot allocate a free objective id")


def _save_objective(session_root: str, objective: ExecutionObjective) -> None | Exception:
    """Atomically write one objective JSON file."""
    rejected = _reject_unsafe_id(objective.execution_id, kind="execution_id")
    if rejected is None:
        rejected = _reject_unsafe_id(objective.objective_id, kind="objective_id")
    if rejected is not None:
        return rejected
    path = objective_file(session_root, objective.execution_id, objective.objective_id)
    return _atomic_write(path, objective.model_dump(mode="json"))


def _load_objective(session_root: str, execution_id: str, objective_id: str) -> ExecutionObjective | Exception:
    """Read one objective JSON file."""
    rejected = _reject_unsafe_id(objective_id, kind="objective_id")
    if rejected is not None:
        return rejected
    path = objective_file(session_root, execution_id, objective_id)
    try:
        if not path.is_file():
            return FileNotFoundError(f"objective {objective_id} not found")
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return ValueError("objective must be a JSON object")
        return ExecutionObjective.model_validate(raw)
    except Exception as exc:  # noqa: BLE001
        return exc


def _remove_stray_objectives(session_root: str, execution_id: str, keep: set[str]) -> None | Exception:
    """Delete objective files that are not part of the replayed log."""
    directory = execution_dir(session_root, execution_id) / "objectives"
    try:
        if not directory.is_dir():
            return None
        for child in directory.iterdir():
            if child.suffix != ".json" or not child.is_file() or child.stem in keep:
                continue
            child.unlink()
        return None
    except Exception as exc:  # noqa: BLE001
        return exc


def _objective_from_event(execution: Execution, event: ExecutionEvent) -> ExecutionObjective | Exception:
    """Build a pending objective from an ``objective.created`` event."""
    if event.objective_id is None:
        return ValueError("objective.created requires objective_id")
    payload = event.payload
    try:
        acceptance = payload.get("acceptance", [])
        depends_on = payload.get("depends_on", [])
        if not isinstance(acceptance, list) or not isinstance(depends_on, list):
            return ValueError("objective.created acceptance and depends_on must be lists")
        return ExecutionObjective(
            objective_id=event.objective_id,
            execution_id=execution.execution_id,
            title=str(payload["title"]),
            outcome=str(payload["outcome"]),
            acceptance=[str(item) for item in acceptance],
            depends_on=[str(item) for item in depends_on],
            sequence=int(payload["sequence"]),
            state="pending",
            weight=int(payload.get("weight", 1)),
            created_at=event.timestamp,
            updated_at=event.timestamp,
        )
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        return exc


def _execution_from_event(execution_id: str, event: ExecutionEvent) -> Execution | Exception:
    """Build a draft execution from an ``execution.created`` event."""
    if event.execution_id != execution_id:
        return ValueError("execution.created id does not match the execution directory")
    payload = event.payload
    try:
        return Execution(
            execution_id=execution_id,
            name=str(payload["name"]),
            original_goal=str(payload["original_goal"]),
            repository=str(payload["repository"]),
            workdir=str(payload["workdir"]),
            profile=str(payload["profile"]),
            state="draft",
            created_at=event.timestamp,
            updated_at=event.timestamp,
        )
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        return exc


def _apply_execution_event(execution: Execution, event: ExecutionEvent) -> Execution | None:
    """Return the next execution, or None when the event is not a legal transition."""
    target = event.to_state
    if target is None:
        return None
    if event.from_state is not None and event.from_state != execution.state:
        return None
    acceptance_satisfied = bool(event.payload.get("acceptance_satisfied"))
    result = transition_execution(execution.state, target, acceptance_satisfied=acceptance_satisfied)  # type: ignore[arg-type]
    if isinstance(result, ValueError):
        return None
    return execution.model_copy(update={"state": result, "updated_at": event.timestamp})


def _apply_objective_event(
    execution: Execution,
    objectives: dict[str, ExecutionObjective],
    event: ExecutionEvent,
) -> tuple[Execution, ExecutionObjective] | None:
    """Return the updated execution and objective, or None when the event does not apply."""
    if event.objective_id is None or event.to_state is None:
        return None
    objective = objectives.get(event.objective_id)
    if objective is None:
        return None
    if event.from_state is not None and event.from_state != objective.state:
        return None
    result = transition_objective(
        objective.state,
        event.to_state,  # type: ignore[arg-type]
        dependencies_satisfied=_dependencies_satisfied(objective, objectives),
        validation_satisfied=bool(event.payload.get("validation_satisfied")),
    )
    if isinstance(result, ValueError):
        return None
    updated = objective.model_copy(update={"state": result, "updated_at": event.timestamp})
    touched = execution.model_copy(update={"updated_at": event.timestamp})
    return touched, updated


def _replay(
    execution_id: str,
    events: list[ExecutionEvent],
) -> tuple[Execution, dict[str, ExecutionObjective]] | Exception:
    """Replay valid events from ``draft``, ignoring a repeated ``event_id``."""
    execution: Execution | None = None
    objectives: dict[str, ExecutionObjective] = {}
    seen: set[str] = set()
    for event in events:
        if event.event_id in seen:
            continue
        seen.add(event.event_id)
        if event.event == "execution.created":
            if execution is not None:
                continue
            created = _execution_from_event(execution_id, event)
            if isinstance(created, Exception):
                return created
            execution = created
            continue
        if execution is None:
            continue
        if event.event == "objective.created":
            if event.objective_id is None or event.objective_id in objectives:
                continue
            created_objective = _objective_from_event(execution, event)
            if isinstance(created_objective, Exception):
                return created_objective
            objectives[created_objective.objective_id] = created_objective
            execution = execution.model_copy(update={"updated_at": event.timestamp})
            continue
        if event.event == "objective.state.changed":
            applied = _apply_objective_event(execution, objectives, event)
            if applied is None:
                continue
            execution, updated_objective = applied
            objectives[updated_objective.objective_id] = updated_objective
            continue
        if event.to_state is None:
            continue
        updated_execution = _apply_execution_event(execution, event)
        if updated_execution is None:
            continue
        execution = updated_execution
    if execution is None:
        return ValueError(f"execution {execution_id} has no created event")
    return execution, objectives


class ExecutionService:
    """The only writer for an execution manifest, its objectives, and its event log."""

    def __init__(self, session_root: str) -> None:
        self._session_root = session_root

    def create(
        self,
        *,
        name: str,
        goal: str,
        profile: str,
        repository: str,
        workdir: str,
        actor: str = "user",
    ) -> Execution | Exception:
        """Allocate an unused id, persist a ``draft`` manifest, and append ``execution.created``."""
        try:
            execution_id = self._allocate_execution_id(profile)
            if isinstance(execution_id, Exception):
                return execution_id
            if execution_dir(self._session_root, execution_id).exists():
                if not manifest_file(self._session_root, execution_id).is_file():
                    recovered = self._recover_created(execution_id)
                    if isinstance(recovered, Execution):
                        return recovered
                    if isinstance(recovered, Exception):
                        return recovered
                return ValueError(f"execution directory already exists for {execution_id}")
            now = _timestamp()
            execution = Execution(
                execution_id=execution_id,
                name=name,
                original_goal=goal,
                repository=repository,
                workdir=workdir,
                profile=profile,
                state="draft",
                created_at=now,
                updated_at=now,
            )
            event = _make_event(
                execution_id=execution_id,
                event="execution.created",
                actor=actor,
                timestamp=now,
                to_state="draft",
                payload={
                    "name": name,
                    "original_goal": goal,
                    "profile": profile,
                    "repository": repository,
                    "workdir": workdir,
                },
            )
            with locked_event_log(
                events_file(self._session_root, execution_id),
                exclusive=True,
                create=True,
            ) as handle:
                saved = self._save_execution(execution)
                if isinstance(saved, Exception):
                    recovered = self._recover_created_from_handle(execution_id, handle)
                    if isinstance(recovered, Execution):
                        return recovered
                    return saved
                appended = ExecutionEventStore(self._session_root, execution_id).append(event, handle=handle)
                if isinstance(appended, Exception):
                    recovered = self._recover_created_from_handle(execution_id, handle)
                    if isinstance(recovered, Execution):
                        return recovered
                    return appended
                if not manifest_file(self._session_root, execution_id).is_file():
                    self._save_execution(execution)
                return execution
        except Exception as exc:  # noqa: BLE001
            return exc

    def add_objective(
        self,
        execution_id: str,
        *,
        title: str,
        outcome: str,
        acceptance: list[str],
        depends_on: list[str] | None = None,
        objective_id: str | None = None,
        actor: str = "user",
    ) -> ExecutionObjective | Exception:
        """Append a ``pending`` objective. The default id is the smallest free ``obj-{n:03d}``."""
        try:
            rejected = _reject_unsafe_id(execution_id, kind="execution_id")
            if rejected is not None:
                return rejected
            if objective_id is not None:
                rejected = _reject_unsafe_id(objective_id, kind="objective_id")
                if rejected is not None:
                    return rejected
            path = events_file(self._session_root, execution_id)
            if not path.is_file():
                return self.show(execution_id)
            with locked_event_log(path, exclusive=True, create=False) as handle:
                execution = self.show(execution_id)
                if isinstance(execution, Exception):
                    return execution
                existing = self.list_objectives(execution_id)
                if isinstance(existing, Exception):
                    return existing
                handle.seek(0)
                logged = parse_events_readonly(handle.read())
                if isinstance(logged, Exception):
                    return logged
                log_ids, log_sequences = _log_objective_occupancy(logged)
                existing_ids = {item.objective_id for item in existing}
                dependencies = [] if depends_on is None else list(depends_on)
                restored = self._restore_committed_objective(
                    execution,
                    logged,
                    existing_ids,
                    title=title,
                    outcome=outcome,
                    acceptance=list(acceptance),
                    depends_on=dependencies,
                    objective_id=objective_id,
                )
                if isinstance(restored, Exception):
                    return restored
                if restored is not None:
                    return restored
                occupied = existing_ids | log_ids
                if objective_id is None:
                    assigned_id = _smallest_free_objective_id(occupied)
                    if isinstance(assigned_id, Exception):
                        return assigned_id
                else:
                    assigned_id = objective_id
                    if assigned_id in occupied:
                        return ValueError(f"objective {assigned_id} already exists")
                sequences = [item.sequence for item in existing]
                sequences.extend(log_sequences)
                sequence = (max(sequences) if sequences else 0) + 1
                now = _timestamp()
                objective = ExecutionObjective(
                    objective_id=assigned_id,
                    execution_id=execution.execution_id,
                    title=title,
                    outcome=outcome,
                    acceptance=list(acceptance),
                    depends_on=dependencies,
                    sequence=sequence,
                    state="pending",
                    created_at=now,
                    updated_at=now,
                )
                event = _make_event(
                    execution_id=execution.execution_id,
                    event="objective.created",
                    actor=actor,
                    timestamp=now,
                    objective_id=assigned_id,
                    to_state="pending",
                    payload={
                        "title": title,
                        "outcome": outcome,
                        "acceptance": list(acceptance),
                        "depends_on": dependencies,
                        "sequence": sequence,
                        "weight": objective.weight,
                    },
                )
                appended = ExecutionEventStore(self._session_root, execution.execution_id).append(
                    event,
                    handle=handle,
                )
                if isinstance(appended, Exception):
                    return appended
                saved = _save_objective(self._session_root, objective)
                if isinstance(saved, Exception):
                    return saved
                self._record_touch(execution, now)
                return objective
        except Exception as exc:  # noqa: BLE001
            return exc

    def transition(
        self,
        execution_id: str,
        target: str,
        *,
        actor: str,
        acceptance_satisfied: bool = False,
    ) -> Execution | Exception:
        """Apply one legal execution transition and append its event."""
        return self._change_execution(
            execution_id,
            target,
            actor=actor,
            acceptance_satisfied=acceptance_satisfied,
            only_from=None,
        )

    def transition_objective(
        self,
        execution_id: str,
        objective_id: str,
        target: str,
        *,
        actor: str,
        validation_satisfied: bool = False,
    ) -> ExecutionObjective | Exception:
        """Apply one legal objective transition. ``ready`` requires satisfied dependencies."""
        try:
            rejected = _reject_unsafe_id(execution_id, kind="execution_id")
            if rejected is not None:
                return rejected
            rejected = _reject_unsafe_id(objective_id, kind="objective_id")
            if rejected is not None:
                return rejected
            path = events_file(self._session_root, execution_id)
            if not path.is_file():
                return self.show(execution_id)
            with locked_event_log(path, exclusive=True, create=False) as handle:
                execution = self.show(execution_id)
                if isinstance(execution, Exception):
                    return execution
                objective = _load_objective(self._session_root, execution_id, objective_id)
                if isinstance(objective, Exception):
                    return objective
                existing = self.list_objectives(execution_id)
                if isinstance(existing, Exception):
                    return existing
                by_id = {item.objective_id: item for item in existing}
                result = transition_objective(
                    objective.state,
                    target,  # type: ignore[arg-type]
                    dependencies_satisfied=_dependencies_satisfied(objective, by_id),
                    validation_satisfied=validation_satisfied,
                )
                if isinstance(result, ValueError):
                    return result
                now = _timestamp()
                updated = objective.model_copy(update={"state": result, "updated_at": now})
                payload: dict[str, Any] = {}
                if target == "passed":
                    payload["validation_satisfied"] = True
                event = _make_event(
                    execution_id=execution.execution_id,
                    event="objective.state.changed",
                    actor=actor,
                    timestamp=now,
                    objective_id=objective.objective_id,
                    from_state=objective.state,
                    to_state=result,
                    payload=payload,
                )
                appended = ExecutionEventStore(self._session_root, execution.execution_id).append(
                    event,
                    handle=handle,
                )
                if isinstance(appended, Exception):
                    return appended
                saved = _save_objective(self._session_root, updated)
                if isinstance(saved, Exception):
                    return saved
                self._record_touch(execution, now)
                return updated
        except Exception as exc:  # noqa: BLE001
            return exc

    def pause(self, execution_id: str, *, actor: str) -> Execution | Exception:
        """Move ``running`` to ``paused`` and append ``execution.paused``."""
        return self._change_execution(
            execution_id,
            "paused",
            actor=actor,
            acceptance_satisfied=False,
            only_from="running",
        )

    def resume(self, execution_id: str, *, actor: str) -> Execution | Exception:
        """Move ``paused`` to ``running`` and append ``execution.resumed``."""
        return self._change_execution(
            execution_id,
            "running",
            actor=actor,
            acceptance_satisfied=False,
            only_from="paused",
        )

    def show(self, execution_id: str) -> Execution | Exception:
        """Read ``manifest.json``. This does not append an event."""
        rejected = _reject_unsafe_id(execution_id, kind="execution_id")
        if rejected is not None:
            return rejected
        try:
            loaded = ManifestStore(self._session_root, execution_id).load()
            if isinstance(loaded, Exception):
                return loaded
            if loaded is None:
                return FileNotFoundError(f"execution {execution_id} not found")
            return loaded
        except Exception as exc:  # noqa: BLE001
            return exc

    def list_executions(self) -> list[Execution] | Exception:
        """Read every execution manifest under the session root."""
        try:
            root = executions_root(self._session_root)
            if not root.is_dir():
                return []
            rows: list[Execution] = []
            for child in sorted(root.iterdir(), key=lambda item: item.name):
                if not child.is_dir() or child.name.startswith("."):
                    continue
                if _reject_unsafe_id(child.name, kind="execution_id") is not None:
                    continue
                loaded = ManifestStore(self._session_root, child.name).load()
                if isinstance(loaded, Exception):
                    return loaded
                if loaded is None:
                    continue
                rows.append(loaded)
            return rows
        except Exception as exc:  # noqa: BLE001
            return exc

    def list_objectives(self, execution_id: str) -> list[ExecutionObjective] | Exception:
        """Read objective JSON files for one execution, ordered by sequence."""
        execution = self.show(execution_id)
        if isinstance(execution, Exception):
            return execution
        directory = execution_dir(self._session_root, execution_id) / "objectives"
        try:
            if not directory.is_dir():
                return []
            rows: list[ExecutionObjective] = []
            for child in directory.iterdir():
                if child.suffix != ".json" or not child.is_file():
                    continue
                loaded = _load_objective(self._session_root, execution_id, child.stem)
                if isinstance(loaded, Exception):
                    return loaded
                rows.append(loaded)
            rows.sort(key=lambda item: (item.sequence, item.objective_id))
            return rows
        except Exception as exc:  # noqa: BLE001
            return exc

    def events(self, execution_id: str) -> list[ExecutionEvent] | Exception:
        """Read ``events.jsonl`` without rewriting it."""
        rejected = _reject_unsafe_id(execution_id, kind="execution_id")
        if rejected is not None:
            return rejected
        path = events_file(self._session_root, execution_id)
        try:
            if not path.is_file():
                missing = self.show(execution_id)
                if isinstance(missing, Exception):
                    return missing
                return []
            with locked_event_log(path, exclusive=False, create=False) as handle:
                text = handle.read()
            return parse_events_readonly(text)
        except Exception as exc:  # noqa: BLE001
            return exc

    def rebuild(self, execution_id: str) -> Execution | Exception:
        """Replay the log from ``draft`` and replace a manifest that drifted ahead of it."""
        rejected = _reject_unsafe_id(execution_id, kind="execution_id")
        if rejected is not None:
            return rejected
        path = events_file(self._session_root, execution_id)
        try:
            if not path.is_file():
                return ValueError(f"execution {execution_id} has no created event")
            with locked_event_log(path, exclusive=True, create=False) as handle:
                listed = ExecutionEventStore(self._session_root, execution_id).list_events(handle=handle)
                if isinstance(listed, Exception):
                    return listed
                replayed = _replay(execution_id, listed)
                if isinstance(replayed, Exception):
                    return replayed
                execution, objectives = replayed
                for objective in objectives.values():
                    saved = _save_objective(self._session_root, objective)
                    if isinstance(saved, Exception):
                        return saved
                removed = _remove_stray_objectives(self._session_root, execution_id, set(objectives))
                if isinstance(removed, Exception):
                    return removed
                saved_execution = self._save_execution(execution)
                if isinstance(saved_execution, Exception):
                    return saved_execution
                return execution
        except Exception as exc:  # noqa: BLE001
            return exc

    def progress(self, execution_id: str) -> ProgressSnapshot | Exception:
        """Return verified progress from the saved objectives."""
        objectives = self.list_objectives(execution_id)
        if isinstance(objectives, Exception):
            return objectives
        return verified_progress(objectives)

    def _allocate_execution_id(self, profile: str) -> str | Exception:
        """Allocate ``{prefix}-{YYYYMMDD}-{seq:03d}``, skipping a directory that already exists."""
        prefix = "NS" if profile == "nightshift" else "EX"
        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        path = sequence_file(self._session_root)
        for _ in range(_MAX_DAILY_SEQUENCE):
            seq = _next_sequence(path, today)
            if isinstance(seq, Exception):
                return seq
            if seq < 1 or seq > _MAX_DAILY_SEQUENCE:
                return ValueError(f"cannot allocate a free execution id for {today}")
            execution_id = f"{prefix}-{today}-{seq:03d}"
            rejected = _reject_unsafe_id(execution_id, kind="execution_id")
            if rejected is not None:
                return rejected
            if not execution_dir(self._session_root, execution_id).exists():
                return execution_id
            if self._manifest_missing_after_created_event(execution_id):
                return execution_id
        return ValueError(f"cannot allocate a free execution id for {today}")

    def _manifest_missing_after_created_event(self, execution_id: str) -> bool:
        """Return True when the log has ``execution.created`` and the manifest is absent."""
        if manifest_file(self._session_root, execution_id).is_file():
            return False
        path = events_file(self._session_root, execution_id)
        if not path.is_file() or path.stat().st_size == 0:
            return False
        parsed = parse_events_readonly(path.read_text(encoding="utf-8"))
        if isinstance(parsed, Exception):
            return False
        return any(event.event == "execution.created" for event in parsed)

    def _save_execution(self, execution: Execution) -> None | Exception:
        """Atomically replace the manifest projection."""
        return ManifestStore(self._session_root, execution.execution_id).save(execution)

    def _touch(self, execution: Execution, timestamp: str) -> None | Exception:
        """Store a new ``updated_at`` without changing execution state."""
        return self._save_execution(execution.model_copy(update={"updated_at": timestamp}))

    def _change_execution(
        self,
        execution_id: str,
        target: str,
        *,
        actor: str,
        acceptance_satisfied: bool,
        only_from: str | None,
    ) -> Execution | Exception:
        """Validate a transition, then append its event and save the manifest."""
        try:
            rejected = _reject_unsafe_id(execution_id, kind="execution_id")
            if rejected is not None:
                return rejected
            path = events_file(self._session_root, execution_id)
            if not path.is_file():
                return self.show(execution_id)
            with locked_event_log(path, exclusive=True, create=False) as handle:
                execution = self.show(execution_id)
                if isinstance(execution, Exception):
                    return execution
                if only_from is not None and execution.state != only_from:
                    return ValueError(f"illegal execution transition {execution.state} -> {target}")
                result = transition_execution(
                    execution.state,
                    target,  # type: ignore[arg-type]
                    acceptance_satisfied=acceptance_satisfied,
                )
                if isinstance(result, ValueError):
                    return result
                now = _timestamp()
                updated = execution.model_copy(update={"state": result, "updated_at": now})
                payload: dict[str, Any] = {}
                if target == "completed":
                    payload["acceptance_satisfied"] = True
                event = _make_event(
                    execution_id=execution.execution_id,
                    event=_execution_event_name(execution.state, target),
                    actor=actor,
                    timestamp=now,
                    from_state=execution.state,
                    to_state=result,
                    payload=payload,
                )
                appended = ExecutionEventStore(self._session_root, execution.execution_id).append(
                    event,
                    handle=handle,
                )
                if isinstance(appended, Exception):
                    return appended
                saved = self._save_execution(updated)
                if isinstance(saved, Exception):
                    return saved
                return updated
        except Exception as exc:  # noqa: BLE001
            return exc

    def _record_touch(self, execution: Execution, timestamp: str) -> None:
        """Update ``updated_at``. A failure after the commit is logged, not returned."""
        failure: Exception | None = None
        for _attempt in range(2):
            touched = self._touch(execution, timestamp)
            if not isinstance(touched, Exception):
                return
            failure = touched
        _LOGGER.error(
            "execution %s updated_at touch failed after commit: %s",
            execution.execution_id,
            failure,
        )

    def _restore_committed_objective(
        self,
        execution: Execution,
        events: list[ExecutionEvent],
        existing_ids: set[str],
        *,
        title: str,
        outcome: str,
        acceptance: list[str],
        depends_on: list[str],
        objective_id: str | None,
    ) -> ExecutionObjective | None | Exception:
        """Return an objective already in the log whose file was not written.

        A retry of that add must not append a second ``objective.created``.
        """
        for event in events:
            if event.event != "objective.created" or not event.objective_id:
                continue
            if event.objective_id in existing_ids:
                continue
            if objective_id is not None and event.objective_id != objective_id:
                continue
            payload = event.payload
            acceptance_saved = payload.get("acceptance", [])
            depends_saved = payload.get("depends_on", [])
            if not isinstance(acceptance_saved, list) or not isinstance(depends_saved, list):
                continue
            same_payload = (
                str(payload.get("title", "")) == title
                and str(payload.get("outcome", "")) == outcome
                and [str(item) for item in acceptance_saved] == list(acceptance)
                and [str(item) for item in depends_saved] == list(depends_on)
            )
            if objective_id is None and not same_payload:
                continue
            built = _objective_from_event(execution, event)
            if isinstance(built, Exception):
                return built
            saved = _save_objective(self._session_root, built)
            if isinstance(saved, Exception):
                return saved
            return built
        return None

    def _recover_created(self, execution_id: str) -> Execution | None | Exception:
        """Return an execution whose created event is already durable."""
        path = events_file(self._session_root, execution_id)
        if not path.is_file():
            return None
        try:
            with locked_event_log(path, exclusive=True, create=False) as handle:
                return self._recover_created_from_handle(execution_id, handle)
        except Exception as exc:  # noqa: BLE001
            return exc

    def _recover_created_from_handle(
        self,
        execution_id: str,
        handle: IO[str],
    ) -> Execution | None | Exception:
        """Rebuild a missing manifest when ``execution.created`` is already in ``handle``."""
        handle.seek(0)
        parsed = parse_events_readonly(handle.read())
        if isinstance(parsed, Exception):
            return parsed
        if not any(event.event == "execution.created" for event in parsed):
            return None
        replayed = _replay(execution_id, parsed)
        if isinstance(replayed, Exception):
            return replayed
        execution = replayed[0]
        if manifest_file(self._session_root, execution_id).is_file():
            loaded = self.show(execution_id)
            if isinstance(loaded, Execution):
                return loaded
        saved = self._save_execution(execution)
        if isinstance(saved, Exception):
            return execution
        return execution


__all__ = ["ExecutionService"]
