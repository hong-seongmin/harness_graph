#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "[smoke] backend import"
uv run --extra api python - <<'PY'
import warnings

try:
    from langchain_core._api.deprecation import LangChainPendingDeprecationWarning

    warnings.filterwarnings("ignore", category=LangChainPendingDeprecationWarning)
except ImportError:
    warnings.filterwarnings("ignore")

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.main import create_app

app = create_app(Settings())
assert app.title == "harnessGraph API"
assert any(route.path == "/health" for route in app.routes)
PY

echo "[smoke] OpenAPI export"
uv run --extra api harnessgraph api export-openapi --output "$TMP_DIR/openapi.json" >/dev/null
uv run --extra api python - "$TMP_DIR/openapi.json" <<'PY'
import json
import sys
from pathlib import Path

schema = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert schema["info"]["title"] == "harnessGraph API"
assert "/health" in schema["paths"]
assert "/api/repos" in schema["paths"]
assert "/api/repos/{repo_id}/evolution-lanes" in schema["paths"]
PY

echo "[smoke] sample graph JSON"
uv run python -m json.tool examples/graphs/omx.sample.json >/dev/null

echo "[smoke] CLI help"
uv run harnessgraph --help | grep -q "usage: harnessgraph"

echo "[smoke] research manifest"
uv run python - <<'PY'
from harnessgraph.manifest import count_sources, load_manifest

counts = count_sources(load_manifest())
assert counts.papers >= 1
assert counts.repos >= 2
assert counts.docs >= 1
PY

echo "smoke ok"
