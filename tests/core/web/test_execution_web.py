#!/usr/bin/env python
"""HTTP tests for the execution observatory."""

from __future__ import annotations

import json
import socket
import time
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from typing import Any

from metagit.core.execution.service import ExecutionService
from metagit.core.web.server import build_web_server


def _workspace(tmp_path: Path) -> tuple[Path, Path]:
    (tmp_path / ".metagit.yml").write_text(
        "name: workspace\nkind: application\ndescription: execution observatory\n",
        encoding="utf-8",
    )
    appconfig = tmp_path / "metagit.config.yaml"
    appconfig.write_text(
        "config:\n  workspace:\n    path: ./sync\n",
        encoding="utf-8",
    )
    return tmp_path, appconfig


def _start_server(root: Path, appconfig: Path) -> tuple[Any, str, int]:
    server = build_web_server(
        root=str(root),
        appconfig_path=str(appconfig),
        host="127.0.0.1",
        port=0,
    )
    host, port = server.server_address
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, str(host), int(port)


def _request(
    host: str,
    port: int,
    method: str,
    path: str,
    body: bytes | None = None,
) -> tuple[int, dict[str, Any]]:
    conn = HTTPConnection(host, port, timeout=10)
    try:
        conn.request(method, path, body=body, headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        payload = json.loads(response.read().decode("utf-8"))
        return response.status, payload
    finally:
        conn.close()


def _create(root: Path, *, name: str = "Nightshift", profile: str = "nightshift") -> str:
    service = ExecutionService(str(root))
    created = service.create(
        name=name,
        goal="Migrate the service",
        profile=profile,
        repository="metagit-cli",
        workdir="/work",
        actor="test",
    )
    assert not isinstance(created, Exception)
    return created.execution_id


def _advance(root: Path, execution_id: str, *targets: str) -> None:
    service = ExecutionService(str(root))
    for target in targets:
        result = service.transition(execution_id, target, actor="test")
        assert not isinstance(result, Exception), result


def test_empty_collection(tmp_path: Path) -> None:
    root, appconfig = _workspace(tmp_path)
    server, host, port = _start_server(root, appconfig)
    try:
        status, body = _request(host, port, "GET", "/v3/executions")
        assert status == 200
        assert body["ok"] is True
        assert body["items"] == []
        assert body["next_cursor"] is None
        assert body["counts"]["total"] == 0
        assert body["counts"]["attention_required"] == 0
    finally:
        server.shutdown()


def test_detail_events_pause_resume_and_restart(tmp_path: Path) -> None:
    root, appconfig = _workspace(tmp_path)
    execution_id = _create(root)
    _advance(root, execution_id, "initializing", "planning", "ready", "running")
    service = ExecutionService(str(root))
    added = service.add_objective(
        execution_id,
        title="Port business logic",
        outcome="Behavior matches the legacy service",
        acceptance=["parity report exists"],
        actor="test",
    )
    assert not isinstance(added, Exception)
    for target in ("ready", "running"):
        moved = service.transition_objective(execution_id, added.objective_id, target, actor="test")
        assert not isinstance(moved, Exception), moved
    server, host, port = _start_server(root, appconfig)
    try:
        status, listing = _request(host, port, "GET", "/v3/executions?runtime=nightshift")
        assert status == 200
        assert listing["counts"]["total"] == 1
        assert listing["items"][0]["id"] == execution_id
        assert listing["items"][0]["status"] == "running"
        assert listing["items"][0]["reported_progress"] is None
        assert listing["items"][0]["verified_progress"] == 0.0
        assert listing["items"][0]["estimated_progress"] == 0.5
        assert listing["items"][0]["active_objective"] == "Port business logic"
        assert listing["items"][0]["active_objective_source"] == "derived"

        status, detail = _request(host, port, "GET", f"/v3/executions/{execution_id}")
        assert status == 200
        execution = detail["execution"]
        assert execution["original_goal"] == "Migrate the service"
        assert execution["git"]["available"] is False
        assert execution["evidence"]["items"] == []
        assert execution["objectives"][0]["verified_complete"] is False
        assert execution["objectives"][0]["started_at"] is not None
        assert execution["resources"]["token_consumption"] is None
        assert execution["resources"]["elapsed_available"] is True

        status, events = _request(host, port, "GET", f"/v3/executions/{execution_id}/events?limit=1&order=asc")
        assert status == 200
        assert len(events["items"]) == 1
        assert events["items"][0]["event"] == "execution.created"
        assert events["next_cursor"] == events["items"][0]["event_id"]
        status, nxt = _request(
            host,
            port,
            "GET",
            f"/v3/executions/{execution_id}/events?limit=1&order=asc&cursor={events['next_cursor']}",
        )
        assert status == 200
        assert nxt["items"][0]["event"] != "execution.created"

        status, missing = _request(host, port, "GET", "/v3/executions/missing-id")
        assert status == 404
        status, unsafe = _request(host, port, "GET", "/v3/executions/..")
        assert status == 400
        status, evidence = _request(host, port, "GET", f"/v3/executions/{execution_id}/evidence")
        assert status == 200
        assert evidence["available"] is False
        assert evidence["items"] == []

        before = service.events(execution_id)
        assert not isinstance(before, Exception)
        status, paused = _request(host, port, "POST", f"/v3/executions/{execution_id}/pause")
        assert status == 200, paused
        assert paused["execution"]["summary"]["status"] == "paused"
        after_pause = service.events(execution_id)
        assert not isinstance(after_pause, Exception)
        assert any(event.event == "execution.paused" and event.actor == "web" for event in after_pause)
        status, illegal = _request(host, port, "POST", f"/v3/executions/{execution_id}/pause")
        assert status == 409
        still = service.events(execution_id)
        assert not isinstance(still, Exception)
        assert len(still) == len(after_pause)

        status, resumed = _request(host, port, "POST", f"/v3/executions/{execution_id}/resume")
        assert status == 200
        assert resumed["execution"]["summary"]["status"] == "running"
        after_resume = service.events(execution_id)
        assert not isinstance(after_resume, Exception)
        assert any(event.event == "execution.resumed" for event in after_resume)
    finally:
        server.shutdown()

    restarted, host, port = _start_server(root, appconfig)
    try:
        status, detail = _request(host, port, "GET", f"/v3/executions/{execution_id}")
        assert status == 200
        assert detail["execution"]["summary"]["status"] == "running"
        status, events = _request(host, port, "GET", f"/v3/executions/{execution_id}/events?event=execution.resumed")
        assert status == 200
        assert len(events["items"]) == 1
    finally:
        restarted.shutdown()


def test_rebuild_from_events_remains_visible(tmp_path: Path) -> None:
    root, appconfig = _workspace(tmp_path)
    execution_id = _create(root)
    manifest = root / ".metagit" / "executions" / execution_id / "manifest.json"
    manifest.unlink()
    rebuilt = ExecutionService(str(root)).rebuild(execution_id)
    assert not isinstance(rebuilt, Exception)
    server, host, port = _start_server(root, appconfig)
    try:
        status, detail = _request(host, port, "GET", f"/v3/executions/{execution_id}")
        assert status == 200
        assert detail["execution"]["summary"]["goal"] == "Migrate the service"
        assert detail["execution"]["summary"]["status"] == "draft"
    finally:
        server.shutdown()


def test_stream_emits_new_events_once(tmp_path: Path) -> None:
    root, appconfig = _workspace(tmp_path)
    execution_id = _create(root)
    server, host, port = _start_server(root, appconfig)
    conn = HTTPConnection(host, port, timeout=5)
    try:
        conn.request("GET", f"/v3/executions/{execution_id}/stream")
        response = conn.getresponse()
        assert response.status == 200
        assert response.getheader("Content-Type", "").startswith("text/event-stream")
        opened = _read_until(conn, response, b"event: projection")
        assert b'"event":"execution.created"' not in opened
        _advance(root, execution_id, "initializing")
        payload = _read_until(conn, response, b"execution.initialized", initial=opened)
        assert payload.count(b"execution.initialized") == 1
        event_id = _event_id(payload, "execution.initialized")
        extra = _read_for(conn, response, 0.6)
        assert (payload + extra).count(b"execution.initialized") == 1
    finally:
        conn.close()
        server.shutdown()

    server, host, port = _start_server(root, appconfig)
    replay = HTTPConnection(host, port, timeout=5)
    try:
        replay.request("GET", f"/v3/executions/{execution_id}/stream?cursor={event_id.decode('utf-8')}")
        response = replay.getresponse()
        assert response.status == 200
        followed = _read_for(replay, response, 0.8)
        assert b"execution.initialized" not in followed
        assert b"event: projection" in followed
    finally:
        replay.close()
        server.shutdown()


def _read_until(conn: HTTPConnection, response: Any, needle: bytes, *, initial: bytes = b"") -> bytes:
    """Read the stream until ``needle`` appears."""
    buf = initial
    if conn.sock is not None:
        conn.sock.settimeout(0.5)
    deadline = time.time() + 4
    while time.time() < deadline and needle not in buf:
        try:
            chunk = response.read(1024)
        except (TimeoutError, socket.timeout):
            continue
        if not chunk:
            break
        buf += chunk
    assert needle in buf, buf.decode("utf-8", errors="replace")
    return buf


def _read_for(conn: HTTPConnection, response: Any, seconds: float) -> bytes:
    """Read whatever arrives within ``seconds``."""
    if conn.sock is not None:
        conn.sock.settimeout(0.3)
    buf = b""
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            chunk = response.read(1024)
        except (TimeoutError, socket.timeout):
            continue
        if not chunk:
            break
        buf += chunk
    return buf


def _event_id(payload: bytes, event_name: str) -> bytes:
    """Return the SSE id that precedes an event payload containing ``event_name``."""
    marker = f'"event":"{event_name}"'.encode("utf-8")
    at = payload.rfind(marker)
    window = payload[max(0, at - 400) : at]
    line = [item for item in window.splitlines() if item.startswith(b"id: ")][-1]
    return line.split(b"id: ", 1)[1]
