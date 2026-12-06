#!/usr/bin/env python
"""CLI commands named by issue #108: session update, state snapshot, repo impact, upstream scan."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from metagit import DEFAULT_CONFIG
from metagit.cli.main import cli

MANIFEST = """\
name: umbrella
kind: umbrella
workspace:
  projects:
    - name: alpha
      repos:
        - name: repo-one
          path: repo-one
          sync: true
    - name: beta
      repos: []
"""


def _workspace(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "src" / "repo-one"
    repo.mkdir(parents=True)
    (repo / "main.tf").write_text('module "vpc" {\n}\n', encoding="utf-8")
    manifest = tmp_path / ".metagit.yml"
    manifest.write_text(MANIFEST.replace("path: repo-one", f"path: {repo}"), encoding="utf-8")
    return manifest, repo


def _invoke(args: list[str]) -> object:
    return CliRunner().invoke(cli, ["--config", DEFAULT_CONFIG, *args])


def test_help_lists_the_missing_commands() -> None:
    session_help = _invoke(["session", "--help"])
    workspace_help = _invoke(["workspace", "--help"])
    repo_help = _invoke(["repo", "--help"])
    upstream_help = _invoke(["upstream", "--help"])
    assert session_help.exit_code == 0, session_help.output
    assert "update" in session_help.output
    assert workspace_help.exit_code == 0, workspace_help.output
    assert "state" in workspace_help.output
    assert repo_help.exit_code == 0, repo_help.output
    assert "impact" in repo_help.output
    assert upstream_help.exit_code == 0, upstream_help.output
    assert "scan" in upstream_help.output


def test_session_update_writes_beside_the_manifest(tmp_path: Path) -> None:
    manifest, _repo = _workspace(tmp_path)
    result = _invoke(
        [
            "session",
            "update",
            "-c",
            str(manifest),
            "--project",
            "alpha",
            "--agent-notes",
            "left off at the vpc module",
            "--recent-repo",
            "repo-one",
            "--json",
        ]
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["ok"] is True
    assert payload["session"]["agent_notes"] == "left off at the vpc module"
    session_file = tmp_path / ".metagit" / "sessions" / "alpha.json"
    assert session_file.is_file()
    saved = json.loads(session_file.read_text(encoding="utf-8"))
    assert saved["recent_repos"] == ["repo-one"]

    missing = _invoke(
        ["session", "update", "-c", str(manifest), "--project", "missing", "--json"],
    )
    assert missing.exit_code != 0
    assert json.loads(missing.output)["error"] == "project_not_found"


def test_context_session_update_uses_the_same_store(tmp_path: Path) -> None:
    manifest, _repo = _workspace(tmp_path)
    result = _invoke(
        [
            "context",
            "session",
            "update",
            "-c",
            str(manifest),
            "--project",
            "alpha",
            "--agent-notes",
            "via context",
            "--json",
        ]
    )
    assert result.exit_code == 0, result.output
    saved = json.loads((tmp_path / ".metagit" / "sessions" / "alpha.json").read_text(encoding="utf-8"))
    assert saved["agent_notes"] == "via context"


def test_workspace_state_snapshot_uses_sync_root_and_manifest_storage(tmp_path: Path) -> None:
    manifest, repo = _workspace(tmp_path)
    created = _invoke(
        ["workspace", "-c", str(manifest), "state", "snapshot", "--label", "end", "--include-all-projects", "--json"],
    )
    assert created.exit_code == 0, created.output
    payload = json.loads(created.output)
    snapshot_id = payload["snapshot_id"]
    snapshot_path = tmp_path / ".metagit" / "snapshots" / f"{snapshot_id}.json"
    assert snapshot_path.is_file()
    assert not (tmp_path / ".metagit" / ".metagit" / "snapshots").exists()
    names = {row["repo_name"] for row in payload["repos"]}
    assert names == {"repo-one"}
    assert Path(payload["repos"][0]["repo_path"]) == repo.resolve()

    restored = _invoke(
        ["workspace", "-c", str(manifest), "state", "restore", snapshot_id, "--json"],
    )
    assert restored.exit_code == 0, restored.output
    assert json.loads(restored.output)["ok"] is True

    missing = _invoke(
        ["workspace", "-c", str(manifest), "state", "restore", "does-not-exist", "--json"],
    )
    assert missing.exit_code != 0


def test_repo_impact_and_upstream_scan(tmp_path: Path) -> None:
    manifest, _repo = _workspace(tmp_path)
    impact = _invoke(
        ["repo", "impact", "-c", str(manifest), "--project", "alpha", "--json"],
    )
    assert impact.exit_code == 0, impact.output
    impact_payload = json.loads(impact.output)
    assert impact_payload["ok"] is True
    assert impact_payload["source_project"] == "alpha"

    unknown = _invoke(
        ["repo", "impact", "-c", str(manifest), "--project", "missing", "--json"],
    )
    assert unknown.exit_code != 0

    scan = _invoke(
        ["upstream", "scan", "-c", str(manifest), "module vpc", "--preset", "terraform", "--json"],
    )
    assert scan.exit_code == 0, scan.output
    scan_payload = json.loads(scan.output)
    assert scan_payload["ok"] is True
    assert any(row["repo_name"] == "repo-one" for row in scan_payload["hints"])
    assert scan_payload["hits"]
    assert "main.tf" in scan_payload["hits"][0]["file_path"]
