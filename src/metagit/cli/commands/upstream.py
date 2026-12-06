#!/usr/bin/env python
"""Rank workspace repositories that may hold an upstream blocker."""

from __future__ import annotations

import click

from metagit.cli.commands.session import load_manifest_roots
from metagit.cli.json_output import emit_json
from metagit.core.mcp.services.upstream_hints import UpstreamHintService
from metagit.core.mcp.services.workspace_index import WorkspaceIndexService
from metagit.core.mcp.services.workspace_search import WorkspaceSearchService

_PRESETS = ("terraform", "docker", "infra", "ci")


@click.group(name="upstream", invoke_without_command=True)
@click.pass_context
def upstream_group(ctx: click.Context) -> None:
    """Search managed repositories for an upstream cause."""
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@upstream_group.command("scan")
@click.argument("blocker")
@click.option(
    "--preset",
    type=click.Choice(_PRESETS),
    default=None,
    help="Narrow file search to a category",
)
@click.option("--max-results", type=click.IntRange(min=1), default=20, show_default=True)
@click.option("--config", "-c", "config_path", default=".metagit.yml", show_default=True, help="Path to .metagit.yml")
@click.option("--json", "as_json", is_flag=True, default=False, help="Print JSON for agents")
@click.pass_context
def upstream_scan_cmd(
    ctx: click.Context,
    blocker: str,
    preset: str | None,
    max_results: int,
    config_path: str,
    as_json: bool,
) -> None:
    """Rank repositories and file hits for a blocker description.

    Read-only. Same ranking as MCP ``metagit_upstream_hints``, plus a bounded
    content search of checkouts that exist on disk.
    """
    query = blocker.strip()
    if not query:
        raise click.ClickException("blocker text is required")
    config, sync_root, session_root = load_manifest_roots(ctx, config_path)
    index = WorkspaceIndexService().build_index(
        config=config,
        workspace_root=sync_root,
        definition_root=session_root,
    )
    repo_paths = [str(row["repo_path"]) for row in index if row.get("exists")]
    hits = WorkspaceSearchService().search(
        query=query,
        repo_paths=repo_paths,
        preset=preset,
        max_results=max_results,
    )
    hints = UpstreamHintService().rank(blocker=query, repo_context=index)
    payload = {
        "ok": True,
        "blocker": query,
        "preset": preset,
        "repos": len(index),
        "hints": hints,
        "hits": hits,
    }
    if as_json:
        emit_json(payload)
        return
    click.echo(f"status=ok\trepos={len(index)}\thits={len(hits)}")
    for row in hints[:5]:
        click.echo(f"hint\trepo={row.get('repo_name')}\tscore={row.get('score')}")
    for hit in hits[:5]:
        click.echo(f"hit\tfile={hit.get('file_path')}\tline={hit.get('line_number')}")
