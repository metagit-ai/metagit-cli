#!/usr/bin/env python
"""Pydantic models for the execution aggregate."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = "1.0.0"

ExecutionState = Literal[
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
]

ObjectiveState = Literal[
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
]

WorkerState = Literal[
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
]

_SENSITIVE_KEY_PARTS: tuple[str, ...] = ("token", "secret", "password", "api_key")


def _reject_sensitive_keys(value: Any) -> None:
    """Raise ValueError when a payload key names a secret."""
    if isinstance(value, dict):
        for key, item in value.items():
            lowered = str(key).lower()
            if any(part in lowered for part in _SENSITIVE_KEY_PARTS):
                raise ValueError(f"payload key {key!r} is not allowed")
            _reject_sensitive_keys(item)
        return
    if isinstance(value, list):
        for item in value:
            _reject_sensitive_keys(item)


class Execution(BaseModel):
    """One execution. ``original_goal`` is immutable after construction."""

    model_config = ConfigDict(validate_assignment=True)

    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    execution_id: str
    name: str
    original_goal: str = Field(frozen=True)
    repository: str
    workdir: str
    profile: str
    state: ExecutionState
    plan_revision: int = 0
    active_objective_id: Optional[str] = None
    created_at: str
    updated_at: str

    def model_copy(
        self,
        *,
        update: Mapping[str, Any] | None = None,
        deep: bool = False,
    ) -> Execution:
        """Copy the execution. Replacing ``original_goal`` is rejected."""
        if update is not None and update.get("original_goal", self.original_goal) != self.original_goal:
            raise ValueError("original_goal cannot be replaced")
        return super().model_copy(update=update, deep=deep)

    def copy(
        self,
        *,
        include: Any = None,
        exclude: Any = None,
        update: Mapping[str, Any] | None = None,
        deep: bool = False,
    ) -> Execution:
        """Copy the execution. Replacing ``original_goal`` is rejected."""
        guarded = self.model_copy(update=update, deep=deep)
        if include is None and exclude is None:
            return guarded
        return super().copy(include=include, exclude=exclude, update=update, deep=deep)


class ExecutionObjective(BaseModel):
    """One ordered objective inside an execution."""

    objective_id: str
    execution_id: str
    title: str
    outcome: str
    acceptance: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    sequence: int
    state: ObjectiveState
    weight: int = 1
    created_at: str
    updated_at: str


class ExecutionEvent(BaseModel):
    """One append-only execution event."""

    model_config = ConfigDict(validate_assignment=True)

    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    event_id: str
    execution_id: str
    event: str
    timestamp: str
    actor: str
    objective_id: Optional[str] = None
    from_state: Optional[str] = None
    to_state: Optional[str] = None
    payload: dict[str, Any] = Field(default_factory=dict)
    causation_id: Optional[str] = None

    @field_validator("event")
    @classmethod
    def validate_event(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("event must be non-empty")
        return stripped

    @field_validator("payload")
    @classmethod
    def validate_payload(cls, value: dict[str, Any]) -> dict[str, Any]:
        _reject_sensitive_keys(value)
        return value


def ensure_execution_record(payload: Mapping[str, Any]) -> Execution:
    """Validate a manifest document before it is written."""
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"schema_version must be {SCHEMA_VERSION}")
    _reject_sensitive_keys(payload)
    return Execution.model_validate(payload)


def ensure_event_record(payload: Mapping[str, Any]) -> ExecutionEvent:
    """Validate an event document before it is written."""
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"schema_version must be {SCHEMA_VERSION}")
    _reject_sensitive_keys(payload)
    return ExecutionEvent.model_validate(payload)


class ProgressSnapshot(BaseModel):
    """Verified and estimated progress across execution objectives."""

    verified_weight: int
    estimated_weight: float
    verified_progress: float
    estimated_progress: float
    objectives_passed: int
    objectives_remaining: int
    acceptance_verified: int
    acceptance_total: int


__all__ = [
    "SCHEMA_VERSION",
    "Execution",
    "ExecutionEvent",
    "ExecutionObjective",
    "ExecutionState",
    "ObjectiveState",
    "ProgressSnapshot",
    "WorkerState",
    "ensure_event_record",
    "ensure_execution_record",
]
