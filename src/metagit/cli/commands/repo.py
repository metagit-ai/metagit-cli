#!/usr/bin/env python
"""Top-level repository commands for external node materialization."""

from __future__ import annotations

from pathlib import Path

import click

from metagit.cli.commands.session import load_manifest_roots
from metagit.cli.json_output import emit_json
from metagit.core.appconfig.models import AppConfig
from metagit.core.config.composed_view import list_repos
from metagit.core.config.manager import MetagitConfigManager
from metagit.core.mcp.services.cross_project_dependencies import CrossProjectDependencyService
from metagit.core.repo.materialize import RepoMaterializeService
from metagit.core.workspace.root_resolver import resolve_workspace_root

_DEPENDENCY_TYPES = ("declared", "imports", "shared_config", "url_match", "ref", "manual")


@click.group(name="repo")
@click.pass_context
def repo_group(ctx: click.Context) -> None:
    """Repository operations that are not bound to an already materialized checkout."""
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@repo_group.command("list")
@click.option("--all", "list_all", is_flag=True, help="List every repository in the composed manifest")
@click.option("--config", "-c", "config_path", default=".metagit.yml", help="Path to .metagit.yml")
@click.option("--json", "as_json", is_flag=True, help="Print JSON records")
@click.pass_context
def repo_list(ctx: click.Context, list_all: bool, config_path: str, as_json: bool) -> None:
    """List repositories from the composed manifest."""
    _ = ctx
    if not list_all:
        raise click.ClickException("Pass --all to list every repository. Example: metagit repo list --all --json")
    try:
        records = list_repos(Path(config_path))
    except Exception as exc:
        raise click.ClickException(str(exc).splitlines()[0]) from exc
    if as_json:
        emit_json(records)
        return
    for record in records:
        click.echo(f"{record['project']}/{record['name']} {record.get('url') or ''}".rstrip())


@repo_group.command("materialize")
@click.argument("repository")
@click.option("--config-path", "-c", default=".metagit.yml", help="Path to .metagit.yml")
@click.option("--project", "project_name", default=None, help="Workspace project to enroll the repository under.")
@click.option("--dry-run", is_flag=True, help="Resolve and plan without cloning or writing the manifest.")
@click.option("--no-clone", is_flag=True, help="Enroll in the manifest without cloning.")
@click.option("--json", "as_json", is_flag=True, help="Print a JSON envelope.")
@click.pass_context
def repo_materialize(
    ctx: click.Context,
    repository: str,
    config_path: str,
    project_name: str | None,
    dry_run: bool,
    no_clone: bool,
    as_json: bool,
) -> None:
    """Clone an indexed repository and enroll it as a local metagit repository."""
    logger = ctx.obj["logger"]
    app_config: AppConfig = ctx.obj["config"]
    definition = Path(config_path).expanduser()
    loaded = MetagitConfigManager(config_path=str(definition)).load_config()
    if isinstance(loaded, Exception):
        logger.error(str(loaded))
        raise SystemExit(1)
    workspace_root = resolve_workspace_root(str(definition), app_config.workspace.path)
    result = RepoMaterializeService().materialize(
        loaded,
        str(definition),
        repository,
        workspace_root=workspace_root,
        project_name=project_name,
        dry_run=dry_run,
        clone=not no_clone,
    )
    if as_json:
        emit_json(result)
    else:
        if not result.ok and result.error:
            click.echo(f"Error ({result.error.kind}): {result.error.message}", err=True)
        elif result.already_materialized:
            click.echo(f"{result.name} is already materialized as {result.project_name}/{result.name}")
        elif dry_run:
            click.echo(f"Would materialize {result.identity} into {result.project_name}/{result.name}")
            if result.mount_path:
                click.echo(f"  mount: {result.mount_path}")
        else:
            click.echo(f"Materialized {result.name} [{result.identity}]")
            if result.mount_path:
                click.echo(f"  path: {result.mount_path}")
    if not result.ok:
        raise SystemExit(1)


@repo_group.command("impact")
@click.option("--project", "-p", "source_project", required=True, help="Project to measure from")
@click.option("--depth", type=click.IntRange(min=1), default=2, show_default=True)
@click.option(
    "--dependency-type",
    "dependency_types",
    multiple=True,
    type=click.Choice(_DEPENDENCY_TYPES),
    help="Edge type to include. Repeat to select more than one.",
)
@click.option("--include-external", is_flag=True, default=False, help="Keep edges that leave the workspace")
@click.option("--config", "-c", "config_path", default=".metagit.yml", show_default=True, help="Path to .metagit.yml")
@click.option("--json", "as_json", is_flag=True, default=False, help="Print JSON for agents")
@click.pass_context
def repo_impact_cmd(
    ctx: click.Context,
    source_project: str,
    depth: int,
    dependency_types: tuple[str, ...],
    include_external: bool,
    config_path: str,
    as_json: bool,
) -> None:
    """Map repositories reached from a project. Does not change git state.

    CLI form of MCP ``metagit_cross_project_dependencies``. Symbol-level blast
    radius still comes from GitNexus; this command reports manifest edges.
    """
    config, sync_root, _session_root = load_manifest_roots(ctx, config_path)
    result = CrossProjectDependencyService().map_dependencies(
        config=config,
        workspace_root=sync_root,
        source_project=source_project,
        dependency_types=list(dependency_types) or None,
        depth=depth,
        include_external_repos=include_external,
    )
    if as_json:
        emit_json(result)
    elif result.ok and result.impact_summary is not None:
        summary = result.impact_summary
        click.echo(
            f"source={result.source_project} risk={summary.risk} "
            f"edges={summary.edge_count} projects={len(summary.affected_projects)}"
        )
        for name in summary.affected_projects:
            click.echo(f"project\t{name}")
        for note in summary.notes:
            click.echo(f"note\t{note}")
    else:
        click.echo(f"Error: {result.error or 'impact failed'}", err=True)
    if not result.ok:
        raise SystemExit(1)
