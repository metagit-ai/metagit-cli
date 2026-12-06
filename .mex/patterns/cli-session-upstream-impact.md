---
name: cli-session-upstream-impact
description: CLI forms of session update, workspace state snapshot, repo impact, and upstream scan.
triggers:
  - "metagit session update"
  - "workspace state snapshot"
  - "metagit repo impact"
  - "metagit upstream scan"
edges:
  - target: patterns/add-cli-command.md
    condition: when adding another thin CLI adapter over an existing service
  - target: patterns/mcp-project-context.md
    condition: when the session store or snapshot file layout changes
last_updated: 2026-12-05
---

# CLI session, snapshot, impact, and upstream scan

## Context

Issue #108. These four names were MCP tools (and skill scripts) without a Click command. The services stay in `metagit.core.mcp.services`. The CLI only loads a manifest and prints the service result.

## Commands

| CLI | Service |
|-----|---------|
| `metagit session update` and `metagit context session update` | `ProjectContextService.update_session` |
| `metagit workspace state snapshot` / `restore` | `WorkspaceSnapshotService.create` / `restore` |
| `metagit repo impact` | `CrossProjectDependencyService.map_dependencies` |
| `metagit upstream scan` | `UpstreamHintService.rank` plus `WorkspaceSearchService.search` |

## Roots

Session files and snapshots are written under the manifest directory (`.metagit/sessions`, `.metagit/snapshots`). Repository paths are resolved from the sync root (`workspace.path`, default `./.metagit`). Pass `storage_root` / `session_root` when those directories differ. MCP callers that pass one root keep the old behavior.

## Verify

- [ ] `uv run pytest tests/cli/commands/test_issue_108_commands.py tests/core/mcp/services/test_workspace_snapshot.py -q`
- [ ] `metagit session --help`, `metagit workspace state --help`, `metagit repo impact --help`, and `metagit upstream scan --help` exit 0
