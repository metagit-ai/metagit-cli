#!/usr/bin/env python
"""Read-only projections of the execution aggregate for observers.

The manifest, objective files, and ``events.jsonl`` stay authoritative.
This module does not write them and does not keep a second copy.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, get_args

from pydantic import BaseModel, Field

from metagit.core.execution.models import (
    Execution,
    ExecutionEvent,
    ExecutionObjective,
    ExecutionState,
)
from metagit.core.execution.transitions import verified_progress

VERIFIED_POLICY = (
    "verified_progress divides the weight of objectives in state passed by the total weight. "
    "Every other state counts as 0. A running objective is not counted as complete."
)
ESTIMATED_POLICY = (
    "estimated_progress uses the same passed weight, plus half the weight of objectives "
    "in running, handoff_pending, or validating. It is an estimate, not verification."
)
REPORTED_POLICY = "reported_progress is not stored. The API returns null."
ATTENTION_RULE = (
    "attention_required is true when the execution state is blocked, awaiting_approval, or failed, "
    "or any objective state is blocked, handoff_pending, or failed."
)
GIT_REASON = (
    "Execution records do not store branch, commit, pull request, or changed-file associations. "
    "None are inferred from the clock."
)
EVIDENCE_REASON = (
    "The execution record has no evidence collection. Acceptance criteria are stored on objectives. "
    "Validation results, artifacts, and approvals are not."
)
DECISIONS_NOTE = (
    "Rows come from durable events whose type or state is a blocker, failure, or decision. "
    "Transcripts are not summarized into decisions."
)
ELAPSED_NOTE = (
    "elapsed_seconds is wall time from created_at to updated_at for completed, failed, and cancelled "
    "executions, otherwise from created_at to the server clock. Pause time is not removed. "
    "Sessions, tokens, cost, tool calls, retries, and workers are not stored."
)
ACTIVE_OBJECTIVE_DERIVED = (
    "Derived from the earliest objective in running, handoff_pending, or validating. "
    "The manifest active_objective_id is empty."
)

_TERMINAL_STATES = frozenset({"completed", "failed", "cancelled"})
_ACTIVE_STATES = frozenset(
    {
        "draft",
        "initializing",
        "planning",
        "ready",
        "running",
        "awaiting_approval",
        "validating",
        "finalizing",
    }
)
_ATTENTION_EXECUTION = frozenset({"blocked", "awaiting_approval", "failed"})
_ATTENTION_OBJECTIVE = frozenset({"blocked", "handoff_pending", "failed"})
_DERIVED_ACTIVE = frozenset({"running", "handoff_pending", "validating"})
_EXECUTION_STATES = frozenset(get_args(ExecutionState))
_SORTS = frozenset({"recent", "oldest_active", "progress", "created"})
_ORDERS = frozenset({"asc", "desc"})
_BLOCKER_STATES = frozenset({"blocked", "awaiting_approval"})
_OBJECTIVE_BLOCKERS = frozenset({"blocked", "handoff_pending"})

SortName = Literal["recent", "oldest_active", "progress", "created"]
OrderName = Literal["asc", "desc"]
ActiveSource = Literal["recorded", "derived", "unavailable"]


class ProgressPolicy(BaseModel):
    """Documented meaning of the three progress numbers."""

    verified: str = VERIFIED_POLICY
    estimated: str = ESTIMATED_POLICY
    reported: str = REPORTED_POLICY


class UnavailableSection(BaseModel):
    """A section the store cannot fill."""

    available: bool
    reason: str


class ExecutionSummary(BaseModel):
    """One execution, without its event log."""

    id: str
    name: str
    goal: str
    status: str
    profile: str
    runtime: str
    runtime_source: Literal["profile"] = "profile"
    repository: str
    workdir: str
    objective_count: int
    passed_objectives: int
    reported_progress: float | None = None
    verified_progress: float | None = None
    estimated_progress: float | None = None
    progress_available: bool
    active_objective_id: str | None = None
    active_objective: str | None = None
    active_objective_source: ActiveSource
    active_objective_note: str | None = None
    attention_required: bool
    attention_reasons: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class ObjectiveView(BaseModel):
    """One stored objective plus dependency links taken from ``depends_on``."""

    objective_id: str
    title: str
    outcome: str
    status: str
    weight: int
    depends_on: list[str] = Field(default_factory=list)
    child_ids: list[str] = Field(default_factory=list)
    acceptance: list[str] = Field(default_factory=list)
    reported_progress: float | None = None
    verified_complete: bool
    created_at: str
    updated_at: str
    started_at: str | None = None
    completed_at: str | None = None
    evidence_available: bool = False
    git_available: bool = False


class DecisionRecord(BaseModel):
    """A blocker, failure, or decision copied from one durable event."""

    kind: Literal["decision", "blocker", "failure"]
    description: str
    timestamp: str
    objective_id: str | None = None
    status: str | None = None
    event_id: str
    attention_required: bool
    source: Literal["durable_event"] = "durable_event"


class EvidenceSection(BaseModel):
    """Evidence collection. Empty until the store records evidence."""

    available: bool
    reason: str
    items: list[dict[str, str]] = Field(default_factory=list)


class ResourceSection(BaseModel):
    """Resource fields. Only elapsed wall time is calculable today."""

    elapsed_seconds: int | None = None
    elapsed_available: bool
    note: str = ELAPSED_NOTE
    agent_sessions: int | None = None
    model_usage: str | None = None
    token_consumption: int | None = None
    estimated_cost: float | None = None
    tool_invocations: int | None = None
    retry_count: int | None = None
    concurrent_workers: int | None = None


class ExecutionDetail(BaseModel):
    """One execution, its objectives, and the sections an observer can trust."""

    summary: ExecutionSummary
    original_goal: str
    plan_revision: int
    schema_version: str
    objectives: list[ObjectiveView]
    objective_roots: list[str]
    dependency_cycle: bool
    progress_policy: ProgressPolicy = Field(default_factory=ProgressPolicy)
    started_at: str | None = None
    git: UnavailableSection
    decisions: list[DecisionRecord]
    decisions_note: str = DECISIONS_NOTE
    evidence: EvidenceSection
    resources: ResourceSection


class ExecutionCounts(BaseModel):
    """Counts over the unfiltered collection."""

    total: int
    active: int
    paused: int
    blocked: int
    completed: int
    failed: int
    cancelled: int
    attention_required: int
    by_status: dict[str, int]
    profiles: list[str] = Field(default_factory=list)


class ExecutionListResult(BaseModel):
    """A page of summaries plus collection counts."""

    items: list[ExecutionSummary]
    next_cursor: str | None
    counts: ExecutionCounts
    attention_rule: str = ATTENTION_RULE
    progress_policy: ProgressPolicy = Field(default_factory=ProgressPolicy)


class PublicEvent(BaseModel):
    """One durable event safe to show. ``sequence`` is its index in the deduped log."""

    sequence: int
    event_id: str
    execution_id: str
    event: str
    timestamp: str
    actor: str
    objective_id: str | None = None
    from_state: str | None = None
    to_state: str | None = None
    payload: dict[str, object] = Field(default_factory=dict)
    causation_id: str | None = None


class EventPage(BaseModel):
    """One page of durable events."""

    items: list[PublicEvent]
    next_cursor: str | None
    order: OrderName


class ListQuery(BaseModel):
    """Filters for the execution collection. Counts ignore these filters."""

    status: str | None = None
    profile: str | None = None
    created_after: str | None = None
    created_before: str | None = None
    updated_after: str | None = None
    attention_required: bool | None = None
    sort: SortName = "recent"
    limit: int = 50
    cursor: str | None = None


def dedupe_events(events: list[ExecutionEvent]) -> list[ExecutionEvent]:
    """Keep the first copy of each ``event_id`` in log order."""
    seen: set[str] = set()
    rows: list[ExecutionEvent] = []
    for event in events:
        if event.event_id in seen:
            continue
        seen.add(event.event_id)
        rows.append(event)
    return rows


def summarize_execution(
    execution: Execution,
    objectives: list[ExecutionObjective],
) -> ExecutionSummary:
    """Project one execution from its manifest and objective files."""
    passed = sum(1 for item in objectives if item.state == "passed")
    total_weight = sum(item.weight for item in objectives)
    verified: float | None = None
    estimated: float | None = None
    progress_available = total_weight > 0
    if progress_available:
        snapshot = verified_progress(objectives)
        verified = snapshot.verified_progress
        estimated = snapshot.estimated_progress
    active_id, active_title, source, note = _active_objective(execution, objectives)
    reasons = _attention_reasons(execution, objectives)
    return ExecutionSummary(
        id=execution.execution_id,
        name=execution.name,
        goal=execution.original_goal,
        status=execution.state,
        profile=execution.profile,
        runtime=execution.profile,
        repository=execution.repository,
        workdir=execution.workdir,
        objective_count=len(objectives),
        passed_objectives=passed,
        verified_progress=verified,
        estimated_progress=estimated,
        progress_available=progress_available,
        active_objective_id=active_id,
        active_objective=active_title,
        active_objective_source=source,
        active_objective_note=note,
        attention_required=bool(reasons),
        attention_reasons=reasons,
        created_at=execution.created_at,
        updated_at=execution.updated_at,
    )


def project_collection(
    rows: list[tuple[Execution, list[ExecutionObjective]]],
    query: ListQuery,
) -> ExecutionListResult | ValueError:
    """Filter and page summaries. ``rows`` must not require the event log."""
    if query.sort not in _SORTS:
        return ValueError(f"sort must be one of {sorted(_SORTS)}")
    if query.limit < 1 or query.limit > 200:
        return ValueError("limit must be between 1 and 200")
    if query.status is not None and query.status not in _EXECUTION_STATES:
        return ValueError(f"status must be one of {sorted(_EXECUTION_STATES)}")
    created_after = _parse_bound(query.created_after, "created_after")
    if isinstance(created_after, ValueError):
        return created_after
    created_before = _parse_bound(query.created_before, "created_before")
    if isinstance(created_before, ValueError):
        return created_before
    updated_after = _parse_bound(query.updated_after, "updated_after")
    if isinstance(updated_after, ValueError):
        return updated_after
    if created_after is not None and created_before is not None and created_after > created_before:
        return ValueError("created_after is after created_before")

    summaries = [summarize_execution(execution, objectives) for execution, objectives in rows]
    counts = _counts(summaries)
    filtered = [
        item
        for item in summaries
        if _matches(
            item,
            status=query.status,
            profile=query.profile,
            created_after=created_after,
            created_before=created_before,
            updated_after=updated_after,
            attention_required=query.attention_required,
        )
    ]
    ordered = _sort_summaries(filtered, query.sort)
    page, cursor, error = _page_by_id(ordered, limit=query.limit, cursor=query.cursor)
    if isinstance(error, ValueError):
        return error
    return ExecutionListResult(items=page, next_cursor=cursor, counts=counts)


def project_detail(
    execution: Execution,
    objectives: list[ExecutionObjective],
    events: list[ExecutionEvent],
    *,
    now: datetime | None = None,
) -> ExecutionDetail:
    """Project one execution, including sections that are explicitly unavailable."""
    deduped = dedupe_events(events)
    summary = summarize_execution(execution, objectives)
    child_ids, roots, cycle = _forest(objectives)
    views = [
        _objective_view(item, deduped, child_ids.get(item.objective_id, []))
        for item in sorted(objectives, key=lambda row: (row.sequence, row.objective_id))
    ]
    clock = now if now is not None else datetime.now(timezone.utc)
    return ExecutionDetail(
        summary=summary,
        original_goal=execution.original_goal,
        plan_revision=execution.plan_revision,
        schema_version=execution.schema_version,
        objectives=views,
        objective_roots=roots,
        dependency_cycle=cycle,
        started_at=_first_timestamp(deduped, event_name="execution.started"),
        git=UnavailableSection(available=False, reason=GIT_REASON),
        decisions=_decisions(deduped),
        evidence=EvidenceSection(available=False, reason=EVIDENCE_REASON, items=[]),
        resources=_resources(execution, clock),
    )


def project_events(
    events: list[ExecutionEvent],
    *,
    limit: int,
    cursor: str | None,
    order: str,
    event_name: str | None,
    objective_id: str | None,
    after: str | None,
    before: str | None,
) -> EventPage | ValueError:
    """Page the deduped log. ``sequence`` stays the index in that full log."""
    if order not in _ORDERS:
        return ValueError("order must be asc or desc")
    if limit < 1 or limit > 200:
        return ValueError("limit must be between 1 and 200")
    after_at = _parse_bound(after, "after")
    if isinstance(after_at, ValueError):
        return after_at
    before_at = _parse_bound(before, "before")
    if isinstance(before_at, ValueError):
        return before_at
    public = [_public_event(event, index) for index, event in enumerate(dedupe_events(events))]
    filtered = [
        item
        for item in public
        if _event_matches(
            item,
            event_name=event_name,
            objective_id=objective_id,
            after_at=after_at,
            before_at=before_at,
        )
    ]
    ordered = filtered if order == "asc" else list(reversed(filtered))
    start, error = _cursor_start([item.event_id for item in ordered], cursor)
    if isinstance(error, ValueError):
        return error
    page = ordered[start : start + limit]
    next_cursor = page[-1].event_id if start + limit < len(ordered) and page else None
    return EventPage(items=page, next_cursor=next_cursor, order=order)  # type: ignore[arg-type]


def empty_evidence() -> EvidenceSection:
    """Return the evidence contract used when the store has no evidence model."""
    return EvidenceSection(available=False, reason=EVIDENCE_REASON, items=[])


def events_after(events: list[ExecutionEvent], cursor: str | None) -> list[ExecutionEvent] | None:
    """Return deduped events after ``cursor``. ``None`` means the cursor is not in the log."""
    deduped = dedupe_events(events)
    if cursor is None:
        return []
    for index, event in enumerate(deduped):
        if event.event_id == cursor:
            return deduped[index + 1 :]
    return None


def _active_objective(
    execution: Execution,
    objectives: list[ExecutionObjective],
) -> tuple[str | None, str | None, ActiveSource, str | None]:
    """Prefer the recorded id. Otherwise use the earliest in-flight objective."""
    by_id = {item.objective_id: item for item in objectives}
    recorded = execution.active_objective_id
    if recorded:
        match = by_id.get(recorded)
        title = match.title if match is not None else None
        return recorded, title, "recorded", None
    inflight = [item for item in objectives if item.state in _DERIVED_ACTIVE]
    if not inflight:
        return None, None, "unavailable", None
    inflight.sort(key=lambda item: (item.sequence, item.objective_id))
    chosen = inflight[0]
    return chosen.objective_id, chosen.title, "derived", ACTIVE_OBJECTIVE_DERIVED


def _attention_reasons(
    execution: Execution,
    objectives: list[ExecutionObjective],
) -> list[str]:
    """List stored states that need a person. This does not read transcripts."""
    reasons: list[str] = []
    if execution.state in _ATTENTION_EXECUTION:
        reasons.append(f"execution state is {execution.state}")
    for item in objectives:
        if item.state in _ATTENTION_OBJECTIVE:
            reasons.append(f"objective {item.objective_id} is {item.state}")
    return reasons


def _counts(summaries: list[ExecutionSummary]) -> ExecutionCounts:
    """Count stored executions by lifecycle state."""
    by_status: dict[str, int] = {}
    for item in summaries:
        by_status[item.status] = by_status.get(item.status, 0) + 1
    return ExecutionCounts(
        total=len(summaries),
        active=sum(1 for item in summaries if item.status in _ACTIVE_STATES),
        paused=by_status.get("paused", 0),
        blocked=by_status.get("blocked", 0),
        completed=by_status.get("completed", 0),
        failed=by_status.get("failed", 0),
        cancelled=by_status.get("cancelled", 0),
        attention_required=sum(1 for item in summaries if item.attention_required),
        by_status=by_status,
        profiles=sorted({item.profile for item in summaries}),
    )


def _matches(
    item: ExecutionSummary,
    *,
    status: str | None,
    profile: str | None,
    created_after: datetime | None,
    created_before: datetime | None,
    updated_after: datetime | None,
    attention_required: bool | None,
) -> bool:
    """Return True when a summary satisfies the collection filters."""
    if status is not None and item.status != status:
        return False
    if profile is not None and item.profile != profile:
        return False
    created = _parse_stored(item.created_at)
    updated = _parse_stored(item.updated_at)
    if created_after is not None and (created is None or created < created_after):
        return False
    if created_before is not None and (created is None or created > created_before):
        return False
    if updated_after is not None and (updated is None or updated < updated_after):
        return False
    return attention_required is None or item.attention_required is attention_required


def _sort_summaries(items: list[ExecutionSummary], sort: SortName) -> list[ExecutionSummary]:
    """Sort a filtered page. Python's sort is stable."""
    rows = list(items)
    rows.sort(key=lambda item: item.id)
    if sort == "recent":
        rows.sort(key=lambda item: item.updated_at, reverse=True)
        return rows
    if sort == "created":
        rows.sort(key=lambda item: item.created_at, reverse=True)
        return rows
    if sort == "progress":
        rows.sort(key=lambda item: (item.verified_progress is None, -(item.verified_progress or 0.0)))
        return rows
    rows.sort(key=lambda item: item.created_at)
    rows.sort(key=lambda item: item.status in _TERMINAL_STATES)
    return rows


def _page_by_id(
    items: list[ExecutionSummary],
    *,
    limit: int,
    cursor: str | None,
) -> tuple[list[ExecutionSummary], str | None, ValueError | None]:
    """Return the page after ``cursor`` and the id that continues it."""
    start, error = _cursor_start([item.id for item in items], cursor)
    if isinstance(error, ValueError):
        return [], None, error
    page = items[start : start + limit]
    next_cursor = page[-1].id if start + limit < len(items) and page else None
    return page, next_cursor, None


def _cursor_start(ids: list[str], cursor: str | None) -> tuple[int, ValueError | None]:
    """Return the index just after ``cursor``."""
    if cursor is None or cursor == "":
        return 0, None
    if cursor not in ids:
        return 0, ValueError("unknown cursor")
    return ids.index(cursor) + 1, None


def _forest(
    objectives: list[ExecutionObjective],
) -> tuple[dict[str, list[str]], list[str], bool]:
    """Build child links from ``depends_on`` and drop edges that return to a parent."""
    ordered = sorted(objectives, key=lambda item: (item.sequence, item.objective_id))
    ids = {item.objective_id for item in ordered}
    raw: dict[str, list[str]] = {item.objective_id: [] for item in ordered}
    for item in ordered:
        for dependency in item.depends_on:
            if dependency in ids and dependency != item.objective_id:
                raw[dependency].append(item.objective_id)
    referenced = {child for children in raw.values() for child in children}
    roots = [item.objective_id for item in ordered if item.objective_id not in referenced]
    children: dict[str, list[str]] = {item.objective_id: [] for item in ordered}
    seen: set[str] = set()
    cycle = False

    def walk(objective_id: str, stack: set[str]) -> None:
        nonlocal cycle
        for child in raw.get(objective_id, []):
            if child in stack:
                cycle = True
                continue
            if child in seen:
                continue
            children[objective_id].append(child)
            seen.add(child)
            walk(child, stack | {child})

    for root in roots:
        seen.add(root)
        walk(root, {root})
    for item in ordered:
        if item.objective_id in seen:
            continue
        cycle = True
        roots.append(item.objective_id)
        seen.add(item.objective_id)
        walk(item.objective_id, {item.objective_id})
    return children, roots, cycle


def _objective_view(
    objective: ExecutionObjective,
    events: list[ExecutionEvent],
    child_ids: list[str],
) -> ObjectiveView:
    """Copy one objective and attach timestamps taken from its state events."""
    started: str | None = None
    completed: str | None = None
    for event in events:
        if event.objective_id != objective.objective_id or event.event != "objective.state.changed":
            continue
        if event.to_state == "running" and started is None:
            started = event.timestamp
        if event.to_state == "passed":
            completed = event.timestamp
    return ObjectiveView(
        objective_id=objective.objective_id,
        title=objective.title,
        outcome=objective.outcome,
        status=objective.state,
        weight=objective.weight,
        depends_on=list(objective.depends_on),
        child_ids=list(child_ids),
        acceptance=list(objective.acceptance),
        verified_complete=objective.state == "passed",
        created_at=objective.created_at,
        updated_at=objective.updated_at,
        started_at=started,
        completed_at=completed,
    )


def _decisions(events: list[ExecutionEvent]) -> list[DecisionRecord]:
    """Copy blocker, failure, and decision events. Do not invent any."""
    rows: list[DecisionRecord] = []
    for event in events:
        kind = _decision_kind(event)
        if kind is None:
            continue
        status = event.to_state
        rows.append(
            DecisionRecord(
                kind=kind,
                description=_decision_text(event),
                timestamp=event.timestamp,
                objective_id=event.objective_id,
                status=status,
                event_id=event.event_id,
                attention_required=status in _BLOCKER_STATES or status in _OBJECTIVE_BLOCKERS,
            )
        )
    return rows


def _decision_kind(event: ExecutionEvent) -> Literal["decision", "blocker", "failure"] | None:
    """Classify one event, or return None when it is ordinary progress."""
    decision = event.payload.get("decision")
    if event.event.startswith("decision.") or isinstance(decision, str):
        return "decision"
    if event.to_state in _BLOCKER_STATES or event.event in {"execution.blocked", "execution.failed"}:
        return "blocker" if event.to_state != "failed" and event.event != "execution.failed" else "failure"
    if event.event == "objective.state.changed" and event.to_state in _OBJECTIVE_BLOCKERS:
        return "blocker"
    if event.event == "objective.state.changed" and event.to_state == "failed":
        return "failure"
    return None


def _decision_text(event: ExecutionEvent) -> str:
    """Describe a classified event from its stored type and states."""
    decision = event.payload.get("decision")
    if isinstance(decision, str) and decision.strip():
        return decision.strip()
    origin = event.from_state or "unset"
    target = event.to_state or "unset"
    if event.objective_id:
        return f"{event.event} for {event.objective_id}: {origin} -> {target}"
    return f"{event.event}: {origin} -> {target}"


def _resources(execution: Execution, now: datetime) -> ResourceSection:
    """Calculate wall time. Leave every other resource null."""
    start = _parse_stored(execution.created_at)
    if start is None:
        return ResourceSection(elapsed_seconds=None, elapsed_available=False)
    end = _parse_stored(execution.updated_at) if execution.state in _TERMINAL_STATES else now
    if end is None:
        return ResourceSection(elapsed_seconds=None, elapsed_available=False)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    seconds = int((end - start).total_seconds())
    if seconds < 0:
        seconds = 0
    return ResourceSection(elapsed_seconds=seconds, elapsed_available=True)


def _public_event(event: ExecutionEvent, sequence: int) -> PublicEvent:
    """Copy one event into the observer shape."""
    return PublicEvent(
        sequence=sequence,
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


def _event_matches(
    item: PublicEvent,
    *,
    event_name: str | None,
    objective_id: str | None,
    after_at: datetime | None,
    before_at: datetime | None,
) -> bool:
    """Return True when one public event satisfies the history filters."""
    if event_name is not None and item.event != event_name:
        return False
    if objective_id is not None and item.objective_id != objective_id:
        return False
    stamp = _parse_stored(item.timestamp)
    if after_at is not None and (stamp is None or stamp < after_at):
        return False
    return before_at is None or (stamp is not None and stamp <= before_at)


def _first_timestamp(events: list[ExecutionEvent], *, event_name: str) -> str | None:
    """Return the timestamp of the first event with ``event_name``."""
    for event in events:
        if event.event == event_name:
            return event.timestamp
    return None


def _parse_bound(value: str | None, field: str) -> datetime | None | ValueError:
    """Parse a filter timestamp. ``None`` means the filter was omitted."""
    if value is None or value == "":
        return None
    parsed = _parse_stored(value)
    if parsed is None:
        return ValueError(f"{field} must be an ISO-8601 timestamp")
    return parsed


def _parse_stored(value: str) -> datetime | None:
    """Parse a timestamp written by the execution service or an ISO filter."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


__all__ = [
    "ATTENTION_RULE",
    "DECISIONS_NOTE",
    "ELAPSED_NOTE",
    "EVIDENCE_REASON",
    "GIT_REASON",
    "DecisionRecord",
    "EventPage",
    "EvidenceSection",
    "ExecutionCounts",
    "ExecutionDetail",
    "ExecutionListResult",
    "ExecutionSummary",
    "ListQuery",
    "ObjectiveView",
    "ProgressPolicy",
    "PublicEvent",
    "ResourceSection",
    "UnavailableSection",
    "dedupe_events",
    "empty_evidence",
    "events_after",
    "project_collection",
    "project_detail",
    "project_events",
    "summarize_execution",
]
