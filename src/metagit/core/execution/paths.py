#!/usr/bin/env python
"""Resolve execution persistence paths under the session root."""

from __future__ import annotations

from pathlib import Path

from metagit.core.workspace.root_resolver import resolve_session_root


def executions_root(session_root: str) -> Path:
    """Return ``.metagit/executions`` under the resolved session root."""
    return Path(resolve_session_root(session_root)) / ".metagit" / "executions"


def execution_dir(session_root: str, execution_id: str) -> Path:
    """Return the directory for one execution."""
    return executions_root(session_root) / execution_id


def manifest_file(session_root: str, execution_id: str) -> Path:
    """Return ``manifest.json`` for one execution."""
    return execution_dir(session_root, execution_id) / "manifest.json"


def events_file(session_root: str, execution_id: str) -> Path:
    """Return ``events.jsonl`` for one execution."""
    return execution_dir(session_root, execution_id) / "events.jsonl"


def objective_file(session_root: str, execution_id: str, objective_id: str) -> Path:
    """Return the JSON file for one execution objective."""
    return execution_dir(session_root, execution_id) / "objectives" / f"{objective_id}.json"


def sequence_file(session_root: str) -> Path:
    """Return ``.metagit/executions/.sequence.json``."""
    return executions_root(session_root) / ".sequence.json"


__all__ = [
    "events_file",
    "execution_dir",
    "executions_root",
    "manifest_file",
    "objective_file",
    "sequence_file",
]
