#!/usr/bin/env python
"""Append-only execution event log."""

from __future__ import annotations

import contextlib
import json
import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Literal

from pydantic import ValidationError

from metagit.core.execution.models import SCHEMA_VERSION, ExecutionEvent, ensure_event_record
from metagit.core.execution.paths import events_file

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment,misc]

_TailDisposition = Literal["keep", "quarantine", "schema"]
_PROCESS_LOCKS: dict[str, threading.RLock] = {}
_PROCESS_LOCKS_GUARD = threading.Lock()


class ExecutionEventStore:
    """Persist execution events as flocked JSONL under one execution directory."""

    def __init__(self, session_root: str, execution_id: str) -> None:
        self._path = events_file(session_root, execution_id)

    def append(
        self,
        event: ExecutionEvent,
        *,
        handle: IO[str] | None = None,
    ) -> ExecutionEvent | Exception:
        """Append one event. A duplicate ``event_id`` returns the stored event.

        A non-JSON tail is quarantined under this lock before the new record
        is written on its own line. A complete JSON object that is not an
        ``ExecutionEvent`` and has no trailing newline is left unchanged.
        """
        try:
            payload = event.model_dump(mode="json")
            validated = ensure_event_record(payload)
        except (ValidationError, ValueError) as exc:
            return exc
        line = json.dumps(validated.model_dump(mode="json"), sort_keys=False) + "\n"
        try:
            if handle is None:
                with locked_event_log(self._path, exclusive=True, create=True) as owned:
                    return self._append_locked(validated, line, owned)
            return self._append_locked(validated, line, handle)
        except Exception as exc:  # noqa: BLE001
            return exc

    def list_events(self, *, handle: IO[str] | None = None) -> list[ExecutionEvent] | Exception:
        """Return stored events. A truncated or non-event final line moves to ``events.corrupt``."""
        try:
            if handle is None:
                if not self._path.is_file():
                    return []
                with locked_event_log(self._path, exclusive=True, create=False) as owned:
                    return self._list_locked(owned)
            return self._list_locked(handle)
        except Exception as exc:  # noqa: BLE001
            return exc

    def quarantine(self) -> list[str] | Exception:
        """Return raw lines previously moved to ``events.corrupt``."""
        path = self._path.with_name("events.corrupt")
        try:
            if not path.is_file():
                return []
            with path.open("r", encoding="utf-8") as handle:
                _flock(handle, exclusive=False)
                try:
                    text = handle.read()
                finally:
                    _unflock(handle)
            return [line for line in text.splitlines() if line.strip()]
        except Exception as exc:  # noqa: BLE001
            return exc

    def _append_locked(self, event: ExecutionEvent, line: str, handle: IO[str]) -> ExecutionEvent | Exception:
        """Append ``line`` while ``handle`` already holds the exclusive lock."""
        handle.seek(0)
        text = handle.read()
        repair_newline = False
        if text and not text.endswith("\n"):
            _prefix, last = _split_last_line(text)
            try:
                raw = json.loads(last.strip())
            except json.JSONDecodeError:
                raw = None
            if raw is not None:
                rejection = _event_validation_error(raw)
                if rejection is not None:
                    return rejection
                repair_newline = True
        try:
            existing = _find_event(text, event.event_id)
        except (ValidationError, ValueError) as exc:
            return exc
        if existing is not None:
            return existing
        kept, corrupt = split_event_log(text)
        if corrupt is not None:
            _quarantine_corrupt_tail(handle, self._path, text, kept, corrupt)
        if repair_newline:
            _append_text(handle, "\n")
        _append_text(handle, line)
        _fsync(handle)
        return event

    def _list_locked(self, handle: IO[str]) -> list[ExecutionEvent] | Exception:
        """Quarantine a bad final line and return the valid prefix. ``handle`` is locked."""
        handle.seek(0)
        text = handle.read()
        kept, corrupt = split_event_log(text)
        if corrupt is not None:
            _quarantine_corrupt_tail(handle, self._path, text, kept, corrupt)
        schema_error = _foreign_schema_error(kept)
        if schema_error is not None:
            return schema_error
        return _parse_events(kept)


@contextlib.contextmanager
def locked_event_log(
    path: Path,
    *,
    exclusive: bool,
    create: bool = False,
) -> Iterator[IO[str]]:
    """Hold the execution flock on ``events.jsonl`` for one critical section.

    Exclusive callers may create the file. Shared callers never create it, so a
    read does not materialize an execution directory.

    ``fcntl.flock`` is per process on Unix and missing on Windows. The process
    lock serializes threads in this interpreter, including where ``flock`` is
    absent, and is acquired before the file lock.
    """
    process_lock = _process_lock(path)
    process_lock.acquire()
    try:
        if not path.exists():
            if not create:
                raise FileNotFoundError(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        mode = "r+" if exclusive else "r"
        # newline="\n" keeps CR LF in the string so a later ftruncate uses the
        # on-disk byte length. The default text mode turns CR LF into LF and the
        # truncate then leaves a bare CR.
        with path.open(mode, encoding="utf-8", newline="\n") as handle:
            _flock(handle, exclusive=exclusive)
            try:
                yield handle
            finally:
                _unflock(handle)
    finally:
        process_lock.release()


def parse_events_readonly(text: str) -> list[ExecutionEvent] | Exception:
    """Parse JSONL, omitting a torn or non-event final line and writing nothing."""
    try:
        kept, _corrupt = split_event_log(text)
        schema_error = _foreign_schema_error(kept)
        if schema_error is not None:
            return schema_error
        return _parse_events(kept)
    except Exception as exc:  # noqa: BLE001
        return exc


def split_event_log(text: str) -> tuple[str, str | None]:
    """Return the untouched prefix and a final line that should be quarantined.

    The final line is separated when it is not valid JSON, or when it is valid
    JSON but not an ``ExecutionEvent``. A foreign ``schema_version`` stays in
    the prefix so readers can reject it before replay. A complete event with no
    trailing newline stays in the prefix. ``kept`` is always a character prefix
    of ``text``.
    """
    if not text:
        return text, None
    prefix, last = _split_last_line(text)
    if not last.strip():
        return text, None
    if _final_line_disposition(last) != "quarantine":
        return text, None
    return prefix, last


def _split_last_line(text: str) -> tuple[str, str]:
    """Return ``(prefix, last)`` so ``prefix + last`` is ``text`` and ``last`` has no newline."""
    if text.endswith("\n"):
        body = text[:-1]
        newline_at = body.rfind("\n")
        if newline_at == -1:
            return "", body
        return text[: newline_at + 1], body[newline_at + 1 :]
    newline_at = text.rfind("\n")
    if newline_at == -1:
        return "", text
    return text[: newline_at + 1], text[newline_at + 1 :]


def _final_line_disposition(line: str) -> _TailDisposition:
    """Classify the final physical line of an event log."""
    try:
        raw = json.loads(line.strip())
    except json.JSONDecodeError:
        return "quarantine"
    if isinstance(raw, dict) and "schema_version" in raw and raw.get("schema_version") != SCHEMA_VERSION:
        return "schema"
    if _event_validation_error(raw) is not None:
        return "quarantine"
    return "keep"


def _event_validation_error(raw: object) -> Exception | None:
    """Return the validation error when ``raw`` is not an ``ExecutionEvent``."""
    try:
        if not isinstance(raw, dict):
            raise ValueError("execution event line must be an object")
        ExecutionEvent.model_validate(raw)
    except (ValidationError, ValueError) as exc:
        return exc
    return None


def _foreign_schema_error(text: str) -> ValueError | None:
    """Reject a kept line whose schema version is not ``1.0.0`` before replay."""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            raw = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(raw, dict) and "schema_version" in raw and raw.get("schema_version") != SCHEMA_VERSION:
            return ValueError(f"schema_version must be {SCHEMA_VERSION}")
    return None


def _find_event(text: str, event_id: str) -> ExecutionEvent | None:
    """Return the stored event with ``event_id``, ignoring a quarantinable final line."""
    kept, _corrupt = split_event_log(text)
    for line in kept.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        raw = json.loads(stripped)
        if isinstance(raw, dict) and "schema_version" in raw and raw.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"schema_version must be {SCHEMA_VERSION}")
        if not isinstance(raw, dict):
            raise ValueError("execution event line must be an object")
        event = ExecutionEvent.model_validate(raw)
        if event.event_id == event_id:
            return event
    return None


def _quarantine_corrupt_tail(handle: IO[str], path: Path, text: str, kept: str, corrupt: str) -> None:
    """Move ``corrupt`` to ``events.corrupt`` and truncate ``path`` to ``kept``.

    The caller holds the exclusive lock on ``path``. The prefix is not rewritten
    from offset 0; the original file is truncated to the untouched byte length.
    """
    if not text.startswith(kept):
        raise ValueError("quarantine prefix is not an untouched prefix")
    _append_corrupt(path.with_name("events.corrupt"), corrupt)
    handle.flush()
    os.ftruncate(handle.fileno(), len(kept.encode("utf-8")))
    handle.seek(0, os.SEEK_END)
    _fsync(handle)


def _append_corrupt(path: Path, line: str) -> None:
    """Append one quarantined line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8", newline="\n") as handle:
        _flock(handle, exclusive=True)
        try:
            handle.seek(0, os.SEEK_END)
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            _unflock(handle)


def _append_text(handle: IO[str], text: str) -> None:
    """Append ``text`` on the locked file descriptor, past the text buffer."""
    payload = text.encode("utf-8")
    handle.flush()
    os.lseek(handle.fileno(), 0, os.SEEK_END)
    while payload:
        written = os.write(handle.fileno(), payload)
        if written <= 0:
            raise OSError("short write to events.jsonl")
        payload = payload[written:]
    handle.seek(0, os.SEEK_END)


def _fsync(handle: IO[str]) -> None:
    """Flush Python buffers and fsync the event log."""
    handle.flush()
    os.fsync(handle.fileno())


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
        if "schema_version" in raw and raw.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"schema_version must be {SCHEMA_VERSION}")
        rows.append(ExecutionEvent.model_validate(raw))
    return rows


def _process_lock(path: Path) -> threading.RLock:
    """Return the in-process lock for one event log path."""
    key = os.path.normcase(os.fspath(path))
    with _PROCESS_LOCKS_GUARD:
        lock = _PROCESS_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PROCESS_LOCKS[key] = lock
        return lock


def _flock(handle: IO[str], *, exclusive: bool) -> None:
    """Lock ``handle`` when ``fcntl`` is available."""
    if fcntl is None:
        return
    flag = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
    with contextlib.suppress(OSError, AttributeError):
        fcntl.flock(handle.fileno(), flag)


def _unflock(handle: IO[str]) -> None:
    """Unlock ``handle`` when ``fcntl`` is available."""
    if fcntl is None:
        return
    with contextlib.suppress(OSError, AttributeError):
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


__all__ = [
    "ExecutionEventStore",
    "locked_event_log",
    "parse_events_readonly",
    "split_event_log",
]
