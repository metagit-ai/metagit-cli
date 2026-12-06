# Execution Framework Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create, transition, persist, rebuild, and inspect a durable metagit execution with no Git writes and no agent runtime.

**Architecture:** New package `metagit.core.execution` owns pydantic models, explicit transition tables, a flocked JSONL event log, and an atomic manifest projection. `ExecutionService` is the only writer. The CLI group is `execution`. Workspace objectives, the task graph, AOS, and `metagit run` stay unchanged.

**Tech Stack:** Python 3.12, Pydantic v2, Click, pytest, existing `AclEventStore` flock pattern, `resolve_acl_roots`.

## Global Constraints

- Schema version string is exactly `1.0.0` on every manifest and every event.
- Python indent is 4 spaces. New modules start with `#!/usr/bin/env python`.
- Services return `Result | Exception`. Illegal transitions return `ValueError` and write no event.
- `original_goal` has no setter and no update method.
- `ExecutionService` does not import `metagit.core.aos`, Hermes, or GitPython.
- Do not change `ObjectiveStatus` in `metagit.core.context.models`.
- Do not change `BranchService` or the default `agent/` prefix.
- Do not add a dependency.
- Identifier shape is `{prefix}-{YYYYMMDD}-{seq:03d}`. Profile `nightshift` uses prefix `NS`. Every other profile uses `EX`.
- `validating → passed` requires `validation_satisfied=True`. `finalizing → completed` requires `acceptance_satisfied=True`.
- Verified progress counts only objectives in state `passed`. Estimated progress is a separate field.
- Worker state never writes objective state.
- Storage is `{session_root}/.metagit/executions/<execution-id>/`.
- CLI group name is `execution`. `metagit run` stays the routing ledger.
- Inspection commands do not call a model or the network.
- On this machine, run pytest with `TMPDIR=/tmp` because the home directory is ecryptfs and drops nanosecond mtimes. Use `/home/zloeber/.local/share/mise/installs/uv/0.12.5/uv-x86_64-unknown-linux-musl/uv run pytest` when the `uv` shim fails.
- Commit only the files for the current task, on branch `feat/execution-framework-phase1`. Do not push. Do not commit `.env` or `.claude/`.

---

### Task 1: Models and transition tables

**Files:**
- Create: `src/metagit/core/execution/__init__.py`
- Create: `src/metagit/core/execution/models.py`
- Create: `src/metagit/core/execution/transitions.py`
- Create: `tests/core/execution/test_transitions.py`

**Interfaces:**
- Consumes: nothing
- Produces:
  - `SCHEMA_VERSION = "1.0.0"`
  - `ExecutionState`, `ObjectiveState`, `WorkerState` literals
  - `Execution`, `ExecutionObjective`, `ExecutionEvent`, `ProgressSnapshot`
  - `transition_execution(current, target, *, acceptance_satisfied: bool = False) -> ExecutionState | ValueError`
  - `transition_objective(current, target, *, dependencies_satisfied: bool, validation_satisfied: bool) -> ObjectiveState | ValueError`
  - `transition_worker(current, target) -> WorkerState | ValueError`
  - `verified_progress(objectives: list[ExecutionObjective]) -> ProgressSnapshot`

Execution transitions:

| From | Allowed |
|---|---|
| draft | initializing, cancelled |
| initializing | planning, failed, cancelled |
| planning | ready, failed, cancelled |
| ready | running, paused, cancelled |
| running | awaiting_approval, blocked, paused, validating, failed, cancelled |
| awaiting_approval | running, planning, paused, cancelled, failed |
| blocked | planning, ready, running, cancelled, failed |
| paused | running, cancelled |
| validating | finalizing, running, failed, blocked |
| finalizing | completed, failed, awaiting_approval |
| failed | planning, ready, cancelled |
| completed | none |
| cancelled | none |

`finalizing → completed` is rejected unless `acceptance_satisfied` is True.

Objective transitions:

| From | Allowed |
|---|---|
| pending | ready, skipped, superseded, blocked |
| ready | running, skipped, superseded, blocked |
| running | handoff_pending, validating, failed, blocked |
| handoff_pending | validating, running, failed |
| validating | passed, failed, blocked |
| passed | superseded |
| failed | ready, skipped, superseded, blocked |
| blocked | pending, ready, skipped |
| skipped | none |
| superseded | none |

`pending → ready` and `blocked → ready` are rejected unless `dependencies_satisfied` is True. `validating → passed` is rejected unless `validation_satisfied` is True.

Worker transitions:

| From | Allowed |
|---|---|
| not_started | starting |
| starting | active, failed, terminated |
| active | checkpointing, interrupted, completed, failed, cancellation_requested |
| checkpointing | active, interrupted, failed |
| interrupted | starting, failed, terminated |
| cancellation_requested | terminated, failed |
| completed | none |
| failed | starting |
| terminated | none |
| unknown | starting, terminated, failed |

`Execution` fields: `schema_version`, `execution_id`, `name`, `original_goal`, `repository`, `workdir`, `profile`, `state`, `plan_revision` (int, default 0), `active_objective_id` (optional), `created_at`, `updated_at`. No method may replace `original_goal`.

`ExecutionObjective` fields: `objective_id`, `execution_id`, `title`, `outcome`, `acceptance` (list of str), `depends_on` (list of str), `sequence` (int), `state`, `weight` (int, default 1), `created_at`, `updated_at`.

`ExecutionEvent` fields: `schema_version`, `event_id`, `execution_id`, `event`, `timestamp`, `actor`, `objective_id` (optional), `from_state` (optional), `to_state` (optional), `payload` (dict), `causation_id` (optional). `event` is a non-empty string. Reject a payload key that contains `token`, `secret`, `password`, or `api_key`, case-insensitive.

`verified_progress`: `verified_weight` is the sum of `weight` for state `passed`. `estimated_weight` adds half the weight of states `running`, `handoff_pending`, and `validating` and is not included in `verified_weight`. `verified_progress` and `estimated_progress` are floats in 0..1. Empty input yields zeros. `objectives_passed` counts `passed`. `objectives_remaining` counts every state other than `passed`, `skipped`, and `superseded`. `acceptance_verified` counts acceptance strings on `passed` objectives. `acceptance_total` counts every acceptance string.

- [ ] **Step 1: Write the failing tests** in `tests/core/execution/test_transitions.py` for the rejected and allowed cases above, plus progress math: one passed objective of weight 2 and one running objective of weight 2 yields `verified_progress == 0.5` and `estimated_progress == 0.75`.

- [ ] **Step 2: Run the tests and confirm they fail** because the modules do not exist.

```bash
TMPDIR=/tmp /home/zloeber/.local/share/mise/installs/uv/0.12.5/uv-x86_64-unknown-linux-musl/uv run pytest tests/core/execution/test_transitions.py -q
```

- [ ] **Step 3: Implement the models and tables** so those tests pass. `__init__.py` exports the public names above.

- [ ] **Step 4: Re-run the same pytest command and confirm it passes.**

- [ ] **Step 5: Commit** only the four files for this task.

```bash
git add src/metagit/core/execution/__init__.py src/metagit/core/execution/models.py src/metagit/core/execution/transitions.py tests/core/execution/test_transitions.py
git commit -m "$(cat <<'EOF'
feat: add execution state machines

EOF
)"
```

### Task 2: Event log and manifest store

**Files:**
- Create: `src/metagit/core/execution/paths.py`
- Create: `src/metagit/core/execution/events.py`
- Create: `src/metagit/core/execution/store.py`
- Create: `tests/core/execution/test_events_recovery.py`

**Interfaces:**
- Consumes: `Execution`, `ExecutionEvent`, `SCHEMA_VERSION` from Task 1
- Produces:
  - `executions_root(session_root) -> Path`
  - `execution_dir(session_root, execution_id) -> Path`
  - `manifest_file(session_root, execution_id) -> Path`
  - `events_file(session_root, execution_id) -> Path`
  - `objective_file(session_root, execution_id, objective_id) -> Path`
  - `sequence_file(session_root) -> Path`
  - `ExecutionEventStore.append(event) -> ExecutionEvent | Exception`
  - `ExecutionEventStore.list_events() -> list[ExecutionEvent] | Exception`
  - `ExecutionEventStore.quarantine() -> list[str]`
  - `ManifestStore.save(execution) -> None | Exception`
  - `ManifestStore.load() -> Execution | None | Exception`

Paths resolve with `resolve_session_root` from `metagit.core.workspace.root_resolver`. Layout:

```text
.metagit/executions/.sequence.json
.metagit/executions/<execution-id>/manifest.json
.metagit/executions/<execution-id>/events.jsonl
.metagit/executions/<execution-id>/objectives/<objective-id>.json
```

`append` flock-locks the JSONL the same way as `AclEventStore`. It rejects a duplicate `event_id` by returning the existing event and not writing a second line. It rejects an event whose `schema_version` is not `1.0.0`. A final line that is not valid JSON is moved to `events.corrupt` on `list_events` and omitted from the returned list. Earlier valid lines remain. `save` writes a temp file in the same directory, fsyncs, and renames over `manifest.json`. `load` returns None when the manifest is absent.

- [ ] **Step 1: Write failing tests** for append, duplicate event id, bad schema version, truncated last line, and atomic load after save.

- [ ] **Step 2: Run the new test file and confirm failure.**

- [ ] **Step 3: Implement paths, event store, and manifest store.**

- [ ] **Step 4: Re-run the test file and confirm it passes.**

- [ ] **Step 5: Commit** only this task's files.

```bash
git commit -m "$(cat <<'EOF'
feat: persist execution events and manifest

EOF
)"
```

### Task 3: ExecutionService

**Files:**
- Create: `src/metagit/core/execution/service.py`
- Create: `tests/core/execution/test_service.py`
- Modify: `src/metagit/core/execution/__init__.py` to export `ExecutionService`

**Interfaces:**
- Consumes: Tasks 1 and 2
- Produces:

```python
class ExecutionService:
    def create(self, *, name: str, goal: str, profile: str, repository: str, workdir: str, actor: str = "user") -> Execution | Exception: ...
    def add_objective(self, execution_id: str, *, title: str, outcome: str, acceptance: list[str], depends_on: list[str] | None = None, objective_id: str | None = None, actor: str = "user") -> ExecutionObjective | Exception: ...
    def transition(self, execution_id: str, target: str, *, actor: str, acceptance_satisfied: bool = False) -> Execution | Exception: ...
    def transition_objective(self, execution_id: str, objective_id: str, target: str, *, actor: str, validation_satisfied: bool = False) -> ExecutionObjective | Exception: ...
    def pause(self, execution_id: str, *, actor: str) -> Execution | Exception: ...
    def resume(self, execution_id: str, *, actor: str) -> Execution | Exception: ...
    def show(self, execution_id: str) -> Execution | Exception: ...
    def list_executions(self) -> list[Execution] | Exception: ...
    def list_objectives(self, execution_id: str) -> list[ExecutionObjective] | Exception: ...
    def events(self, execution_id: str) -> list[ExecutionEvent] | Exception: ...
    def rebuild(self, execution_id: str) -> Execution | Exception: ...
    def progress(self, execution_id: str) -> ProgressSnapshot | Exception: ...
```

`create` allocates the id, writes state `draft`, saves the manifest, and appends `execution.created`. It does not import a runtime. `add_objective` assigns `sequence` from the current count starting at 1, default objective id `obj-{sequence:03d}`, state `pending`, and appends `objective.created`. An objective enters `ready` only through `transition_objective` when every dependency is `passed` or `skipped`. `pause` is `running → paused` and appends `execution.paused`. `resume` is `paused → running` and appends `execution.resumed`. Other execution transitions append `execution.initialized`, `execution.plan.created` (entering `ready`), `execution.started` (entering `running` from `ready`), `execution.blocked`, `execution.completed`, `execution.failed`, or `execution.cancelled` when that is the target. Entering `planning`, `awaiting_approval`, `validating`, or `finalizing` appends `execution.state.changed` with `from_state` and `to_state`. A rejected transition appends nothing and leaves the manifest unchanged. `rebuild` replays valid events from `draft`, ignores a duplicate `event_id`, and replaces a manifest that was edited ahead of the log. `show` and `events` only read files.

- [ ] **Step 1: Write failing service tests** covering create, illegal `draft → completed`, pause/resume, dependency gate, evidence gate into `passed` and `completed`, duplicate event id, truncated JSONL, and a manifest rewritten to `completed` that `rebuild` returns to the event-sourced state.

- [ ] **Step 2: Run the test file and confirm failure.**

- [ ] **Step 3: Implement `ExecutionService`.**

- [ ] **Step 4: Re-run the test file and confirm it passes.**

- [ ] **Step 5: Commit** only this task's files.

```bash
git commit -m "$(cat <<'EOF'
feat: add the execution service

EOF
)"
```

### Task 4: CLI, docs, and modality

**Files:**
- Create: `src/metagit/cli/commands/execution.py`
- Create: `tests/cli/commands/test_execution_cli.py`
- Create: `docs/reference/execution.md`
- Modify: `src/metagit/cli/main.py`
- Modify: `scripts/modality-parity.yml`
- Modify: `docs/reference/modality-feature-registry.md` via `task generate:modality-registry`
- Modify: `CHANGELOG.md` under `## Unreleased`

**Interfaces:**
- Consumes: `ExecutionService` from Task 3 and `resolve_acl_roots` / `raise_if_error` / `emit_json` from `metagit.cli.commands.acl_common`
- Produces: Click group `execution` with `create`, `list`, `show`, `status`, `events`, `pause`, `resume`

Each command accepts `--definition` (default `.metagit.yml`) and `--json`. `create` requires `--name`, `--goal`, `--profile`, `--repository`, and `--workdir`. `show`, `status`, `events`, `pause`, and `resume` require `--id`. Human `status` prints the id, state, profile, and verified progress. `status` and `events` only read the service. Errors from `Exception` results become `click.ClickException`. Tests use `CliRunner` and a minimal `.metagit.yml`, matching `tests/cli/commands/test_task_cli.py`.

Modality id is `execution_framework`. Surfaces are `cli` and `documentation` only. CLI markers: `src/metagit/cli/commands/execution.py` contains `@execution_group.command("create")`, and `src/metagit/cli/main.py` contains `execution_group`. Documentation marker: `docs/reference/execution.md` contains `modality:execution_framework`. Set `reference_doc: docs/reference/execution.md` and `service: metagit.core.execution.service.ExecutionService`. The reference doc states that `metagit run` is the routing ledger and that this command does not launch a runtime. Changelog bullet goes under `## Unreleased` / `### Added`.

- [ ] **Step 1: Write a failing CLI test** that creates an execution with `--json`, shows it, rejects a jump to completed, pauses and resumes, and reads events.

- [ ] **Step 2: Run that test and confirm failure.**

- [ ] **Step 3: Implement the command, register it, write the doc, register the modality, regenerate the registry, and add the changelog line.**

- [ ] **Step 4: Re-run the CLI test and `TMPDIR=/tmp` `task qa:prepush` from the repo root. Confirm both pass.**

- [ ] **Step 5: Commit** this task's files.

```bash
git commit -m "$(cat <<'EOF'
feat: add the execution CLI

EOF
)"
```
