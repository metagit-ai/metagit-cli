#!/usr/bin/env python
"""Atomic execution manifest store."""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from pathlib import Path

from metagit.core.execution.models import Execution, ensure_execution_record
from metagit.core.execution.paths import manifest_file


class ManifestStore:
    """Replace ``manifest.json`` by writing a temp file, fsyncing, and renaming."""

    def __init__(self, session_root: str, execution_id: str) -> None:
        self._path = manifest_file(session_root, execution_id)

    def save(self, execution: Execution) -> None | Exception:
        """Atomically replace the manifest with ``execution``."""
        try:
            checked = ensure_execution_record(execution.model_dump(mode="json"))
            path = self._path
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = (json.dumps(checked.model_dump(mode="json"), indent=2) + "\n").encode("utf-8")
            file_descriptor, temporary_name = tempfile.mkstemp(
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
            )
            temporary_path = Path(temporary_name)
            try:
                with os.fdopen(file_descriptor, "wb") as handle:
                    handle.write(raw)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary_path, path)
            finally:
                with contextlib.suppress(FileNotFoundError):
                    temporary_path.unlink()
            return None
        except Exception as exc:  # noqa: BLE001
            return exc

    def load(self) -> Execution | None | Exception:
        """Return the manifest, ``None`` when it is absent, or the read error."""
        try:
            if not self._path.is_file():
                return None
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return ValueError("manifest must be a JSON object")
            return Execution.model_validate(raw)
        except Exception as exc:  # noqa: BLE001
            return exc


__all__ = ["ManifestStore"]
