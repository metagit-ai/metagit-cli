---
title: Execution framework assessment
status: proposed
last_updated: 2026-12-06
---

# Execution framework — architecture assessment

Assessment of the Nightshift / Hermes / language-migration specification against metagit-cli at `52a8683` (2026-12-06). This is the Phase 0 deliverable. It does not implement the framework.

GitNexus index for this repo was last built on 2026-09-07 at `a6ce61cd`. It is stale relative to HEAD. This assessment is from the current source tree.

## 1. Repository architecture

Metagit is a local-first Python CLI. Click commands in `src/metagit/cli/commands/` stay thin. Behavior lives in `src/metagit/core/<component>/` as Pydantic models plus services that return `Result | Exception`. Durable state is files under the session root (the directory that holds `.metagit.yml`), almost always inside gitignored `.metagit/`. There is no application database. Optional `DocumentStore` backends exist for shared objectives and events; they are not required to run the CLI.

The coordination stack that this specification resembles is already shipped, as separate packages:

| Package | Role today |
|---|---|
| `metagit.core.context` | Workspace objectives, approvals, handoffs, context packs, context compiler |
| `metagit.core.taskgraph` | DAG of task nodes, intents, ready-set, JSONL events |
| `metagit.core.scheduler` | Scores ready task nodes. Does not launch workers |
| `metagit.core.aos` | Read-only composition of the above (`status`, `doctor`, `next`) |
| `metagit.core.coordination` | `agent/*` branch allocation, leases, worktrees, claims, `acl.jsonl` |
| `metagit.core.merge` | Merge queue and validation commands |
| `metagit.core.routing` | Run ledger (`metagit run`) for routing evidence |
| `metagit.core.campaign` | Committed cross-repo campaign YAML |
| `metagit.core.web` | Localhost SPA and `/v3/ops/*` |

`AosService` is a façade. It does not own a worker, a Git lineage, or an agent harness. Putting an execution engine inside it would break that boundary. RFC-0013 said new engines are not part of AOS.

`metagit run` is already taken. It opens and closes routing-ledger records. The execution CLI must be a new group, `metagit execution`.

## 2. Existing capability mapping

| Specification concern | What exists | What to do |
|---|---|---|
| High-level goal | `TaskIntent.goal` on a task graph; campaign YAML; workspace `Objective.title` | New immutable `original_goal` on an execution. Do not reuse task-graph status as the execution lifecycle |
| Objective unit | `Objective` with statuses `pending`, `in_progress`, `done`, `cancelled` in `.metagit/sessions/objectives.json` | Keep it. Add `ExecutionObjective` with the spec's lifecycle and a `workspace_objective_id` link |
| Dependencies | `TaskNode.depends_on`, cycle detection, ready-set | Reference a task graph when a DAG is wanted. Do not copy `TaskGraphService` |
| Handoffs | `HandoffItem` with claim, heartbeat, free-form `payload` | New execution handoff file. Optionally mirror a workspace handoff whose payload points at that file |
| Approvals | `ApprovalService` (`.metagit/approvals/pending.json`) | Reuse. Action names such as `execution.plan.revise` and `execution.finalize` |
| Append-only events | `AclEventStore`, `TaskGraphEventStore`, `ScheduleEventStore`, `MergeEventStore` (flocked JSONL) | Same write pattern, new per-execution `events.jsonl` and a versioned schema |
| Workspace event feed | `WorkspaceEventService` projects current documents. It is not an audit log | Later, emit a summary row. Do not store execution history only there |
| Git branches | `BranchService.allocate` creates `agent/{task_id}` from a base commit. Default allow-list is `agent/` | New lineage module for stacked objective branches. Do not change the ACL default |
| Scheduling | `SchedulerService` ranks ready nodes and can skip on merge pressure | New serial policy (`max_inference_workers=1`) beside it. Do not pretend scoring is a worker cap |
| Context packages | `ContextCompiler.compile` writes a budgeted artifact | Call it. Adapters may reformat the artifact. They do not rebuild it |
| Worker evidence | Run ledger steps (`aos_next`, `task`, `mutation`, …) with explicit close outcomes | Reference `run_id` when a routing block exists. Worker text stays an assertion |
| Human CLI | Click groups, `--json`, `CliRunner` tests, `resolve_acl_roots` | New `execution` group using that helper |
| Dashboard | `metagit web serve`, SPA routes `/workspace`, `/agents`, `/terrain`, `/config/*` | Later page and `/v3` routes that call the execution service. The web process is not the engine |
| Hermes | Skill and MCP install target (`HERMES_HOME`). No task-lifecycle API in this repo | Adapter process in a runtime module. Core must not import it |
| Language detection | `metagit.core.detect` | Reuse for migration reconnaissance. No parity harness exists |
| Notifications | None as a provider interface | Local event output first. No new channel in the first slice |
| Shared state | `DocumentStore` (`local`, `http`, `memory`, `dynamodb`, `mongodb`) | Local files first. A store adapter is optional and later |

## 3. Gap analysis

Missing primitives:

1. An execution aggregate: id, immutable goal, profile, repository, state, plan revision, lineage, approvals outstanding, last event.
2. Execution, objective, and worker state machines with an explicit reject path.
3. A per-execution event schema (`schema_version`, actor, causation) and manifest rebuild from that log.
4. Serial Git branch stacking and ancestry checks. ACL branches are isolated agent branches, not a cumulative chain.
5. A versioned runtime `Protocol` plus a scripted executor. Nothing in core launches an agent today.
6. Nightshift resource policy as data (one inference worker, handoff at objective boundaries).
7. Plan revision records that keep the original goal immutable and classify discoveries.
8. Behavioral parity for language migration.
9. An execution dashboard. The SPA has no execution route.

Already satisfied without new machinery:

- Local-first persistence, process restart, no hosted database.
- Deterministic services owning transitions (the coordination packages already do this).
- Approval queue, context budgets, GitPython branch creation, validation command records on the merge orchestrator.
- CLI JSON and nonzero Click exceptions.
- A web client that can die without taking the CLI down, because they are separate processes.

## 4. Proposed architecture

New package `src/metagit/core/execution/`. It owns the execution model, transitions, event log, manifest projection, progress math, and (in later phases) Git lineage and the runtime protocol.

It does not own workspace objectives, task-graph ready-sets, ACL leases, the run ledger, or the web server.

```text
CLI / web / future MCP
        |
        v
ExecutionService  ---- events.jsonl (audit)
        |          \-- manifest.json (projection)
        |
        +-- references --> ObjectiveService, ApprovalService,
        |                   TaskGraphService, ContextCompiler
        +-- later -------> GitLineage (GitPython)
        +-- later -------> RuntimeRegistry
                              scripted  (in core registry)
                              hermes    (adapter module, not imported by the service)
```

Control plane: pause, resume, and stop are validated transitions written to the execution log. A long-running engine, when one exists, polls durable state. The dashboard writes the same transitions through the service. Closing the browser does not signal the worker. The worker is never started inside `metagit web serve`.

Profiles are data, not engines. `nightshift` sets scheduling defaults. `migration` adds baseline, parity, and readiness requirements. `nightshift + migration` is one execution with two profile records, one service.

Identifiers: `{prefix}-{YYYYMMDD}-{seq:03d}`. Profile `nightshift` uses prefix `NS`. Any other profile uses `EX` unless it declares a prefix. Sequence state lives in `.metagit/executions/.sequence.json` and is locked the same way JSONL appends are locked.

Storage, under the session root (gitignored `.metagit/`, same as tasks and ACL):

```text
.metagit/executions/<execution-id>/
  manifest.json
  events.jsonl
  objectives/<objective-id>.json
```

`PLAN.md` and `STATUS.md` are rendered later from the manifest. The manifest wins if they disagree. A file named `EXECUTION_REPORT.md` is written onto the final objective branch only at finalize, because `.metagit/` is gitignored and cannot be the PR's copy of the evidence.

Workspace `Objective` statuses stay `pending | in_progress | done | cancelled`. Execution objectives use the spec's states. A later phase may mirror `passed` to workspace `done`. Phase 1 does not write workspace objectives.

Branch names for stacked work are `nightshift/<execution-id>/<objective-id>-<slug>` only when the profile is nightshift; otherwise `<profile>/<execution-id>/<objective-id>-<slug>`. These names are not passed through `BranchService.allocate` unless the operator has added that prefix to `coordination.allowed_branch_prefixes`. The default allow-list remains `agent/`.

Runtime contract (phase 3, not phase 1):

```python
class AgentRuntime(Protocol):
  def capabilities(self) -> RuntimeCapabilities: ...
  def start_task(self, request: TaskRequest) -> TaskHandle | Exception: ...
  def resume_task(self, handle: TaskHandle, request: TaskRequest) -> TaskHandle | Exception: ...
  def get_status(self, handle: TaskHandle) -> TaskStatus | Exception: ...
  def checkpoint(self, handle: TaskHandle) -> CheckpointResult | Exception: ...
  def cancel_task(self, handle: TaskHandle) -> CancelResult | Exception: ...
  def collect_result(self, handle: TaskHandle) -> TaskResult | Exception: ...
  def close_task(self, handle: TaskHandle) -> None | Exception: ...
```

Unsupported operations return a typed `UnsupportedCapability` error. They are not simulated.

Completion rule: `finalizing → completed` is rejected unless the service is given `acceptance_satisfied=True` from recorded validation evidence. A worker result cannot set that flag.

### Execution transitions

| From | Allowed |
|---|---|
| `draft` | `initializing`, `cancelled` |
| `initializing` | `planning`, `failed`, `cancelled` |
| `planning` | `ready`, `failed`, `cancelled` |
| `ready` | `running`, `paused`, `cancelled` |
| `running` | `awaiting_approval`, `blocked`, `paused`, `validating`, `failed`, `cancelled` |
| `awaiting_approval` | `running`, `planning`, `paused`, `cancelled`, `failed` |
| `blocked` | `planning`, `ready`, `running`, `cancelled`, `failed` |
| `paused` | `running`, `cancelled` |
| `validating` | `finalizing`, `running`, `failed`, `blocked` |
| `finalizing` | `completed`, `failed`, `awaiting_approval` |
| `failed` | `planning`, `ready`, `cancelled` |
| `completed`, `cancelled` | none |

`completed` is only reachable from `finalizing`, and only with acceptance evidence.

### Execution-objective transitions

| From | Allowed |
|---|---|
| `pending` | `ready`, `skipped`, `superseded`, `blocked` |
| `ready` | `running`, `skipped`, `superseded`, `blocked` |
| `running` | `handoff_pending`, `validating`, `failed`, `blocked` |
| `handoff_pending` | `validating`, `running`, `failed` |
| `validating` | `passed`, `failed`, `blocked` |
| `passed` | `superseded` |
| `failed` | `ready`, `skipped`, `superseded`, `blocked` |
| `blocked` | `pending`, `ready`, `skipped` |
| `skipped`, `superseded` | none |

`pending → ready` requires every dependency in `passed` or `skipped`. `validating → passed` requires recorded validation evidence, not a worker summary.

Worker states (`not_started`, `starting`, `active`, `checkpointing`, `interrupted`, `completed`, `failed`, `cancellation_requested`, `terminated`, `unknown`) live on the worker record. They never write the objective state.

## 5. Phased plan

Each phase is a separate implementation plan with its own tests. Do not start phase N+1 inside the phase N change.

| Phase | Outcome | Starts only when |
|---|---|---|
| 1 | Create, transition, persist, rebuild, and inspect an execution. No Git writes, no runtime, no LLM | This assessment is accepted |
| 2 | Serial branch stack on a temporary repository. Base ref unchanged. Bad ancestry blocks finalize | Phase 1 transitions exist |
| 3 | `AgentRuntime` plus a scripted executor. Unsupported capabilities are explicit | Phase 1 records can store a task handle |
| 4 | One objective runs, validates, hands off. The next objective's parent is the previous branch. Inference cap is 1 | Phases 2 and 3 |
| 5 | Hermes adapter and nightshift plan revisions. Original goal stays immutable. Out-of-scope work needs `ApprovalService` | Phase 4 |
| 6 | Pause, resume, report, diff, branches, parity placeholders on the CLI. Inspection commands do not call a model | Phase 1, plus 2 for diff |
| 7 | SPA page and HTTP routes over the same service | Event and manifest contracts stable (end of phase 1, UI after phase 6 reads) |
| 8 | Migration profile: baseline, parity matrix, readiness gate. Compile success is not completion | Phases 1 and 4 validation records |

Phase 6 inspection that does not need Git (`status`, `show`, `events`) ships in phase 1. Pause and resume are state transitions and ship in phase 1. `start` waits until a runtime exists.

### Smallest slice (phase 1)

A user can create an execution, add ordered objectives, reject illegal transitions, kill the process, and reload a manifest that matches the event log. Commands: `create`, `show`, `list`, `status`, `events`, `pause`, `resume`. `status` and `events` only read files.

## 6. File-level change plan

### Phase 1 — create

- `src/metagit/core/execution/__init__.py` — export models and `ExecutionService` only.
- `src/metagit/core/execution/models.py` — `Execution`, `ExecutionObjective`, `ExecutionManifest`, `ExecutionEvent`, `ProgressSnapshot`, `PlanRevision`. Schema version `1.0.0`.
- `src/metagit/core/execution/transitions.py` — `transition_execution`, `transition_objective`. Return `ValueError` for illegal edges and unmet prerequisites.
- `src/metagit/core/execution/paths.py` — `executions_root`, `execution_dir`, `manifest_file`, `events_file`, `objective_file`, `sequence_file`. All under `resolve_session_root`.
- `src/metagit/core/execution/events.py` — `ExecutionEventStore.append` / `list_events`, flocked JSONL, unique `event_id`, schema validation before write.
- `src/metagit/core/execution/store.py` — atomic manifest replace (write temp, fsync, rename). Load tolerates a missing manifest.
- `src/metagit/core/execution/progress.py` — `verified_progress`. Passed objectives count as verified weight. In-flight weight is a separate estimated field.
- `src/metagit/core/execution/service.py` — `ExecutionService.create`, `add_objective`, `transition`, `pause`, `resume`, `show`, `list`, `rebuild`. `rebuild` replays events and refuses to mark `completed` without evidence.
- `src/metagit/cli/commands/execution.py` — Click group. Uses `resolve_acl_roots` and `raise_if_error`. `--json` on every command.
- `tests/core/execution/test_transitions.py`
- `tests/core/execution/test_events_recovery.py`
- `tests/core/execution/test_service.py`
- `tests/cli/commands/test_execution_cli.py` — `CliRunner`, isolated filesystem, minimal `.metagit.yml`, same shape as `tests/cli/commands/test_task_cli.py`.

### Phase 1 — modify

- `src/metagit/cli/main.py` — `cli.add_command(execution_group)`.
- `scripts/modality-parity.yml` plus `docs/reference/execution.md` when the command is user-visible. Follow `.mex/patterns/modality-feature-registry.md`. Modality id: `execution_framework`.
- `CHANGELOG.md` `## Unreleased` — one line, `feat:` because the CLI is new.

No `.metagit.yml` schema change. No edit to `ObjectiveStatus`, `BranchService`, or `AosService`.

### Later phases — files, not this change

- Phase 2: `src/metagit/core/execution/git_lineage.py`, `tests/core/execution/test_git_lineage.py` (temporary Git repos).
- Phase 3: `src/metagit/core/execution/runtime.py`, `src/metagit/core/execution/runtimes/scripted.py`, `src/metagit/core/execution/runtimes/registry.py`.
- Phase 4: `src/metagit/core/execution/handoff.py`, `src/metagit/core/execution/scheduler.py`, calls into `metagit.core.context.compiler`.
- Phase 5: `src/metagit/core/execution/runtimes/hermes.py`, `src/metagit/core/execution/profiles/nightshift.py`, `src/metagit/core/execution/planning.py`.
- Phase 6: remaining Click commands in `execution.py` (`diff`, `branches`, `report`, `validate`, `finalize`).
- Phase 7: `web/src/pages/ExecutionPage.tsx`, route in `web/src/App.tsx`, handler methods on the existing web server. Follow `.mex/patterns/metagit-web-api.md`.
- Phase 8: `src/metagit/core/execution/profiles/migration.py`, parity fixtures under `tests/core/execution/fixtures/`.

`ExecutionService` constructor takes optional collaborators (`event_store`, `now_fn`, later `runtime_registry`, `git`). Tests pass fakes. The service module does not import Hermes.

### Phase 1 interfaces

```python
def transition_execution(
    current: ExecutionState,
    target: ExecutionState,
    *,
    acceptance_satisfied: bool = False,
) -> ExecutionState | ValueError: ...

def transition_objective(
    current: ObjectiveState,
    target: ObjectiveState,
    *,
    dependencies_satisfied: bool,
    validation_satisfied: bool,
) -> ObjectiveState | ValueError: ...

class ExecutionService:
    def create(self, *, name: str, goal: str, profile: str, repository: str, workdir: str) -> Execution | Exception: ...
    def add_objective(self, execution_id: str, *, title: str, outcome: str, acceptance: list[str], depends_on: list[str]) -> ExecutionObjective | Exception: ...
    def transition(self, execution_id: str, target: str, *, actor: str, acceptance_satisfied: bool = False) -> Execution | Exception: ...
    def rebuild(self, execution_id: str) -> ExecutionManifest | Exception: ...
```

Indentation in new Python is 4 spaces, matching the tree. The `.cursorrules` 2-space note disagrees with Black/Ruff and with every package under `src/metagit/core/`. Follow the tree.

## 7. Test strategy

Phase 1, in `tests/core/execution/` and `tests/cli/commands/test_execution_cli.py`:

- Create persists `manifest.json` and an `execution.created` event. A new process can `show` the same id.
- Illegal transitions (`draft → completed`, `completed → running`, `validating → passed` without evidence) return `ValueError` and write no event.
- An objective enters `ready` only after dependencies are `passed` or `skipped`.
- Duplicate `event_id` does not apply a second transition.
- A truncated final JSONL line is quarantined, listed as corrupt, and excluded from the replay. Prior events still rebuild the manifest.
- Manifest drift: rewriting `manifest.json` to `completed` without a matching event is reported by `rebuild`, and the projection returns to the event-sourced state.
- `verified_progress` ignores worker claims. Estimated progress is a different field.
- CLI `status` and `events` do not require a network call. Tests assert they succeed with no runtime configured.
- Pause then resume round-trips `running → paused → running` and appends both events.

Later phases add temporary Git repositories (branch chain, dirty tree, base unchanged), a scripted runtime whose stdout is not treated as pass/fail, a serial cap test with two inference requests, and migration fixtures with intentional differences. Dashboard tests belong with the web package and must show that stopping the HTTP server is not an execution transition.

No test may stub `transition` to return `completed` without evidence.

## 8. Risks and backward compatibility

| Risk | Consequence | Adaptation |
|---|---|---|
| Second objective type | Agents update the workspace objective and miss the execution record | Execution objective is the authority for a run. Workspace objective is an optional mirror with a stored id. Document the link in the handoff |
| `metagit run` name clash | Operators will type the ledger command | Group name is `execution`. Help text points at `run` for the ledger |
| `agent/` prefix lock | Stacked branches named `nightshift/...` are refused by `BranchService` | Lineage module creates Git branches itself. ACL allocation stays opt-in |
| `.metagit/` is gitignored | Execution evidence does not travel with the PR | Engine state stays local. Finalize writes the report onto the objective branch |
| Task graph duplication | Two DAGs diverge | Dependencies are either local `depends_on` on the execution objective or a `task_node_id`. Not both as sources of truth. Phase 1 uses `depends_on` only |
| AOS becomes an engine | `aos next` starts launching models | Do not call runtimes from `AosService` |
| Scheduler already "schedules" | A scored task is mistaken for a running worker | Execution scheduler owns the cap. `SchedulerService` stays a ranker |
| Event feed is not append-only | Recovery from `context events` drops history | Per-execution JSONL is the audit log |
| Hermes session ids leak into core | A dead Hermes session looks like a lost execution | Handles store `runtime_id` plus opaque `session_id`. Objective state does not depend on the session |
| Plan revision widens the goal | Nightshift completes its list and misses the request | `original_goal` has no setter. Revisions store `impact_on_goal`. `out_of_scope` requires an approval id |
| Web dashboard owns the loop | Killing the UI kills the job | Engine process watches the log. HTTP only appends control events |
| Modality gate | A new CLI without `scripts/modality-parity.yml` fails `task qa:prepush` | Register `execution_framework` in the same change as the command |
| Stale GitNexus index | Impact analysis from September will miss this design | Re-run `task gitnexus:analyze` before editing symbols in a later phase |
| Secrets in events | Task requests and payloads get logged | Reject keys matching the run-ledger redactor before append. Phase 1 payloads are state names and ids only |

Backward compatible by construction in phase 1:

- Existing CLI commands, MCP tools, and `.metagit.yml` fields stay as they are.
- Workspace objective files are not migrated.
- Default branch prefixes stay `agent/`.
- No new required dependency and no required environment variable.

## Conflicts with the specification, and the smaller adaptation

1. Proposed CLI `metagit execution` is right. `metagit run` cannot be reused.
2. Proposed directory `.metagit/executions/` is right for engine state. Human plan files are generated views. The committed evidence file is produced at finalize, on the branch.
3. "Integrate existing objective-session functionality" means foreign keys and `ContextCompiler`, not new copies of `ObjectiveService`.
4. Hermes is not a library in this repository. The adapter speaks to whatever CLI Hermes actually exposes, and reports missing capabilities. That discovery happens in phase 5, against a real Hermes install, not as a guessed client.
5. The dashboard waits until manifest and event contracts have tests. The SPA already exists; phase 7 adds a page to it.

## Definition of the first implementation change

Accepted phase 1 is done when:

1. `metagit execution create --goal "..." --profile nightshift --name demo --json` writes a durable record.
2. Illegal transitions fail with a Click error and a nonzero status.
3. Events survive a new process, and `rebuild` reproduces the manifest.
4. A truncated event line does not erase earlier history.
5. No Git command runs, and no runtime module is imported by `ExecutionService`.
