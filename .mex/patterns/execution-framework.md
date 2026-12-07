---
name: execution-framework
description: Phase 1 execution aggregate in metagit.core.execution. Use before adding an agent runtime, nightshift worker, or a Hermes import to core.
triggers:
  - "execution framework"
  - "nightshift"
  - "metagit execution"
edges:
  - target: ../context/architecture.md
    condition: when placing a new package under src/metagit/core
  - target: task-graph-intent.md
    condition: when linking an execution to a task DAG
  - target: agent-coordination-acl.md
    condition: when creating git branches for an execution
  - target: aos-composition.md
    condition: when tempted to launch work from aos next
  - target: modality-feature-registry.md
    condition: when the execution CLI becomes user-visible
last_updated: 2026-12-07
---

# Execution framework

## Context

Read [docs/superpowers/specs/2026-12-06-execution-framework-assessment.md](../../docs/superpowers/specs/2026-12-06-execution-framework-assessment.md) and [docs/superpowers/plans/2026-12-06-execution-framework-phase1.md](../../docs/superpowers/plans/2026-12-06-execution-framework-phase1.md) before editing. `metagit.core.execution` is in tree. Phase 1 stores the aggregate, appends `events.jsonl`, and exposes inspect/pause/resume on `metagit execution`. There is still no agent runtime. This pattern records the boundaries so a later phase does not fork objectives, the task graph, or AOS.

## Steps

1. Confirm the work is an accepted phase from that spec, or the observatory in [docs/reference/execution-observatory.md](../../docs/reference/execution-observatory.md). Phase 1 is models, transitions, JSONL, manifest rebuild, and inspect/pause/resume CLI. The observatory only reads that store and calls pause or resume.
2. Put execution logic in `src/metagit/core/execution/`. Keep Click handlers in `src/metagit/cli/commands/execution.py`. Keep HTTP in `src/metagit/core/web/execution_handler.py`. Do not write `events.jsonl` from the web handler.
3. Register the group as `execution`. Leave `metagit run` as the routing ledger.
4. Return `ValueError` or `Exception` from services. Do not let a worker result set `passed` or `completed`.
5. Store state under the session root `.metagit/executions/<id>/`. That directory is gitignored.
6. When the CLI is user-visible, register modality `execution_framework` in the same change.

## Gotchas

- `BranchService` only allows `agent/` unless the operator widens `coordination.allowed_branch_prefixes`. Stacked objective branches do not go through `allocate` by default.
- `AosService` is a façade. Do not import a runtime from it.
- `WorkspaceEventService` is a projection, not the audit log. Replay `events.jsonl`.
- Hermes is an install target in this repo, not a task API. Core execution code must not import a Hermes adapter.
- The observatory must not invent reported progress, evidence, or Git lineage. Return null or `available: false` with the reason from `projection.py`.
- `runtime` in the web API is the stored `profile`.
- `.cursorrules` says 2-space indent. The tree uses 4 spaces. Match the tree.
- GitNexus for this repo was stale at assessment time (index `a6ce61cd`, 2026-09-07). Refresh it before impact-analysis on new symbols.

## Verify

- [ ] `ExecutionService` does not import `metagit.core.aos` or a Hermes module.
- [ ] `ObjectiveStatus` in `metagit.core.context.models` is unchanged.
- [ ] Illegal transitions write no event.
- [ ] `rebuild` reproduces the manifest after a truncated final JSONL line.
- [ ] CLI tests use `CliRunner` and an isolated `.metagit.yml`, as in `tests/cli/commands/test_task_cli.py`.

## Debug

- Manifest says `completed` but events do not: trust events and run `rebuild`.
- Branch create refused: check the allow-list before blaming Git.
- `metagit run` shows nothing about an execution: that command is the ledger. Use `metagit execution`.

## Update Scaffold

- [x] Update `.mex/ROUTER.md` when a phase actually ships.
- [x] Update `.mex/context/architecture.md` when the package exists.
- [x] Keep this pattern's phase boundary in sync with the spec.
