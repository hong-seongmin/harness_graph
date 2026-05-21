#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/dev_ports.sh"
hg_load_dev_env

API_PORT="${API_PORT:-8010}"
API_BASE_URL="${HARNESSGRAPH_API_BASE_URL:-http://127.0.0.1:${API_PORT}}"

register_repo() {
  local repo_id="$1"
  local display_name="$2"
  local relative_path="$3"
  local upstream_url="$4"
  local local_path="$ROOT_DIR/$relative_path"

  if [ ! -d "$local_path" ]; then
    echo "missing demo repository path: $local_path" >&2
    return 1
  fi

  local payload
  payload="$(uv run python - "$repo_id" "$display_name" "$local_path" "$upstream_url" <<'PY'
import json
import sys

repo_id, display_name, local_path, upstream_url = sys.argv[1:5]
print(json.dumps({
    "repo_id": repo_id,
    "display_name": display_name,
    "local_path": local_path,
    "upstream_url": upstream_url,
}))
PY
)"

  local response_file
  response_file="$(mktemp)"
  local status
  status="$(
    curl -sS -o "$response_file" -w "%{http_code}" \
      -X POST "$API_BASE_URL/api/repos" \
      -H "content-type: application/json" \
      --data "$payload"
  )"

  if [ "$status" = "201" ] || [ "$status" = "200" ]; then
    echo "registered $repo_id"
  elif [ "$status" = "409" ]; then
    echo "already registered $repo_id"
  else
    echo "failed to register $repo_id: HTTP $status" >&2
    cat "$response_file" >&2
    rm -f "$response_file"
    return 1
  fi
  rm -f "$response_file"
}

if ! curl -fsS "$API_BASE_URL/health" >/dev/null; then
  echo "demo-seed error: API is not reachable at $API_BASE_URL" >&2
  echo "Start it with: make api-dev" >&2
  exit 1
fi

register_repo "oh-my-codex" "Oh My Codex" "research/repos/oh-my-codex" "https://github.com/Yeachan-Heo/oh-my-codex"
register_repo "superpowers" "Superpowers" "research/repos/superpowers" "https://github.com/obra/superpowers"
