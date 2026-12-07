---
title: Execution observatory
---

<!-- modality:execution_framework -->

# Execution observatory

`metagit web serve` shows durable executions at `/executions`. The page reads the execution store under `.metagit/executions/` through `ExecutionService`. It does not keep a second manifest, and it does not launch a runtime.

The HTTP routes use the existing `/v3` prefix.

## What the store can show

| Question | Source |
| --- | --- |
| Which executions exist, and in what state | `manifest.json` |
| What the execution is for | `original_goal` |
| Which objectives exist, their weight, acceptance text, and `depends_on` links | objective JSON files |
| Verified and estimated progress | `verified_progress` in `metagit.core.execution.transitions` |
| What happened | `events.jsonl`, deduped by `event_id` in log order |
| Whether pause or resume is legal | the execution transition table |

`runtime` in the API is the stored `profile`. There is no separate runtime id. `runtime_source` is `profile`.

`active_objective_id` on the manifest is used when it is set. The service does not set it today. The observatory then names the earliest objective in `running`, `handoff_pending`, or `validating` and marks that choice `derived`. If none of those states are present, the active objective is unavailable.

Attention is true when the execution state is `blocked`, `awaiting_approval`, or `failed`, or any objective state is `blocked`, `handoff_pending`, or `failed`.

## Progress

Reported progress is not stored. The API returns `reported_progress: null`.

Verified progress is the weight of objectives in state `passed` divided by the total weight. Every other state counts as 0. A running objective is not treated as complete.

Estimated progress adds half the weight of objectives in `running`, `handoff_pending`, or `validating`. It is an estimate.

If the total weight is 0, both ratios are null and `progress_available` is false.

## Unavailable on purpose

These sections stay empty until the store records them. The UI prints the reason from the API.

- Git branch, commit, pull request, and changed-file links. Nothing is inferred from timestamps.
- Evidence items. Acceptance text on an objective is not evidence that the criterion passed.
- Decisions summarized from a transcript. The decisions list copies durable events whose state is a blocker or a failure, or whose type starts with `decision.`.
- Resource counters other than wall-clock elapsed time. Elapsed time runs from `created_at` to `updated_at` for `completed`, `failed`, and `cancelled`, and from `created_at` to the server clock otherwise. Pause time is not removed.

## HTTP

Collection counts ignore the list filters. The list route does not read event logs.

```bash
curl -sS 'http://127.0.0.1:8787/v3/executions?status=running&runtime=nightshift&sort=recent'
curl -sS http://127.0.0.1:8787/v3/executions/EX-20261207-001
curl -sS 'http://127.0.0.1:8787/v3/executions/EX-20261207-001/events?limit=50&order=desc'
curl -sS http://127.0.0.1:8787/v3/executions/EX-20261207-001/evidence
curl -sS -X POST http://127.0.0.1:8787/v3/executions/EX-20261207-001/pause
curl -sS -X POST http://127.0.0.1:8787/v3/executions/EX-20261207-001/resume
```

`sort` is `recent`, `oldest_active`, `progress`, or `created`. `oldest_active` lists non-terminal executions first, oldest `created_at` first. Terminal states are `completed`, `failed`, and `cancelled`.

Event history accepts `order=asc|desc`, `cursor` (an `event_id` in the filtered order), `event` or `type`, `objective_id`, `after`, and `before`. A cursor from a different filter is unknown. Duplicate `event_id` values collapse to the first line. `sequence` is the index in that deduped log.

Pause is legal only from `running`. Resume is legal only from `paused`. The handler calls `ExecutionService` and the service appends `execution.paused` or `execution.resumed` with actor `web`. An illegal transition is HTTP 409 and writes no event. An unknown id is 404. An id that could escape the store is 400.

The web server still binds to localhost. That is the access boundary. The handler does not take a caller-supplied session root.

## Live updates

`GET /v3/executions/{id}/stream` is a server-sent event stream.

- `projection` is the current detail document plus `cursor_found`.
- `execution.event` is one durable event. The SSE `id` is `event_id`.
- A comment line keeps the connection open.

Opening the stream without `cursor` starts at the current tail and does not replay history. The events route is the history. Pass `cursor` or the `Last-Event-ID` header to resume after that event. An unknown cursor does not dump the log; the projection sets `cursor_found` to false and the stream continues from the tail.

The browser reconnects with `Last-Event-ID`. The page ignores an `event_id` it has already shown. After repeated stream errors it polls the detail and event routes every 5 seconds. The overview polls the collection every 5 seconds. The event log is durable whether or not a browser is connected.
