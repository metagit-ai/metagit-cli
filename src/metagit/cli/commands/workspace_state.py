#!/usr/bin/env python
"""Workspace session snapshots. Metadata only; git trees stay untouched."""

from __future__ import annotations

import click

from metagit.cli.json_output import emit_json
from metagit.core.appconfig import AppConfig
from metagit.core.config.models import MetagitConfig
from metagit.core.mcp.services.workspace_snapshot import WorkspaceSnapshotService
from metagit.core.workspace.root_resolver import resolve_definition_root, resolve_workspace_root


def _roots(ctx: click.Context) -> tuple[MetagitConfig, str, str]:
    local_config: MetagitConfig = ctx.obj["local_config"]
    config_path: str = ctx.obj["config_path"]
    app_config: AppConfig = ctx.obj["config"]
    sync_root = resolve_workspace_root(config_path, app_config.workspace.path)
    session_root = resolve_definition_root(config_path)
    return local_config, sync_root, session_root


@click.group(name="state")
def workspace_state_group() -> None:
    """Save and reload workspace session snapshots."""


@workspace_state_group.command("snapshot")
@click.option("--label", default=None, help="Short label stored on the snapshot")
@click.option("--project", "project_name", default=None, help="Limit the snapshot to one project")
@click.option(
    "--include-all-projects",
    is_flag=True,
    default=False,
    help="Record every project instead of the active one",
)
@click.option("--include-env-state/--no-env-state", default=True, show_default=True)
@click.option("--link-session/--no-link-session", default=True, show_default=True)
@click.option("--json", "as_json", is_flag=True, default=False, help="Print JSON for agents")
@click.pass_context
def workspace_state_snapshot_cmd(
    ctx: click.Context,
    label: str | None,
    project_name: str | None,
    include_all_projects: bool,
    include_env_state: bool,
    link_session: bool,
    as_json: bool,
) -> None:
    """Write a git-state manifest under ``.metagit/snapshots``.

    Records branch and dirty flags. Does not copy repository files.
    CLI form of MCP ``metagit_workspace_state_snapshot``.
    """
    config, sync_root, session_root = _roots(ctx)
    payload = WorkspaceSnapshotService().create(
        config=config,
        workspace_root=sync_root,
        label=label,
        project_name=project_name,
        include_all_projects=include_all_projects,
        include_env_state=include_env_state,
        link_session=link_session,
        storage_root=session_root,
    )
    if as_json:
        emit_json(payload)
        return
    click.echo(f"snapshot {payload.get('snapshot_id')}")
    click.echo(f"repos: {len(payload.get('repos') or [])}")
    if payload.get("label"):
        click.echo(f"label: {payload['label']}")


@workspace_state_group.command("restore")
@click.argument("snapshot_id")
@click.option("--switch-project/--no-switch-project", default=True, show_default=True)
@click.option("--restore-session/--no-restore-session", default=True, show_default=True)
@click.option("--json", "as_json", is_flag=True, default=False, help="Print JSON for agents")
@click.pass_context
def workspace_state_restore_cmd(
    ctx: click.Context,
    snapshot_id: str,
    switch_project: bool,
    restore_session: bool,
    as_json: bool,
) -> None:
    """Reload session metadata from a snapshot. Does not reset git branches.

    CLI form of MCP ``metagit_workspace_state_restore``.
    """
    config, sync_root, session_root = _roots(ctx)
    result = WorkspaceSnapshotService().restore(
        config=config,
        workspace_root=sync_root,
        snapshot_id=snapshot_id,
        switch_project=switch_project,
        restore_session=restore_session,
        storage_root=session_root,
    )
    if as_json:
        emit_json(result)
    elif result.ok:
        click.echo(f"restored {snapshot_id}")
        for note in result.notes:
            click.echo(note)
    else:
        click.echo(f"Error: {result.error}", err=True)
    if not result.ok:
        raise SystemExit(1)
