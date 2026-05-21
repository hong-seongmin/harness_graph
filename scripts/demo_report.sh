#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/dev_ports.sh"
hg_load_dev_env

API_PORT="${API_PORT:-8010}"
API_BASE_URL="${HARNESSGRAPH_API_BASE_URL:-http://127.0.0.1:${API_PORT}}"

require_api() {
  if ! curl -fsS "$API_BASE_URL/health" >/dev/null; then
    echo "demo-report error: API is not reachable at $API_BASE_URL" >&2
    echo "Start it with: make api-dev" >&2
    exit 1
  fi
}

require_dependencies() {
  local response_file
  response_file="$(mktemp)"
  if ! curl -fsS "$API_BASE_URL/api/health/dependencies" -o "$response_file"; then
    rm -f "$response_file"
    echo "demo-report error: dependency health endpoint is unavailable" >&2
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
    print("demo-report dependency error: " + "; ".join(missing), file=sys.stderr)
    print("Start local services with: make infra-up", file=sys.stderr)
    raise SystemExit(1)
PY
  then
    rm -f "$response_file"
    exit 1
  fi
  rm -f "$response_file"
}

post_report() {
  local label="$1"
  local path="$2"
  local payload="$3"
  local response_file
  response_file="$(mktemp)"

  local status
  status="$(
    curl -sS -o "$response_file" -w "%{http_code}" \
      -X POST "$API_BASE_URL$path" \
      -H "content-type: application/json" \
      --data "$payload"
  )"

  if [ "$status" != "200" ]; then
    echo "demo-report error: failed to generate $label: HTTP $status" >&2
    cat "$response_file" >&2
    rm -f "$response_file"
    return 1
  fi

  uv run python - "$label" "$response_file" <<'PY'
import json
import sys
from pathlib import Path

label = sys.argv[1]
body = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
print(f"{label}: {body['status']} report={body['report_id']} artifact={body['artifact_id']} evidence_check={body['evidence_check_artifact_id']}")
PY
  rm -f "$response_file"
}

require_api
require_dependencies

post_report \
  "repo teardown oh-my-codex" \
  "/api/reports/generate" \
  '{"report_type":"repo_teardown","repo_ids":["oh-my-codex"],"title":"Oh My Codex Teardown"}'

post_report \
  "repo teardown superpowers" \
  "/api/reports/generate" \
  '{"report_type":"repo_teardown","repo_ids":["superpowers"],"title":"Superpowers Teardown"}'

post_report \
  "comparison oh-my-codex vs superpowers" \
  "/api/compare" \
  '{"repo_ids":["oh-my-codex","superpowers"],"title":"OMX vs Superpowers"}'
