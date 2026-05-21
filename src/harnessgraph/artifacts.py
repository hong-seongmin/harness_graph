from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SAFE_PART_PATTERN = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class StoredArtifact:
    artifact_id: str
    kind: str
    media_type: str
    relative_path: str
    sha256: str
    size_bytes: int


class ArtifactStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def write_json(self, kind: str, payload: Any, *, repo_id: str | None = None, run_id: str | None = None) -> StoredArtifact:
        content = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8") + b"\n"
        return self._write_bytes(
            kind=kind,
            suffix=".json",
            media_type="application/json",
            content=content,
            repo_id=repo_id,
            run_id=run_id,
        )

    def write_markdown(self, kind: str, markdown: str, *, repo_id: str | None = None, run_id: str | None = None) -> StoredArtifact:
        content = markdown.encode("utf-8")
        if not content.endswith(b"\n"):
            content += b"\n"
        return self._write_bytes(
            kind=kind,
            suffix=".md",
            media_type="text/markdown",
            content=content,
            repo_id=repo_id,
            run_id=run_id,
        )

    def read_text(self, relative_path: str) -> str:
        path = self.resolve(relative_path)
        return path.read_text(encoding="utf-8")

    def read_json(self, relative_path: str) -> Any:
        return json.loads(self.read_text(relative_path))

    def resolve(self, relative_path: str) -> Path:
        candidate = (self.root / relative_path).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError(f"Artifact path escapes root: {relative_path}")
        return candidate

    def _write_bytes(
        self,
        *,
        kind: str,
        suffix: str,
        media_type: str,
        content: bytes,
        repo_id: str | None,
        run_id: str | None,
    ) -> StoredArtifact:
        artifact_id = uuid.uuid4().hex
        relative_path = self._relative_path(kind=kind, artifact_id=artifact_id, suffix=suffix, repo_id=repo_id, run_id=run_id)
        path = self.resolve(relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return StoredArtifact(
            artifact_id=artifact_id,
            kind=kind,
            media_type=media_type,
            relative_path=relative_path,
            sha256=hashlib.sha256(content).hexdigest(),
            size_bytes=len(content),
        )

    def _relative_path(self, *, kind: str, artifact_id: str, suffix: str, repo_id: str | None, run_id: str | None) -> str:
        safe_kind = _safe_part(kind)
        if run_id:
            return f"runs/{_safe_part(run_id)}/{safe_kind}/{artifact_id}{suffix}"
        if repo_id:
            return f"repos/{_safe_part(repo_id)}/{safe_kind}/{artifact_id}{suffix}"
        return f"artifacts/{safe_kind}/{artifact_id}{suffix}"


def _safe_part(value: str) -> str:
    safe = SAFE_PART_PATTERN.sub("-", value.strip()).strip("-")
    if not safe:
        raise ValueError("Artifact path component must not be empty.")
    return safe
