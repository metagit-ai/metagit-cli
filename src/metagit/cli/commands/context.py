#!/usr/bin/env python
"""
Context pack CLI: workspace map (tier 0), repo cards (tier 1), session digest (tier 2).
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click

from metagit.cli.commands.session import session_update_cmd
from metagit.cli.exit_codes import EXIT_NO_WORKSPACE
from metagit.cli.json_output import emit_json
from metagit.cli.shell_completion import (
    complete_projects,
    complete_repomix_profiles,
    complete_repos,
)
from metagit.core.appconfig import AppConfig
from metagit.core.config.manager import MetagitConfigManager
from metagit.core.config.models import MetagitConfig
from metagit.core.context.approval_resolve import ApprovalResolveOrchestrator
from metagit.core.context.approval_service import ApprovalService
from metagit.core.context.compiler import ContextCompiler
from metagit.core.context.context_pack_service import ContextPackService
from metagit.core.context.context_switch_service import (
    ContextSwitchService,
    format_shell_exports,
)
from metagit.core.context.event_service import WorkspaceEventService
from metagit.core.context.handoff_service import HandoffService
from metagit.core.context.models import (
    ContextPackResult,
    RepoCardResult,
    SessionDigestResult,
)
from metagit.core.context.objective_service import ObjectiveService
from metagit.core.context.reduction import DEFAULT_MAP_REPO_LIMIT, DEFAULT_MAX_CARDS
from metagit.core.context.repo_card_service import RepoCardService
from metagit.core.context.repomix_profile_service import RepomixProfileService
from metagit.core.context.session_begin_service import SessionBeginService
from metagit.core.workspace.root_resolver import (
    resolve_definition_root,
    resolve_session_root,
    resolve_sync_root,
)


def _load_manifest(definition_path: str) -> MetagitConfig:
    manager = MetagitConfigManager(definition_path)
    loaded = manager.load_config()
    if isinstance(loaded, Exception):
        raise click.ClickException(str(loaded))
    return loaded


def _context_paths(
    ctx: click.Context,
    definition_path: str,
) -> tuple[MetagitConfig, str, str, str, AppConfig]:
    """Return manifest, config path, sync root, session root, and app config."""
    app_config: AppConfig = ctx.obj["config"]
    config = _load_manifest(definition_path)
    config_path = str(Path(definition_path).expanduser().resolve())
    definition_root = resolve_definition_root(definition_path)
    sync_root = resolve_sync_root(definition_root, app_config.workspace.path)
    session_root = resolve_session_root(definition_root)
    return config, config_path, sync_root, session_root, app_config


def _summarize_digest_line(digest: SessionDigestResult) -> None:
    click.echo(f"digest: tier=2 since={digest.since!r} first_session={digest.first_session}")
    if digest.manifest_changed:
        click.echo("  manifest changed vs session boundary")
    if digest.active_objective_id:
        click.echo(f"  active objective: {digest.active_objective_id}")
    if digest.repo_changes:
        click.echo(f"  repo activity rows: {len(digest.repo_changes)}")
        for row in digest.repo_changes[:8]:
            err = f" err={row.error}" if row.error else ""
            click.echo(
                f"    {row.project_name}/{row.repo_name}: {row.commit_count} commits{err}",
            )


def _summarize_pack(pack: ContextPackResult) -> None:
    click.echo(f"workspace: {pack.workspace_name}")
    click.echo(f"tier: {pack.tier}")
    if pack.map:
        mp = pack.map
        truncated = " truncated" if mp.truncated else ""
        click.echo(
            f"map: {mp.project_count} project(s), {mp.repo_count} repo(s) "
            f"showing {len(mp.repos)}{truncated}; root={mp.workspace_root}"
        )
        if mp.projects:
            names = ", ".join(p.name for p in mp.projects[:8])
            suffix = "" if len(mp.projects) <= 8 else ", …"
            click.echo(f"  projects: {names}{suffix}")
    if pack.tier in (1, 2) and pack.cards is not None:
        click.echo(f"cards: {len(pack.cards)} repo card(s)")
        for card in pack.cards[:10]:
            _summarize_card_line(card)
        if len(pack.cards) > 10:
            click.echo("  …")
    if pack.tier == 2 and pack.digest is not None:
        _summarize_digest_line(pack.digest)


def _summarize_card_line(card: RepoCardResult) -> None:
    flags = f" [{' '.join(card.health_flags)}]" if card.health_flags else ""
    git_bits = ""
    if card.exists and card.is_git_repo:
        git_bits = f" branch={card.branch}"
        if card.dirty:
            git_bits += " dirty"
    click.echo(
        f"  {card.project_name}/{card.repo_name}: {card.status}{git_bits}{flags}",
    )


def _summarize_card(card: RepoCardResult) -> None:
    click.echo(f"{card.project_name}/{card.repo_name}")
    click.echo(f"  path: {card.repo_path}")
    click.echo(f"  status: {card.status} exists={card.exists} git={card.is_git_repo}")
    if card.exists and card.is_git_repo:
        click.echo(
            f"  git: branch={card.branch} ahead={card.ahead} behind={card.behind} dirty={card.dirty}",
        )
    if card.health_flags:
        click.echo(f"  health: {' '.join(card.health_flags)}")
    if card.stack_hints:
        click.echo(f"  stack: {', '.join(card.stack_hints[:6])}")


@click.group(name="context", invoke_without_command=True)
@click.pass_context
def context(ctx: click.Context) -> None:
    """Workspace context packs (tiered map and repo cards)."""
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@context.command("pack")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
    help="Path to the workspace .metagit.yml definition file",
)
@click.option(
    "--tier",
    type=click.IntRange(0, 2),
    required=True,
    help=("0 = workspace map only; 1 = map + repo cards; 2 = tier 1 + session digest then touch session boundary"),
)
@click.option(
    "--project",
    "project_name",
    default=None,
    help="Limit cards and map rows (tier 0+)",
    shell_complete=complete_projects,
)
@click.option(
    "--repo",
    "repo_name",
    default=None,
    help="Limit cards and map rows (tier 0+)",
    shell_complete=complete_repos,
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
    help="Print ContextPackResult as JSON",
)
@click.option(
    "--max-tokens",
    type=click.IntRange(min=1),
    default=None,
    help="Optional token budget for context pack with greedy drops",
)
@click.option(
    "--max-cards",
    type=click.IntRange(min=1),
    default=DEFAULT_MAX_CARDS,
    show_default=True,
)
@click.option(
    "--max-map-repos",
    type=click.IntRange(min=1),
    default=DEFAULT_MAP_REPO_LIMIT,
    show_default=True,
    help="Max workspace map repo rows (tier 0+)",
)
@click.pass_context
def pack_cmd(
    ctx: click.Context,
    definition_path: str,
    tier: int,
    project_name: str | None,
    repo_name: str | None,
    as_json: bool,
    max_tokens: int | None,
    max_cards: int,
    max_map_repos: int,
) -> None:
    """Emit a tiered context pack (workspace map ± repo cards ± digest)."""
    config, config_path, sync_root, session_root, _ = _context_paths(
        ctx,
        definition_path,
    )
    definition_root = resolve_definition_root(definition_path)
    svc = ContextPackService()
    result = svc.pack(
        config=config,
        config_path=config_path,
        workspace_root=sync_root,
        session_root=session_root,
        definition_root=definition_root,
        tier=tier,
        project_name=project_name,
        repo_name=repo_name,
        max_tokens=max_tokens,
        max_cards=max_cards,
        max_map_repos=max_map_repos,
    )
    if as_json:
        emit_json(result)
        return
    _summarize_pack(result)


@context.command("compile")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
    help="Path to the workspace .metagit.yml definition file",
)
@click.option("--project", required=True, shell_complete=complete_projects)
@click.option("--repo", required=True, shell_complete=complete_repos)
@click.option("--task-id", default=None, help="Task node id (RFC-0008)")
@click.option("--graph-id", default=None, help="Disambiguate task node graph")
@click.option("--objective-id", default=None, help="Optional objective linkage")
@click.option(
    "--tier",
    type=click.IntRange(0, 2),
    default=1,
    show_default=True,
    help="Context pack tier to compile",
)
@click.option(
    "--budget",
    type=click.IntRange(min=1),
    default=None,
    help="Token budget (char/4 heuristic); falls back to task context_budget",
)
@click.option(
    "--profile",
    default=None,
    shell_complete=complete_repomix_profiles,
    help="Optional repomix profile name for suggested command",
)
@click.option(
    "--component",
    default=None,
    help="Optional component name or project/repo/component id",
)
@click.option(
    "--depth",
    type=click.IntRange(min=0),
    default=0,
    show_default=True,
    help="Component neighborhood depth (ignored without --component)",
)
@click.option("--json", "as_json", is_flag=True, help="Print CompiledContext as JSON")
@click.pass_context
def compile_cmd(
    ctx: click.Context,
    definition_path: str,
    project: str,
    repo: str,
    task_id: str | None,
    graph_id: str | None,
    objective_id: str | None,
    tier: int,
    budget: int | None,
    profile: str | None,
    component: str | None,
    depth: int,
    as_json: bool,
) -> None:
    """Compile a budgeted context artifact for a project/repo (RFC-0009)."""
    config, config_path, sync_root, session_root, _ = _context_paths(ctx, definition_path)
    definition_root = resolve_definition_root(definition_path)
    result = ContextCompiler().compile(
        config=config,
        config_path=config_path,
        workspace_root=sync_root,
        session_root=session_root,
        definition_root=definition_root,
        project=project,
        repo=repo,
        tier=tier,  # type: ignore[arg-type]
        budget=budget,
        profile=profile,
        task_id=task_id,
        graph_id=graph_id,
        objective_id=objective_id,
        component=component,
        depth=depth,
    )
    if isinstance(result, Exception):
        raise click.ClickException(str(result))
    if as_json:
        emit_json(result)
        return
    click.echo(f"compile_id: {result.compile_id}")
    click.echo(f"artifact: {result.artifact_path}")
    click.echo(f"estimated_tokens: {result.estimated_tokens}")
    click.echo(f"sections: {', '.join(result.sections) or '(none)'}")
    if result.dropped_sections:
        click.echo(f"dropped: {', '.join(result.dropped_sections)}")
    if result.suggested_repomix_command:
        click.echo(f"repomix: {result.suggested_repomix_command}")


@context.group("session")
def session_group() -> None:
    """Session lifecycle and bootstrap commands."""


session_group.add_command(session_update_cmd)


@session_group.command("begin")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
    help="Path to the workspace .metagit.yml definition file",
)
@click.option(
    "--project",
    "project_name",
    default=None,
    shell_complete=complete_projects,
    help="Optional project focus override",
)
@click.option(
    "--repo",
    "repo_name",
    default=None,
    shell_complete=complete_repos,
    help="Optional repo focus override",
)
@click.option(
    "--max-tokens",
    type=click.IntRange(min=1),
    default=None,
    help="Optional token budget for the embedded context pack",
)
@click.option("--json", "as_json", is_flag=True, default=False)
@click.pass_context
def session_begin_cmd(
    ctx: click.Context,
    definition_path: str,
    project_name: str | None,
    repo_name: str | None,
    max_tokens: int | None,
    as_json: bool,
) -> None:
    """Start a deterministic session envelope in one command."""
    definition_file = Path(definition_path).expanduser()
    if not definition_file.exists():
        click.echo(f"Workspace definition not found: {definition_path}", err=True)
        ctx.exit(EXIT_NO_WORKSPACE)

    config, config_path, sync_root, session_root, _ = _context_paths(
        ctx,
        definition_path,
    )
    definition_root = resolve_definition_root(definition_path)
    result = SessionBeginService().begin(
        config=config,
        config_path=config_path,
        workspace_root=sync_root,
        session_root=session_root,
        definition_root=definition_root,
        project_name=project_name,
        repo_name=repo_name,
        max_tokens=max_tokens,
    )

    if as_json:
        emit_json(result)
        return

    click.echo(f"workspace: {result.workspace_name}")
    click.echo(f"active_project: {result.active_project or '—'}")
    click.echo(f"objectives: {len(result.objectives)}")
    click.echo(f"pending_approvals: {len(result.approvals)}")
    click.echo(f"pack_tier: {result.pack.tier} tokens~{result.pack.token_estimate}")
    if result.warnings:
        for warning in result.warnings:
            click.echo(f"warning: {warning}")


@context.command("switch")
@click.argument("project", shell_complete=complete_projects)
@click.argument("repo", required=False, default=None, shell_complete=complete_repos)
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
    help="Path to the workspace .metagit.yml definition file",
)
@click.option(
    "--tier",
    type=click.IntRange(0, 2),
    default=2,
    show_default=True,
    help="Context pack tier when packing (0=map, 1=cards, 2=digest)",
)
@click.option("--no-pack", is_flag=True, default=False, help="Skip context pack")
@click.option("--no-prompt", is_flag=True, default=False, help="Skip prompt emission")
@click.option("--no-objective", is_flag=True, default=False, help="Skip objective upsert")
@click.option(
    "--prompt-kind",
    type=click.Choice(["context-switch", "session-start"]),
    default="context-switch",
    show_default=True,
    help="Prompt template to emit",
)
@click.option("--json", "as_json", is_flag=True, default=False, help="Emit full envelope JSON")
@click.pass_context
def switch_cmd(
    ctx: click.Context,
    project: str,
    repo: str | None,
    definition_path: str,
    tier: int,
    no_pack: bool,
    no_prompt: bool,
    no_objective: bool,
    prompt_kind: str,
    as_json: bool,
) -> None:
    """Switch project context and emit shell-evalable bootstrap exports."""
    definition_file = Path(definition_path).expanduser()
    if not definition_file.exists():
        click.echo(f"Workspace definition not found: {definition_path}", err=True)
        ctx.exit(EXIT_NO_WORKSPACE)

    config, config_path, sync_root, session_root, _ = _context_paths(
        ctx,
        definition_path,
    )
    definition_root = resolve_definition_root(definition_path)
    result = ContextSwitchService().switch(
        config=config,
        config_path=config_path,
        workspace_root=sync_root,
        session_root=session_root,
        definition_root=definition_root,
        project_name=project,
        repo_name=repo,
        tier=tier,  # type: ignore[arg-type]
        include_pack=not no_pack,
        include_prompt=not no_prompt,
        include_objective=not no_objective,
        prompt_kind=prompt_kind,  # type: ignore[arg-type]
    )
    if not result.ok:
        raise click.ClickException(result.error or "context switch failed")

    if as_json:
        emit_json(result)
        return

    click.echo(format_shell_exports(result.env), nl=False)
    if result.objective_id:
        click.echo(f"# objective_id={result.objective_id}", err=True)
    if result.pack is not None:
        click.echo(result.pack.model_dump_json(), err=True)
    if result.prompt:
        click.echo(result.prompt, err=True)
    for warning in result.warnings:
        click.echo(f"# warning: {warning}", err=True)


@context.command("repo-card")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
    help="Path to the workspace .metagit.yml definition file",
)
@click.option("--project", "project_name", required=True, shell_complete=complete_projects)
@click.option("--repo", "repo_name", required=True, shell_complete=complete_repos)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
    help="Print RepoCardResult as JSON",
)
@click.pass_context
def repo_card_cmd(
    ctx: click.Context,
    definition_path: str,
    project_name: str,
    repo_name: str,
    as_json: bool,
) -> None:
    """Emit a single tier-1 repo card."""
    config, _, sync_root, _, _ = _context_paths(ctx, definition_path)
    definition_root = resolve_definition_root(definition_path)
    try:
        card = RepoCardService().build_one(
            config,
            sync_root,
            project_name,
            repo_name,
            definition_root=definition_root,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        emit_json(card)
        return
    _summarize_card(card)


@context.command("repomix")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
    help="Path to the workspace .metagit.yml definition file",
)
@click.option("--profile", "profile_name", required=True, shell_complete=complete_repomix_profiles)
@click.option("--project", "project_name", required=True, shell_complete=complete_projects)
@click.option("--repo", "repo_name", required=True, shell_complete=complete_repos)
@click.option(
    "--output",
    "output_path",
    default=None,
    help="Write repomix output to this path instead of stdout",
)
@click.pass_context
def repomix_cmd(
    ctx: click.Context,
    definition_path: str,
    profile_name: str,
    project_name: str,
    repo_name: str,
    output_path: str | None,
) -> None:
    """Run repomix with a bundled context profile for one managed repo."""
    config, _, sync_root, _, _ = _context_paths(ctx, definition_path)
    definition_root = resolve_definition_root(definition_path)
    try:
        card = RepoCardService().build_one(
            config,
            sync_root,
            project_name,
            repo_name,
            definition_root=definition_root,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    svc = RepomixProfileService()
    try:
        if output_path:
            resolved = svc.run_repomix(
                card.repo_path,
                profile_name,
                output_path=output_path,
                stdout=False,
            )
            click.echo(str(resolved))
        else:
            text = svc.run_repomix(
                card.repo_path,
                profile_name,
                output_path=None,
                stdout=True,
            )
            click.echo(text)
    except (FileNotFoundError, KeyError, RuntimeError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


@context.group("objective")
def objective_group() -> None:
    """List, read, and update workspace objectives."""


@objective_group.command("list")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
)
@click.pass_context
def objective_list_cmd(
    ctx: click.Context,
    definition_path: str,
    as_json: bool,
) -> None:
    """List objectives persisted under `.metagit/sessions/objectives.json`."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    result = ObjectiveService(workspace_root=session_root).list()
    if as_json:
        emit_json(result)
        return
    if not result.objectives:
        click.echo("No objectives.")
        return
    for obj in result.objectives:
        click.echo(
            f"{obj.id} [{obj.status}] {obj.title} repos={','.join(obj.repos) if obj.repos else '—'}",
        )


def _resolve_objective_dict_from_cli(
    stdin_obj: dict[str, Any],
    *,
    objective_id: str | None,
    title: str | None,
    status: str | None,
    repos_tuple: tuple[str, ...],
    human_notes: str | None = None,
    left_off: str | None = None,
    next_steps: str | None = None,
    blockers: str | None = None,
    notes_file: str | None = None,
) -> dict[str, Any]:
    def _merge_notes(*parts: str | None) -> str | None:
        items: list[str] = []
        for part in parts:
            if not isinstance(part, str):
                continue
            stripped = part.strip()
            if stripped:
                items.append(stripped)
        return "\n".join(items) if items else None

    file_notes: str | None = None
    if notes_file:
        try:
            file_notes = Path(notes_file).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise click.ClickException(f"unable to read --notes-file: {exc}") from exc

    merged = dict(stdin_obj)
    if objective_id:
        merged["id"] = objective_id
    if title is not None:
        merged["title"] = title
    if status is not None:
        merged["status"] = status
    if repos_tuple:
        merged["repos"] = list(repos_tuple)
    merged_notes = _merge_notes(
        merged.get("human_notes") if isinstance(merged.get("human_notes"), str) else None,
        human_notes,
        file_notes,
    )
    if merged_notes is not None:
        merged["human_notes"] = merged_notes
    if left_off is not None:
        merged["left_off"] = left_off
    if next_steps is not None:
        merged["next"] = next_steps
    if blockers is not None:
        merged["blockers"] = blockers
    return merged


@objective_group.command("set")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--id", "objective_id")
@click.option("--title")
@click.option(
    "--status",
    type=click.Choice(["pending", "in_progress", "done", "cancelled"]),
)
@click.option("--repo", "repos_sel", multiple=True)
@click.option("--human-notes", default=None)
@click.option("--left-off", default=None)
@click.option("--next", "next_steps", default=None)
@click.option("--blockers", default=None)
@click.option("--notes-file", default=None)
@click.pass_context
def objective_set_cmd(
    ctx: click.Context,
    definition_path: str,
    objective_id: str | None,
    title: str | None,
    status: str | None,
    repos_sel: tuple[str, ...],
    human_notes: str | None,
    left_off: str | None,
    next_steps: str | None,
    blockers: str | None,
    notes_file: str | None,
) -> None:
    """Upsert an objective from JSON on stdin or from flags (--id and --title)."""
    base: dict[str, Any]
    if not sys.stdin.isatty():
        raw_stdin = sys.stdin.read().strip()
        if raw_stdin:
            try:
                parsed = json.loads(raw_stdin)
            except json.JSONDecodeError as exc:
                raise click.ClickException(f"stdin JSON invalid: {exc}") from exc
            if not isinstance(parsed, dict):
                raise click.ClickException("stdin JSON must be an object")
            base = parsed
        else:
            base = {}
    else:
        base = {}
    merged = _resolve_objective_dict_from_cli(
        base,
        objective_id=objective_id,
        title=title,
        status=status,
        repos_tuple=repos_sel,
        human_notes=human_notes,
        left_off=left_off,
        next_steps=next_steps,
        blockers=blockers,
        notes_file=notes_file,
    )
    if "id" not in merged or not str(merged.get("id", "")).strip():
        raise click.ClickException("objective id is required (stdin or --id)")
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    svc = ObjectiveService(workspace_root=session_root)
    try:
        saved = svc.upsert_partial(merged)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    emit_json(saved)


@objective_group.command("edit")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--id", "objective_id", required=True)
@click.option(
    "--field",
    "field_name",
    type=click.Choice(["title", "status", "repos", "acceptance", "human_notes", "agent_notes"]),
    required=True,
)
@click.option("--value", default=None)
@click.option("--repo", "repos_sel", multiple=True)
@click.pass_context
def objective_edit_cmd(
    ctx: click.Context,
    definition_path: str,
    objective_id: str,
    field_name: str,
    value: str | None,
    repos_sel: tuple[str, ...],
) -> None:
    """Edit one objective field and print the saved objective JSON."""
    updates: dict[str, Any] = {}
    if field_name == "repos":
        if repos_sel:
            updates["repos"] = list(repos_sel)
        elif value is not None:
            updates["repos"] = [item.strip() for item in value.split(",") if item.strip()]
        else:
            raise click.ClickException("repos update requires --repo (repeatable) or --value")
    else:
        if value is None:
            raise click.ClickException("--value is required for this field")
        if field_name == "status" and value not in {"pending", "in_progress", "done", "cancelled"}:
            raise click.ClickException("status must be one of: pending, in_progress, done, cancelled")
        updates[field_name] = value

    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    svc = ObjectiveService(workspace_root=session_root)
    try:
        saved = svc.edit(objective_id=objective_id, updates=updates)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    emit_json(saved)


@context.command("resume")
@click.argument("filter_text", required=False)
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["concise", "detailed"]),
    default="concise",
    show_default=True,
)
@click.option("--json", "as_json", is_flag=True, default=False)
@click.pass_context
def context_resume_cmd(
    ctx: click.Context,
    filter_text: str | None,
    definition_path: str,
    output_format: str,
    as_json: bool,
) -> None:
    """Select the best objective to resume, optionally filtered by substring."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    selected = ObjectiveService(workspace_root=session_root).select_resume_candidate(filter_text=filter_text)
    if selected is None:
        click.echo("No matching objectives found.", err=True)
        ctx.exit(1)

    if as_json:
        emit_json(selected)
        return

    repos_text = ",".join(selected.repos) if selected.repos else "—"
    if output_format == "concise":
        click.echo(f"{selected.id} [{selected.status}] {selected.title} repos={repos_text}")
        return

    click.echo(f"=== RESUME POINT: {selected.id} ===")
    click.echo(f"Title: {selected.title}")
    click.echo(f"Status: {selected.status}")
    click.echo(f"Updated: {selected.updated_at}")
    click.echo(f"Repos: {repos_text}")
    if selected.human_notes:
        click.echo("\nHuman Notes:")
        for line in selected.human_notes.splitlines():
            click.echo(f"  {line}")
    if selected.agent_notes:
        click.echo("\nAgent Notes:")
        for line in selected.agent_notes.splitlines():
            click.echo(f"  {line}")
    click.echo(
        f'\nTo update notes: metagit context objective edit --id {selected.id} --field human_notes --value "..."',
    )


@context.command("pause")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--id", "objective_id", default=None)
@click.option("--title", default=None)
@click.option("--repo", "repos_sel", multiple=True)
@click.option("--human-notes", default=None)
@click.option("--left-off", default=None)
@click.option("--next", "next_steps", default=None)
@click.option("--blockers", default=None)
@click.option("--notes-file", default=None)
@click.pass_context
def context_pause_cmd(
    ctx: click.Context,
    definition_path: str,
    objective_id: str | None,
    title: str | None,
    repos_sel: tuple[str, ...],
    human_notes: str | None,
    left_off: str | None,
    next_steps: str | None,
    blockers: str | None,
    notes_file: str | None,
) -> None:
    """Upsert an in-progress objective from quick note-capture flags."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    merged = _resolve_objective_dict_from_cli(
        {},
        objective_id=objective_id or f"pause-{timestamp.lower()}",
        title=title or f"Resume work from {timestamp}",
        status="in_progress",
        repos_tuple=repos_sel,
        human_notes=human_notes,
        left_off=left_off,
        next_steps=next_steps,
        blockers=blockers,
        notes_file=notes_file,
    )

    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    svc = ObjectiveService(workspace_root=session_root)
    try:
        saved = svc.upsert_partial(merged)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    emit_json(saved)


@objective_group.command("get")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--id", "objective_id", required=True)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
)
@click.pass_context
def objective_get_cmd(
    ctx: click.Context,
    definition_path: str,
    objective_id: str,
    as_json: bool,
) -> None:
    """Print one objective by id."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    obj = ObjectiveService(workspace_root=session_root).get(objective_id=objective_id)
    if obj is None:
        raise click.ClickException(f"objective not found: {objective_id}")
    if as_json:
        emit_json(obj)
        return
    click.echo(
        f"{obj.id} [{obj.status}] {obj.title}\nrepos: {', '.join(obj.repos) or '—'}",
    )


@objective_group.command("complete")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--id", "objective_id", required=True)
@click.pass_context
def objective_complete_cmd(
    ctx: click.Context,
    definition_path: str,
    objective_id: str,
) -> None:
    """Mark an objective done."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    try:
        saved = ObjectiveService(workspace_root=session_root).complete(
            objective_id=objective_id,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    emit_json(saved)


@objective_group.command("cancel")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--id", "objective_id", required=True)
@click.pass_context
def objective_cancel_cmd(
    ctx: click.Context,
    definition_path: str,
    objective_id: str,
) -> None:
    """Mark an objective cancelled."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    try:
        saved = ObjectiveService(workspace_root=session_root).cancel(
            objective_id=objective_id,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    emit_json(saved)


@objective_group.command("export")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--output", "output_path", default=None, help="Write JSON to file")
@click.pass_context
def objective_export_cmd(
    ctx: click.Context,
    definition_path: str,
    output_path: str | None,
) -> None:
    """Export objectives as a portable JSON envelope."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    rows = ObjectiveService(workspace_root=session_root).list().objectives
    payload = {
        "schema_version": "1.0",
        "objectives": [item.model_dump(mode="json") for item in rows],
    }
    if output_path:
        Path(output_path).write_text(
            json.dumps(payload, indent=2) + "\n",
            encoding="utf-8",
        )
        click.echo(str(Path(output_path).resolve()))
        return
    emit_json(payload)


@objective_group.command("import")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--input", "input_path", default=None, help="Read JSON from file")
@click.pass_context
def objective_import_cmd(
    ctx: click.Context,
    definition_path: str,
    input_path: str | None,
) -> None:
    """Import objectives from a portable JSON envelope."""
    if input_path:
        raw = Path(input_path).read_text(encoding="utf-8")
    else:
        if sys.stdin.isatty():
            raise click.ClickException("provide --input or pipe JSON on stdin")
        raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise click.ClickException(f"invalid objective import JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise click.ClickException("import payload must be a JSON object")
    rows_raw = payload.get("objectives")
    if not isinstance(rows_raw, list):
        raise click.ClickException("import payload must contain objectives[]")
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    svc = ObjectiveService(workspace_root=session_root)
    imported = 0
    for row in rows_raw:
        if not isinstance(row, dict):
            continue
        try:
            svc.upsert_partial(row)
            imported += 1
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
    emit_json({"ok": True, "imported": imported})


@context.group("approval")
def approval_group() -> None:
    """Human-in-the-loop approval queue."""


@approval_group.command("list")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option(
    "--status",
    "status_filter",
    type=click.Choice(["pending", "approved", "denied", "all"]),
    default="pending",
    show_default=True,
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
)
@click.pass_context
def approval_list_cmd(
    ctx: click.Context,
    definition_path: str,
    status_filter: str,
    as_json: bool,
) -> None:
    """List approval requests (pending by default)."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    svc = ApprovalService(workspace_root=session_root)
    result = svc.list(status=None) if status_filter == "all" else svc.list(status=status_filter)
    if as_json:
        emit_json(result)
        return
    if not result.requests:
        click.echo("No approval requests.")
        return
    for req in result.requests:
        note = req.resolver_note or "—"
        click.echo(f"{req.id} [{req.status}] {req.action} by={req.requested_by} note={note}")


@approval_group.command("approve")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--id", "approval_id", required=True)
@click.option("--note", "resolver_note", default=None)
@click.pass_context
def approval_approve_cmd(
    ctx: click.Context,
    definition_path: str,
    approval_id: str,
    resolver_note: str | None,
) -> None:
    """Approve a pending request."""
    config, config_path, _, session_root, _ = _context_paths(ctx, definition_path)
    row = ApprovalResolveOrchestrator().resolve(
        workspace_root=session_root,
        config=config,
        config_path=config_path,
        request_id=approval_id,
        decision="approved",
        note=resolver_note,
    )
    if isinstance(row, Exception):
        raise click.ClickException(str(row)) from row
    emit_json(row)


def _resolve_approval_dict_from_cli(
    stdin_obj: dict[str, Any],
    *,
    action: str | None,
    requested_by: str | None,
    idempotency_key: str | None,
    payload_json: str | None,
) -> dict[str, Any]:
    merged = dict(stdin_obj)
    if action is not None:
        merged["action"] = action
    if requested_by is not None:
        merged["requested_by"] = requested_by
    if idempotency_key is not None:
        merged["idempotency_key"] = idempotency_key
    if payload_json is not None:
        try:
            parsed_payload = json.loads(payload_json)
        except json.JSONDecodeError as exc:
            raise click.ClickException(f"--payload JSON invalid: {exc}") from exc
        if not isinstance(parsed_payload, dict):
            raise click.ClickException("--payload JSON must be an object")
        merged["payload"] = parsed_payload
    return merged


@approval_group.command("request")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--action")
@click.option("--requested-by", "requested_by")
@click.option("--idempotency-key", "idempotency_key", default=None)
@click.option("--payload", "payload_json", default=None, help="JSON object string")
@click.pass_context
def approval_request_cmd(
    ctx: click.Context,
    definition_path: str,
    action: str | None,
    requested_by: str | None,
    idempotency_key: str | None,
    payload_json: str | None,
) -> None:
    """Create an approval request from JSON on stdin or flags."""
    base: dict[str, Any]
    if not sys.stdin.isatty():
        raw_stdin = sys.stdin.read().strip()
        if raw_stdin:
            try:
                parsed = json.loads(raw_stdin)
            except json.JSONDecodeError as exc:
                raise click.ClickException(f"stdin JSON invalid: {exc}") from exc
            if not isinstance(parsed, dict):
                raise click.ClickException("stdin JSON must be an object")
            base = parsed
        else:
            base = {}
    else:
        base = {}
    merged = _resolve_approval_dict_from_cli(
        base,
        action=action,
        requested_by=requested_by,
        idempotency_key=idempotency_key,
        payload_json=payload_json,
    )
    action_val = str(merged.get("action") or "").strip()
    if not action_val:
        raise click.ClickException("action is required (stdin or --action)")
    requester = str(merged.get("requested_by") or "agent").strip() or "agent"
    idem = str(merged.get("idempotency_key") or "").strip() or None
    payload_raw = merged.get("payload")
    payload = dict(payload_raw) if isinstance(payload_raw, dict) else {}
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    row = ApprovalService(workspace_root=session_root).request(
        action=action_val,
        payload=payload,
        requested_by=requester,
        idempotency_key=idem,
    )
    emit_json(row)


@approval_group.command("deny")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--id", "approval_id", required=True)
@click.option("--note", "resolver_note", required=True)
@click.pass_context
def approval_deny_cmd(
    ctx: click.Context,
    definition_path: str,
    approval_id: str,
    resolver_note: str,
) -> None:
    """Deny a pending request (note required)."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    try:
        row = ApprovalService(workspace_root=session_root).resolve(
            request_id=approval_id,
            decision="denied",
            note=resolver_note,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    emit_json(row)


@context.group("handoff")
def handoff_group() -> None:
    """First-class multi-agent handoff queue operations."""


@handoff_group.command("list")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option(
    "--status",
    "status_filter",
    type=click.Choice(["open", "claimed", "completed", "cancelled"]),
    default=None,
)
@click.option("--json", "as_json", is_flag=True, default=False)
@click.pass_context
def handoff_list_cmd(
    ctx: click.Context,
    definition_path: str,
    status_filter: str | None,
    as_json: bool,
) -> None:
    """List handoffs, optionally filtered by status."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    result = HandoffService(workspace_root=session_root).list(status=status_filter)
    if as_json:
        emit_json(result)
        return
    if not result.handoffs:
        click.echo("No handoffs.")
        return
    for row in result.handoffs:
        click.echo(f"{row.id} [{row.status}] {row.title}")


@handoff_group.command("create")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--title", required=True)
@click.option("--created-by", "created_by", default="agent")
@click.option("--payload", "payload_json", default=None, help="JSON object string")
@click.pass_context
def handoff_create_cmd(
    ctx: click.Context,
    definition_path: str,
    title: str,
    created_by: str,
    payload_json: str | None,
) -> None:
    """Create a handoff with append-only audit history."""
    payload: dict[str, Any] = {}
    if payload_json:
        try:
            parsed = json.loads(payload_json)
        except json.JSONDecodeError as exc:
            raise click.ClickException(f"--payload JSON invalid: {exc}") from exc
        if not isinstance(parsed, dict):
            raise click.ClickException("--payload JSON must be an object")
        payload = parsed
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    row = HandoffService(workspace_root=session_root).create(
        title=title,
        created_by=created_by,
        payload=payload,
    )
    emit_json(row)


@handoff_group.command("claim")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--id", "handoff_id", required=True)
@click.option("--by", "claimed_by", required=True)
@click.option("--note", default=None)
@click.option("--ttl", default=None, help="Claim lease duration (e.g. 30m, 2h, 3600).")
@click.pass_context
def handoff_claim_cmd(
    ctx: click.Context,
    definition_path: str,
    handoff_id: str,
    claimed_by: str,
    note: str | None,
    ttl: str | None,
) -> None:
    """Claim a handoff for an assignee."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    try:
        row = HandoffService(workspace_root=session_root).claim(
            handoff_id,
            claimed_by=claimed_by,
            note=note,
            ttl=ttl,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    emit_json(row)


@handoff_group.command("heartbeat")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--id", "handoff_id", required=True)
@click.option("--by", "actor", required=True)
@click.option("--ttl", default=None, help="Renew lease duration (e.g. 30m, 2h).")
@click.pass_context
def handoff_heartbeat_cmd(
    ctx: click.Context,
    definition_path: str,
    handoff_id: str,
    actor: str,
    ttl: str | None,
) -> None:
    """Renew an active handoff claim lease."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    try:
        row = HandoffService(workspace_root=session_root).heartbeat(
            handoff_id,
            actor=actor,
            ttl=ttl,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    emit_json(row)


@handoff_group.command("complete")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--id", "handoff_id", required=True)
@click.option("--by", "actor", required=True)
@click.option("--note", default=None)
@click.pass_context
def handoff_complete_cmd(
    ctx: click.Context,
    definition_path: str,
    handoff_id: str,
    actor: str,
    note: str | None,
) -> None:
    """Complete a handoff and append audit entry."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    try:
        row = HandoffService(workspace_root=session_root).complete(
            handoff_id,
            actor=actor,
            note=note,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    emit_json(row)


@context.command("events")
@click.option(
    "--definition",
    "-c",
    "definition_path",
    default=".metagit.yml",
    show_default=True,
)
@click.option("--since", "since_cursor", default=None)
@click.option("--campaign", default=None, help="Filter events to one campaign slug.")
@click.option("--objective", "objective_id", default=None, help="Filter events to one objective id.")
@click.option("--json", "as_json", is_flag=True, default=False)
@click.pass_context
def events_cmd(
    ctx: click.Context,
    definition_path: str,
    since_cursor: str | None,
    campaign: str | None,
    objective_id: str | None,
    as_json: bool,
) -> None:
    """Emit workspace events since a cursor timestamp."""
    _, _, _, session_root, _ = _context_paths(ctx, definition_path)
    result = WorkspaceEventService(workspace_root=session_root).list_events(
        since=since_cursor,
        campaign=campaign,
        objective_id=objective_id,
    )
    if as_json:
        emit_json(result)
        return
    click.echo(f"events: {len(result.events)}")
    click.echo(f"next_cursor: {result.next_cursor}")
