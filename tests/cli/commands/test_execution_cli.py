#!/usr/bin/env python
"""CLI tests for metagit execution."""

from __future__ import annotations

import json
import os
from pathlib import Path

import click
import pytest
from click.testing import CliRunner, Result

from metagit.cli.main import cli
from metagit.core.execution.service import ExecutionService


def _env(root: Path) -> dict[str, str]:
    return {**os.environ, "METAGIT_WORKSPACE_PATH": str(root.resolve())}


def _write_manifest(root: Path) -> None:
    (root / ".metagit.yml").write_text(
        "name: workspace\nkind: application\ndescription: execution fixture\n",
        encoding="utf-8",
    )


def _invoke(
    runner: CliRunner,
    root: Path,
    args: list[str],
    *,
    standalone_mode: bool = True,
) -> Result:
    return runner.invoke(
        cli,
        args,
        env=_env(root),
        catch_exceptions=False,
        standalone_mode=standalone_mode,
    )


def test_execution_create_show_pause_resume_events() -> None:
    runner = CliRunner()
    with runner.isolated_filesystem() as tmp:
        root = Path(tmp)
        _write_manifest(root)
        created = _invoke(
            runner,
            root,
            [
                "execution",
                "create",
                "--name",
                "Demo",
                "--goal",
                "Ship the ledger",
                "--profile",
                "default",
                "--repository",
                "metagit-cli",
                "--workdir",
                "/tmp/work",
                "--json",
            ],
        )
        assert created.exit_code == 0, created.output
        payload = json.loads(created.output)
        execution_id = payload["execution_id"]
        assert payload["state"] == "draft"
        assert payload["name"] == "Demo"
        assert payload["profile"] == "default"
        assert payload["original_goal"] == "Ship the ledger"

        shown = _invoke(runner, root, ["execution", "show", "--id", execution_id, "--json"])
        assert shown.exit_code == 0, shown.output
        assert json.loads(shown.output)["state"] == "draft"

        with pytest.raises(click.ClickException, match="draft"):
            _invoke(
                runner,
                root,
                ["execution", "pause", "--id", execution_id],
                standalone_mode=False,
            )
        with pytest.raises(click.ClickException, match="draft"):
            _invoke(
                runner,
                root,
                ["execution", "resume", "--id", execution_id],
                standalone_mode=False,
            )

        service = ExecutionService(str(root.resolve()))
        rejected = service.transition(execution_id, "completed", actor="user")
        assert isinstance(rejected, ValueError)

        still_draft = _invoke(runner, root, ["execution", "show", "--id", execution_id, "--json"])
        assert still_draft.exit_code == 0, still_draft.output
        assert json.loads(still_draft.output)["state"] == "draft"

        for target in ("initializing", "planning", "ready", "running"):
            moved = service.transition(execution_id, target, actor="user")
            assert not isinstance(moved, Exception), moved

        paused = _invoke(runner, root, ["execution", "pause", "--id", execution_id, "--json"])
        assert paused.exit_code == 0, paused.output
        assert json.loads(paused.output)["state"] == "paused"

        resumed = _invoke(runner, root, ["execution", "resume", "--id", execution_id, "--json"])
        assert resumed.exit_code == 0, resumed.output
        assert json.loads(resumed.output)["state"] == "running"

        status = _invoke(runner, root, ["execution", "status", "--id", execution_id])
        assert status.exit_code == 0, status.output
        assert status.output.strip() == f"{execution_id}\trunning\tdefault\t0.0"

        status_json = _invoke(runner, root, ["execution", "status", "--id", execution_id, "--json"])
        assert status_json.exit_code == 0, status_json.output
        status_payload = json.loads(status_json.output)
        assert status_payload["execution_id"] == execution_id
        assert status_payload["state"] == "running"
        assert status_payload["profile"] == "default"
        assert status_payload["verified_progress"] == 0.0

        events = _invoke(runner, root, ["execution", "events", "--id", execution_id, "--json"])
        assert events.exit_code == 0, events.output
        names = [row["event"] for row in json.loads(events.output)["events"]]
        assert "execution.created" in names
        assert "execution.paused" in names
        assert "execution.resumed" in names
        assert "execution.completed" not in names

        listed = _invoke(runner, root, ["execution", "list", "--json"])
        assert listed.exit_code == 0, listed.output
        listed_ids = [row["execution_id"] for row in json.loads(listed.output)["executions"]]
        assert execution_id in listed_ids
