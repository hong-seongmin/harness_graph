#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/dev_ports.sh"
hg_load_dev_env

API_PORT="${API_PORT:-8010}"
API_BASE_URL="${HARNESSGRAPH_API_BASE_URL:-http://127.0.0.1:${API_PORT}}"

"$ROOT_DIR/scripts/seed_demo_repos.sh"

response_file="$(mktemp)"
if ! curl -fsS "$API_BASE_URL/api/health/dependencies" -o "$response_file"; then
  rm -f "$response_file"
  echo "demo-analyze error: dependency health endpoint is unavailable" >&2
  exit 1
fi
if ! uv run python - "$response_file" <<'PY'
import json
import sys
from pathlib import Path

body = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
dependencies = body.get("dependencies", {})
missing = []
for name in ("postgres", "qdrant", "neo4j"):
    status = dependencies.get(name, {}).get("status", "unknown")
    detail = dependencies.get(name, {}).get("detail")
    if status != "ok":
        suffix = f": {detail}" if detail else ""
        missing.append(f"{name}={status}{suffix}")
if missing:
    print("demo-analyze dependency error: " + "; ".join(missing), file=sys.stderr)
    print("Start local services with: make infra-up", file=sys.stderr)
    raise SystemExit(1)
PY
then
  rm -f "$response_file"
  exit 1
fi
rm -f "$response_file"

queue_analysis() {
  local repo_id="$1"
  local response_file
  response_file="$(mktemp)"
  local status
  status="$(
    curl -sS -o "$response_file" -w "%{http_code}" \
      -X POST "$API_BASE_URL/api/repos/$repo_id/analyze"
  )"

  if [ "$status" = "202" ]; then
    echo "queued analysis for $repo_id"
    cat "$response_file"
    echo
  else
    echo "failed to queue analysis for $repo_id: HTTP $status" >&2
    cat "$response_file" >&2
    rm -f "$response_file"
    return 1
  fi
  rm -f "$response_file"
}

queue_analysis "oh-my-codex"
queue_analysis "superpowers"
