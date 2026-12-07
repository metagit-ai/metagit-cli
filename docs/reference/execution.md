---
title: Execution
---

<!-- modality:execution_framework -->

# Execution

`metagit execution` stores a durable execution beside the manifest and reads or updates it through `ExecutionService`. A new execution is `draft`. This command does not launch a runtime.

`metagit run` is the routing ledger. It opens and closes routing records. Use `metagit run` for that ledger.

## Commands

Every command accepts `--definition` (default `.metagit.yml`) and `--json`.

```bash
metagit execution create --name NAME --goal GOAL --profile PROFILE --repository REPO --workdir PATH
metagit execution list
metagit execution show --id ID
metagit execution status --id ID
metagit execution events --id ID
metagit execution pause --id ID
metagit execution resume --id ID
```

`status` prints the execution id, state, profile, and verified progress. `status` and `events` only read the record. `pause` succeeds only from `running`. `resume` succeeds only from `paused` and moves that execution to `running`. This group cannot move an execution to `completed`.

Records are written under `.metagit/executions/` at the manifest root.

The web observatory reads those same records. Open `metagit web serve` and go to `/executions`. Pause and resume on that page call this service. See [execution-observatory.md](execution-observatory.md).
