#!/usr/bin/env python
"""HTTP observer for durable executions.

Routes live under ``/v3/executions``. The handler reads and, for pause and
resume, calls ``ExecutionService``. It does not write manifests or event logs
itself. The web server is localhost-only; this handler still rejects execution
ids that could escape the store.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, BinaryIO, Callable
from urllib.parse import parse_qs

from metagit.core.execution.projection import (
    EvidenceSection,
    ExecutionDetail,
    ListQuery,
    PublicEvent,
    dedupe_events,
    empty_evidence,
    events_after,
    project_collection,
    project_detail,
    project_events,
)
from metagit.core.execution.service import ExecutionService

JsonResponder = Callable[[int, dict[str, Any]], None]
StartSse = Callable[[], None]

_COLLECTION = "/v3/executions"
_ACTOR = "web"
_POLL_SECONDS = 0.25


class ExecutionWebHandler:
    """Route execution collection, detail, history, evidence, stream, and controls."""

    def __init__(self, *, session_root: str) -> None:
        self._session_root = session_root

    def handle(
        self,
        method: str,
        path: str,
        query: str,
        body: bytes,
        respond: JsonResponder,
    ) -> bool:
        """Dispatch JSON routes. The stream route is handled by ``open_stream``."""
        _ = body
        parsed = _path_only(path)
        if not parsed.startswith(_COLLECTION):
            return False
        if parsed == f"{_COLLECTION}/stream":
            self._reject(respond, 404, "not_found", "Unknown endpoint")
            return True

        if parsed == _COLLECTION:
            if method != "GET":
                self._reject(respond, 405, "method_not_allowed", "Use GET")
                return True
            self._list(query, respond)
            return True

        execution_id, action = _split_execution_path(parsed)
        if execution_id is None:
            self._reject(respond, 404, "not_found", "Unknown endpoint")
            return True

        if action == "":
            if method != "GET":
                self._reject(respond, 405, "method_not_allowed", "Use GET")
                return True
            self._detail(execution_id, respond)
            return True
        if action == "events":
            if method != "GET":
                self._reject(respond, 405, "method_not_allowed", "Use GET")
                return True
            self._events(execution_id, query, respond)
            return True
        if action == "evidence":
            if method != "GET":
                self._reject(respond, 405, "method_not_allowed", "Use GET")
                return True
            self._evidence(execution_id, respond)
            return True
        if action == "stream":
            if method != "GET":
                self._reject(respond, 405, "method_not_allowed", "Use GET")
                return True
            return False
        if action == "pause":
            if method != "POST":
                self._reject(respond, 405, "method_not_allowed", "Use POST")
                return True
            self._control(execution_id, "pause", respond)
            return True
        if action == "resume":
            if method != "POST":
                self._reject(respond, 405, "method_not_allowed", "Use POST")
                return True
            self._control(execution_id, "resume", respond)
            return True
        self._reject(respond, 404, "not_found", "Unknown endpoint")
        return True

    def open_stream(
        self,
        method: str,
        path: str,
        query: str,
        headers: dict[str, str],
        respond: JsonResponder,
        start_sse: StartSse,
        stream: BinaryIO,
    ) -> bool:
        """Stream durable events. Return False when ``path`` is not the stream route."""
        parsed = _path_only(path)
        execution_id, action = _split_execution_path(parsed)
        if execution_id is None or action != "stream":
            return False
        if method != "GET":
            self._reject(respond, 405, "method_not_allowed", "Use GET")
            return True
        service = self._service()
        shown = service.show(execution_id)
        if isinstance(shown, Exception):
            self._reject_exception(respond, shown)
            return True
        params = _query_map(query)
        cursor = params.get("cursor") or _header(headers, "last-event-id")
        start_sse()
        self._write_stream(service, execution_id, cursor, stream)
        return True

    def _list(self, query: str, respond: JsonResponder) -> None:
        rows = self._load_rows()
        if isinstance(rows, Exception):
            self._reject_exception(respond, rows)
            return
        built = _list_query(_query_map(query))
        if isinstance(built, ValueError):
            self._reject(respond, 400, "validation_error", str(built))
            return
        projected = project_collection(rows, built)
        if isinstance(projected, ValueError):
            self._reject(respond, 400, "validation_error", str(projected))
            return
        respond(200, {"ok": True, **projected.model_dump(mode="json")})

    def _detail(self, execution_id: str, respond: JsonResponder) -> None:
        loaded = self._load_one(execution_id)
        if isinstance(loaded, Exception):
            self._reject_exception(respond, loaded)
            return
        execution, objectives, events = loaded
        detail = project_detail(execution, objectives, events, now=datetime.now(timezone.utc))
        respond(200, {"ok": True, "execution": detail.model_dump(mode="json")})

    def _events(self, execution_id: str, query: str, respond: JsonResponder) -> None:
        events = self._load_events(execution_id)
        if isinstance(events, Exception):
            self._reject_exception(respond, events)
            return
        params = _query_map(query)
        limit = _limit(params.get("limit"))
        if isinstance(limit, ValueError):
            self._reject(respond, 400, "validation_error", str(limit))
            return
        page = project_events(
            events,
            limit=limit,
            cursor=params.get("cursor"),
            order=params.get("order", "asc"),
            event_name=params.get("event") or params.get("type"),
            objective_id=params.get("objective_id"),
            after=params.get("after"),
            before=params.get("before"),
        )
        if isinstance(page, ValueError):
            self._reject(respond, 400, "validation_error", str(page))
            return
        respond(200, {"ok": True, **page.model_dump(mode="json")})

    def _evidence(self, execution_id: str, respond: JsonResponder) -> None:
        shown = self._service().show(execution_id)
        if isinstance(shown, Exception):
            self._reject_exception(respond, shown)
            return
        section: EvidenceSection = empty_evidence()
        respond(200, {"ok": True, "execution_id": execution_id, **section.model_dump(mode="json")})

    def _control(self, execution_id: str, action: str, respond: JsonResponder) -> None:
        service = self._service()
        if action == "pause":
            result = service.pause(execution_id, actor=_ACTOR)
        else:
            result = service.resume(execution_id, actor=_ACTOR)
        if isinstance(result, Exception):
            self._reject_exception(respond, result)
            return
        loaded = self._load_one(execution_id)
        if isinstance(loaded, Exception):
            self._reject_exception(respond, loaded)
            return
        detail = project_detail(loaded[0], loaded[1], loaded[2], now=datetime.now(timezone.utc))
        respond(200, {"ok": True, "execution": detail.model_dump(mode="json")})

    def _write_stream(
        self,
        service: ExecutionService,
        execution_id: str,
        cursor: str | None,
        stream: BinaryIO,
    ) -> None:
        """Send a projection, then events appended after ``cursor``.

        A missing cursor starts at the current tail so a refresh does not replay
        the log. The client loads history from the events route.
        """
        listed = service.events(execution_id)
        if isinstance(listed, Exception):
            _write_sse(stream, "error", {"message": str(listed)})
            return
        cursor_found = True
        pending: list[Any] = []
        if cursor:
            after = events_after(listed, cursor)
            if after is None:
                cursor_found = False
                deduped = dedupe_events(listed)
                cursor = deduped[-1].event_id if deduped else None
            else:
                pending = after
        else:
            deduped = dedupe_events(listed)
            cursor = deduped[-1].event_id if deduped else None
        seen = {event.event_id for event in dedupe_events(listed)}
        if not _emit_projection(service, execution_id, stream, cursor_found=cursor_found):
            return
        if not _emit_events(stream, pending, _sequences(listed)):
            return
        if pending:
            cursor = pending[-1].event_id
        while True:
            current = service.events(execution_id)
            if isinstance(current, Exception):
                _write_sse(stream, "error", {"message": str(current)})
                return
            fresh = events_after(current, cursor)
            if fresh is None:
                if not _emit_projection(service, execution_id, stream, cursor_found=False):
                    return
                deduped = dedupe_events(current)
                cursor = deduped[-1].event_id if deduped else None
                fresh = []
            new_events = [event for event in fresh if event.event_id not in seen]
            if new_events:
                if not _emit_events(stream, new_events, _sequences(current)):
                    return
                for event in new_events:
                    seen.add(event.event_id)
                cursor = new_events[-1].event_id
                if not _emit_projection(service, execution_id, stream, cursor_found=True):
                    return
            elif not _write_comment(stream, "keepalive"):
                return
            time.sleep(_POLL_SECONDS)

    def _load_rows(self) -> list[tuple[Any, list[Any]]] | Exception:
        """Read manifests and objective files. This does not read event logs."""
        service = self._service()
        listed = service.list_executions()
        if isinstance(listed, Exception):
            return listed
        rows: list[tuple[Any, list[Any]]] = []
        for execution in listed:
            objectives = service.list_objectives(execution.execution_id)
            if isinstance(objectives, Exception):
                return objectives
            rows.append((execution, objectives))
        return rows

    def _load_one(self, execution_id: str) -> tuple[Any, list[Any], list[Any]] | Exception:
        service = self._service()
        execution = service.show(execution_id)
        if isinstance(execution, Exception):
            return execution
        objectives = service.list_objectives(execution_id)
        if isinstance(objectives, Exception):
            return objectives
        events = service.events(execution_id)
        if isinstance(events, Exception):
            return events
        return execution, objectives, events

    def _load_events(self, execution_id: str) -> list[Any] | Exception:
        service = self._service()
        shown = service.show(execution_id)
        if isinstance(shown, Exception):
            return shown
        return service.events(execution_id)

    def _service(self) -> ExecutionService:
        return ExecutionService(self._session_root)

    def _reject(self, respond: JsonResponder, status: int, kind: str, message: str) -> None:
        respond(status, {"ok": False, "error": {"kind": kind, "message": message}})

    def _reject_exception(self, respond: JsonResponder, exc: Exception) -> None:
        status, kind = _status_for(exc)
        self._reject(respond, status, kind, str(exc))


def _emit_projection(
    service: ExecutionService,
    execution_id: str,
    stream: BinaryIO,
    *,
    cursor_found: bool,
) -> bool:
    """Send the current projection. Return False when the client is gone."""
    execution = service.show(execution_id)
    if isinstance(execution, Exception):
        _write_sse(stream, "error", {"message": str(execution)})
        return False
    objectives = service.list_objectives(execution_id)
    if isinstance(objectives, Exception):
        _write_sse(stream, "error", {"message": str(objectives)})
        return False
    events = service.events(execution_id)
    if isinstance(events, Exception):
        _write_sse(stream, "error", {"message": str(events)})
        return False
    detail: ExecutionDetail = project_detail(execution, objectives, events)
    payload = detail.model_dump(mode="json")
    payload["cursor_found"] = cursor_found
    return _write_sse(stream, "projection", payload)


def _sequences(events: list[Any]) -> dict[str, int]:
    """Map each event id to its index in the deduped log."""
    return {event.event_id: index for index, event in enumerate(dedupe_events(events))}


def _emit_events(stream: BinaryIO, events: list[Any], sequences: dict[str, int]) -> bool:
    """Send new events in log order. Return False when the client is gone."""
    for event in dedupe_events(events):
        public = PublicEvent(
            sequence=sequences.get(event.event_id, 0),
            event_id=event.event_id,
            execution_id=event.execution_id,
            event=event.event,
            timestamp=event.timestamp,
            actor=event.actor,
            objective_id=event.objective_id,
            from_state=event.from_state,
            to_state=event.to_state,
            payload=dict(event.payload),
            causation_id=event.causation_id,
        )
        if not _write_sse(stream, "execution.event", public.model_dump(mode="json"), event_id=event.event_id):
            return False
    return True


def _write_sse(stream: BinaryIO, event_name: str, payload: dict[str, Any], event_id: str | None = None) -> bool:
    """Write one SSE message. Return False when the socket is closed."""
    try:
        if event_id is not None:
            stream.write(f"id: {event_id}\n".encode("utf-8"))
        body = json.dumps(payload, separators=(",", ":"))
        stream.write(f"event: {event_name}\ndata: {body}\n\n".encode("utf-8"))
        stream.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        return False
    return True


def _write_comment(stream: BinaryIO, text: str) -> bool:
    """Write an SSE comment. Return False when the socket is closed."""
    try:
        stream.write(f": {text}\n\n".encode("utf-8"))
        stream.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        return False
    return True


def _list_query(params: dict[str, str]) -> ListQuery | ValueError:
    """Build a collection query from raw query parameters."""
    limit = _limit(params.get("limit"))
    if isinstance(limit, ValueError):
        return limit
    attention = _optional_bool(params.get("attention_required"))
    if isinstance(attention, ValueError):
        return attention
    sort = params.get("sort", "recent")
    if sort not in {"recent", "oldest_active", "progress", "created"}:
        return ValueError("sort must be recent, oldest_active, progress, or created")
    profile = params.get("profile") or params.get("runtime")
    if params.get("profile") and params.get("runtime") and params.get("profile") != params.get("runtime"):
        return ValueError("profile and runtime filters disagree")
    try:
        return ListQuery(
            status=params.get("status"),
            profile=profile,
            created_after=params.get("created_after"),
            created_before=params.get("created_before"),
            updated_after=params.get("updated_after"),
            attention_required=attention,
            sort=sort,  # type: ignore[arg-type]
            limit=limit,
            cursor=params.get("cursor"),
        )
    except ValueError as exc:
        return exc


def _limit(raw: str | None) -> int | ValueError:
    """Parse a page size. The default is 50 and the maximum is 200."""
    if raw is None or raw == "":
        return 50
    try:
        value = int(raw)
    except ValueError:
        return ValueError("limit must be an integer")
    if value < 1 or value > 200:
        return ValueError("limit must be between 1 and 200")
    return value


def _optional_bool(raw: str | None) -> bool | None | ValueError:
    """Parse a tri-state boolean query parameter."""
    if raw is None or raw == "":
        return None
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes"}:
        return True
    if lowered in {"0", "false", "no"}:
        return False
    return ValueError("attention_required must be true or false")


def _query_map(query: str) -> dict[str, str]:
    """Return the last value for each query key."""
    parsed = parse_qs(query, keep_blank_values=False)
    return {key: values[-1] for key, values in parsed.items() if values}


def _path_only(path: str) -> str:
    """Drop a query string if a caller passed the raw request target."""
    return path.split("?", 1)[0]


def _split_execution_path(path: str) -> tuple[str | None, str]:
    """Return ``(execution_id, action)`` for ``/v3/executions/{id}[/action]``."""
    prefix = f"{_COLLECTION}/"
    if not path.startswith(prefix):
        return None, ""
    rest = path[len(prefix) :]
    if rest == "" or "/" not in rest:
        if rest == "":
            return None, ""
        return rest, ""
    execution_id, action = rest.split("/", 1)
    if not execution_id or "/" in action:
        return None, ""
    return execution_id, action


def _header(headers: dict[str, str], name: str) -> str | None:
    """Read one header without caring about capitalization."""
    folded = name.lower()
    for key, value in headers.items():
        if key.lower() == folded and value.strip():
            return value.strip()
    return None


def _status_for(exc: Exception) -> tuple[int, str]:
    """Map a service exception to an HTTP status."""
    if isinstance(exc, FileNotFoundError):
        return 404, "not_found"
    if isinstance(exc, ValueError):
        text = str(exc)
        if text.startswith("invalid ") or "must be" in text or text == "unknown cursor":
            return 400, "validation_error"
        return 409, "invalid_transition"
    return 500, "execution_error"


__all__ = ["ExecutionWebHandler"]
