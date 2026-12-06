#!/usr/bin/env python
"""Persist per-project session notes from the CLI."""

from __future__ import annotations

from pathlib import Path

import click

from metagit.cli.json_output import emit_json
from metagit.core.appconfig import AppConfig
from metagit.core.config.manager import MetagitConfigManager
from metagit.core.config.models import MetagitConfig
from metagit.core.mcp.services.project_context import ProjectContextService
from metagit.core.workspace.root_resolver import resolve_definition_root, resolve_sync_root


def load_manifest_roots(
    ctx: click.Context,
    definition_path: str,
) -> tuple[MetagitConfig, str, str]:
    """Return the manifest, sync root, and session root for a definition file."""
    app_config: AppConfig = ctx.obj["config"]
    manager = MetagitConfigManager(definition_path)
    loaded = manager.load_config()
    if isinstance(loaded, Exception):
        raise click.ClickException(str(loaded))
    definition_root = resolve_definition_root(definition_path)
    sync_root = resolve_sync_root(definition_root, app_config.workspace.path)
    return loaded, sync_root, definition_root


def _env_overrides(pairs: tuple[str, ...]) -> dict[str, str] | None:
    if not pairs:
        return None
    parsed: dict[str, str] = {}
    for item in pairs:
        if "=" not in item:
            raise click.ClickException(f"Environment override must be KEY=VALUE, got {item!r}")
        key, value = item.split("=", 1)
        parsed[key] = value
    return parsed


@click.group(name="session", invoke_without_command=True)
@click.pass_context
def session_group(ctx: click.Context) -> None:
    """Persist project session notes between agent turns."""
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@session_group.command("update")
@click.option("--project", "-p", "project_name", required=True, help="Workspace project to update")
@click.option(
    "--recent-repo",
    "recent_repos",
    multiple=True,
    help="Repository touched in this session. Repeat to replace the recent list.",
)
@click.option("--primary-repo-path", default=None, help="Checkout path to resume in")
@click.option("--agent-notes", default=None, help="Notes to store on the project session")
@click.option(
    "--env",
    "env_pairs",
    multiple=True,
    help="Non-secret session env override as KEY=VALUE. Repeat to set more than one.",
)
@click.option("--config", "-c", "config_path", default=".metagit.yml", show_default=True, help="Path to .metagit.yml")
@click.option("--json", "as_json", is_flag=True, default=False, help="Print JSON for agents")
@click.pass_context
def session_update_cmd(
    ctx: click.Context,
    project_name: str,
    recent_repos: tuple[str, ...],
    primary_repo_path: str | None,
    agent_notes: str | None,
    env_pairs: tuple[str, ...],
    config_path: str,
    as_json: bool,
) -> None:
    """Save session notes for a project. Does not change git state.

    Same data as MCP ``metagit_session_update``. Files land in
    ``.metagit/sessions/<project>.json`` beside the manifest.
    """
    config, _sync_root, session_root = load_manifest_roots(ctx, config_path)
    try:
        result = ProjectContextService().update_session(
            config=config,
            workspace_root=session_root,
            project_name=project_name,
            recent_repos=list(recent_repos) if recent_repos else None,
            primary_repo_path=primary_repo_path,
            agent_notes=agent_notes,
            env_overrides=_env_overrides(env_pairs),
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        emit_json(result)
    elif result.get("ok"):
        click.echo(f"updated {project_name}")
        session = result.get("session") or {}
        notes = session.get("agent_notes")
        if notes:
            click.echo(notes)
        click.echo(f"session: {Path(session_root) / '.metagit' / 'sessions' / f'{project_name}.json'}")
    else:
        click.echo(f"Error: {result.get('error', 'session update failed')}", err=True)
    if not result.get("ok"):
        raise SystemExit(1)
