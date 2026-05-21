from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.manifest import find_project_root


class EmbeddingCache:
    def __init__(self, root: str | Path | None = None) -> None:
        resolved = root or os.environ.get("HARNESSGRAPH_EMBEDDING_CACHE_ROOT")
        self.root = Path(resolved).expanduser().resolve() if resolved else find_project_root() / "data" / "embedding-cache"

    def get(self, key: str) -> list[float] | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        vector = payload.get("vector") if isinstance(payload, dict) else None
        if not isinstance(vector, list) or not all(isinstance(value, int | float) for value in vector):
            return None
        return [float(value) for value in vector]

    def set(self, key: str, vector: list[float], metadata: dict[str, Any]) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema_version": 1, "metadata": metadata, "vector": vector}
        path.write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True), encoding="utf-8")

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"


def cache_key(*, provider: EmbeddingProvider, text_hash: str, purpose: str = "document") -> str:
    provider_name = str(getattr(provider, "provider_name", provider.__class__.__name__))
    model = str(getattr(provider, "model", provider.__class__.__name__))
    material = f"{purpose}\0{provider_name}\0{model}\0{provider.dimension}\0{text_hash}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
