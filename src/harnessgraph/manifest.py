from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MANIFEST_RELATIVE_PATH = Path("research/sources.json")


@dataclass(frozen=True)
class SourceCounts:
    papers: int
    repos: int
    docs: int


def find_project_root(start: Path | None = None) -> Path:
    """Find the nearest project root containing the research source manifest."""
    env_root = os.environ.get("HARNESSGRAPH_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()

    candidates: list[Path] = []
    if start is not None:
        candidates.append(start.resolve())
    candidates.append(Path.cwd().resolve())
    candidates.append(Path(__file__).resolve())

    for candidate in candidates:
        base = candidate if candidate.is_dir() else candidate.parent
        for parent in (base, *base.parents):
            if (parent / MANIFEST_RELATIVE_PATH).is_file():
                return parent

    return Path.cwd().resolve()


def default_manifest_path() -> Path:
    return find_project_root() / MANIFEST_RELATIVE_PATH


def load_manifest(path: str | Path | None = None) -> dict[str, Any]:
    manifest_path = Path(path).expanduser() if path is not None else default_manifest_path()
    with manifest_path.open(encoding="utf-8") as handle:
        manifest = json.load(handle)

    if not isinstance(manifest, dict):
        raise ValueError(f"Manifest must be a JSON object: {manifest_path}")

    for key in ("papers", "repos", "docs"):
        value = manifest.get(key, [])
        if not isinstance(value, list):
            raise ValueError(f"Manifest field must be a list: {key}")

    return manifest


def count_sources(manifest: dict[str, Any]) -> SourceCounts:
    return SourceCounts(
        papers=len(manifest.get("papers", [])),
        repos=len(manifest.get("repos", [])),
        docs=len(manifest.get("docs", [])),
    )
