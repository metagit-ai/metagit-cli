#!/usr/bin/env python
"""CLI for durable execution records."""

from __future__ import annotations

import click

from metagit.cli.commands.acl_common import emit_json, raise_if_error, resolve_acl_roots
from metagit.core.execution.service import ExecutionService

_ACTOR = "user"


@click.group(name="execution")
@click.pass_context
def execution_group(ctx: click.Context) -> None:
    """Inspect and control durable executions.

    This group does not launch a runtime. ``metagit run`` is the routing ledger.
    """
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


def _service(ctx: click.Context, definition_path: str) -> ExecutionService:
    """Build the execution service for the manifest at ``definition_path``."""
    roots = resolve_acl_roots(ctx, definition_path)
    return ExecutionService(roots.session_root)


@execution_group.command("create")
@click.option("--definition", "definition_path", default=".metagit.yml", show_default=True)
@click.option("--name", required=True)
@click.option("--goal", required=True)
@click.option("--profile", required=True)
@click.option("--repository", required=True)
@click.option("--workdir", required=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def execution_create(
    ctx: click.Context,
    definition_path: str,
    name: str,
    goal: str,
    profile: str,
    repository: str,
    workdir: str,
    as_json: bool,
) -> None:
    """Create a draft execution."""
    service = _service(ctx, definition_path)
    result = raise_if_error(
        service.create(
            name=name,
            goal=goal,
            profile=profile,
            repository=repository,
            workdir=workdir,
            actor=_ACTOR,
        ),
    )
    if as_json:
        emit_json(result)
        return
    click.echo(f"{result.execution_id}\t{result.state}\t{result.profile}")


@execution_group.command("list")
@click.option("--definition", "definition_path", default=".metagit.yml", show_default=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def execution_list(ctx: click.Context, definition_path: str, as_json: bool) -> None:
    """List execution records."""
    service = _service(ctx, definition_path)
    rows = raise_if_error(service.list_executions())
    if as_json:
        emit_json({"executions": [row.model_dump(mode="json") for row in rows]})
        return
    for row in rows:
        click.echo(f"{row.execution_id}\t{row.state}\t{row.profile}\t{row.name}")


@execution_group.command("show")
@click.option("--definition", "definition_path", default=".metagit.yml", show_default=True)
@click.option("--id", "execution_id", required=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def execution_show(
    ctx: click.Context,
    definition_path: str,
    execution_id: str,
    as_json: bool,
) -> None:
    """Show one execution record."""
    service = _service(ctx, definition_path)
    result = raise_if_error(service.show(execution_id))
    if as_json:
        emit_json(result)
        return
    click.echo(f"{result.execution_id}\t{result.state}\t{result.profile}\t{result.name}")


@execution_group.command("status")
@click.option("--definition", "definition_path", default=".metagit.yml", show_default=True)
@click.option("--id", "execution_id", required=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def execution_status(
    ctx: click.Context,
    definition_path: str,
    execution_id: str,
    as_json: bool,
) -> None:
    """Print id, state, profile, and verified progress."""
    service = _service(ctx, definition_path)
    execution = raise_if_error(service.show(execution_id))
    snapshot = raise_if_error(service.progress(execution_id))
    if as_json:
        emit_json(
            {
                "execution_id": execution.execution_id,
                "state": execution.state,
                "profile": execution.profile,
                "verified_progress": snapshot.verified_progress,
            },
        )
        return
    click.echo(f"{execution.execution_id}\t{execution.state}\t{execution.profile}\t{snapshot.verified_progress}")


@execution_group.command("events")
@click.option("--definition", "definition_path", default=".metagit.yml", show_default=True)
@click.option("--id", "execution_id", required=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def execution_events(
    ctx: click.Context,
    definition_path: str,
    execution_id: str,
    as_json: bool,
) -> None:
    """Read the execution event log."""
    service = _service(ctx, definition_path)
    rows = raise_if_error(service.events(execution_id))
    if as_json:
        emit_json({"events": [row.model_dump(mode="json") for row in rows]})
        return
    for row in rows:
        click.echo(f"{row.event}\t{row.from_state or ''}\t{row.to_state or ''}")


@execution_group.command("pause")
@click.option("--definition", "definition_path", default=".metagit.yml", show_default=True)
@click.option("--id", "execution_id", required=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def execution_pause(
    ctx: click.Context,
    definition_path: str,
    execution_id: str,
    as_json: bool,
) -> None:
    """Pause a running execution."""
    service = _service(ctx, definition_path)
    result = raise_if_error(service.pause(execution_id, actor=_ACTOR))
    if as_json:
        emit_json(result)
        return
    click.echo(f"{result.execution_id}\t{result.state}")


@execution_group.command("resume")
@click.option("--definition", "definition_path", default=".metagit.yml", show_default=True)
@click.option("--id", "execution_id", required=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def execution_resume(
    ctx: click.Context,
    definition_path: str,
    execution_id: str,
    as_json: bool,
) -> None:
    """Resume a paused execution."""
    service = _service(ctx, definition_path)
    result = raise_if_error(service.resume(execution_id, actor=_ACTOR))
    if as_json:
        emit_json(result)
        return
    click.echo(f"{result.execution_id}\t{result.state}")
