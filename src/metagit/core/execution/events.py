#!/usr/bin/env python
"""Append-only execution event log."""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
from typing import IO

from metagit.core.execution.models import SCHEMA_VERSION, ExecutionEvent
from metagit.core.execution.paths import events_file

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment,misc]


class ExecutionEventStore:
    """Persist execution events as flocked JSONL under one execution directory."""

    def __init__(self, session_root: str, execution_id: str) -> None:
        self._path = events_file(session_root, execution_id)

    def append(self, event: ExecutionEvent) -> ExecutionEvent | Exception:
        """Append one event. A duplicate ``event_id`` returns the stored event.

        A non-JSON tail is quarantined under this lock before the new record
        is written on its own line.
        """
        if event.schema_version != SCHEMA_VERSION:
            return ValueError(f"schema_version must be {SCHEMA_VERSION}")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps(event.model_dump(mode="json"), sort_keys=False) + "\n"
            with self._path.open("a+", encoding="utf-8") as handle:
                if fcntl is not None:
                    with contextlib.suppress(OSError, AttributeError):
                        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    handle.seek(0)
                    text = handle.read()
                    existing = _find_event(text, event.event_id)
                    if existing is not None:
                        return existing
                    _quarantine_non_json_tail(handle, self._path, text)
                    handle.seek(0, os.SEEK_END)
                    handle.write(line)
                    handle.flush()
                finally:
                    if fcntl is not None:
                        with contextlib.suppress(OSError, AttributeError):
                            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            return event
        except Exception as exc:  # noqa: BLE001
            return exc

    def list_events(self) -> list[ExecutionEvent] | Exception:
        """Return stored events. A truncated final line is moved to ``events.corrupt``."""
        try:
            if not self._path.is_file():
                return []
            with self._path.open("r+", encoding="utf-8") as handle:
                if fcntl is not None:
                    with contextlib.suppress(OSError, AttributeError):
                        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    text = handle.read()
                    kept, corrupt = _split_truncated_tail(text)
                    if corrupt is not None:
                        _append_corrupt(self._path.with_name("events.corrupt"), corrupt)
                        handle.seek(0)
                        handle.write(kept)
                        handle.truncate()
                        handle.flush()
                    payload = kept
                finally:
                    if fcntl is not None:
                        with contextlib.suppress(OSError, AttributeError):
                            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            return _parse_events(payload)
        except Exception as exc:  # noqa: BLE001
            return exc

    def quarantine(self) -> list[str]:
        """Return raw lines previously moved to ``events.corrupt``."""
        path = self._path.with_name("events.corrupt")
        if not path.is_file():
            return []
        return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _find_event(text: str, event_id: str) -> ExecutionEvent | None:
    """Return the stored event with ``event_id``, ignoring a truncated final line."""
    lines = text.splitlines()
    last_index = len(lines) - 1
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            raw = json.loads(stripped)
        except json.JSONDecodeError:
            if index == last_index:
                continue
            raise
        if isinstance(raw, dict) and raw.get("event_id") == event_id:
            return ExecutionEvent.model_validate(raw)
    return None


def _split_truncated_tail(text: str) -> tuple[str, str | None]:
    """Split off a final line that is not valid JSON."""
    if not text:
        return text, None
    lines = text.splitlines()
    if not lines or not lines[-1].strip():
        return text, None
    try:
        json.loads(lines[-1])
    except json.JSONDecodeError:
        kept_lines = lines[:-1]
        kept = "\n".join(kept_lines)
        if kept_lines:
            kept += "\n"
        return kept, lines[-1]
    return text, None


def _quarantine_non_json_tail(handle: IO[str], path: Path, text: str) -> None:
    """Drop a non-JSON final line into ``events.corrupt`` before an append.

    The caller holds the exclusive lock on ``path``. Earlier lines stay in
    place; only the torn tail is truncated so the next write starts a new line.
    """
    kept, corrupt = _split_truncated_tail(text)
    if corrupt is None:
        return
    _append_corrupt(path.with_name("events.corrupt"), corrupt)
    prefix = _prefix_without_corrupt_tail(text, corrupt, kept)
    handle.truncate(len(prefix.encode("utf-8")))
    if prefix and not prefix.endswith("\n"):
        handle.write("\n")


def _prefix_without_corrupt_tail(text: str, corrupt: str, kept: str) -> str:
    """Return the file prefix that remains after a non-JSON final line."""
    if text.endswith(corrupt):
        return text[: -len(corrupt)]
    terminated = f"{corrupt}\n"
    if text.endswith(terminated):
        return text[: -len(terminated)]
    return kept


def _append_corrupt(path: Path, line: str) -> None:
    """Append one quarantined line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as handle:
        if fcntl is not None:
            with contextlib.suppress(OSError, AttributeError):
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0, os.SEEK_END)
            handle.write(line + "\n")
            handle.flush()
        finally:
            if fcntl is not None:
                with contextlib.suppress(OSError, AttributeError):
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _parse_events(text: str) -> list[ExecutionEvent]:
    """Parse complete JSONL lines into events."""
    rows: list[ExecutionEvent] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        raw = json.loads(stripped)
        if not isinstance(raw, dict):
            raise ValueError("execution event line must be an object")
        rows.append(ExecutionEvent.model_validate(raw))
    return rows


__all__ = ["ExecutionEventStore"]
