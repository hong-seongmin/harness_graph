#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/dev_ports.sh"
hg_load_dev_env

API_PORT="${API_PORT:-8010}"
WEB_PORT="${WEB_PORT:-3001}"
QDRANT_HTTP_PORT="${HARNESSGRAPH_QDRANT_HTTP_PORT:-6333}"
NEO4J_HTTP_PORT="${HARNESSGRAPH_NEO4J_HTTP_PORT:-7474}"

API_BASE_URL="${HARNESSGRAPH_API_BASE_URL:-http://127.0.0.1:${API_PORT}}"
WEB_BASE_URL="${HARNESSGRAPH_WEB_BASE_URL:-http://127.0.0.1:${WEB_PORT}}"

PASS_COUNT=0
WARN_COUNT=0

section() {
  printf '\n== %s ==\n' "$1"
}

ok() {
  PASS_COUNT=$((PASS_COUNT + 1))
  printf 'ok: %s\n' "$1"
}

warn() {
  WARN_COUNT=$((WARN_COUNT + 1))
  printf 'warn: %s\n' "$1"
}

fix() {
  printf 'fix: %s\n' "$1"
}

have() {
  command -v "$1" >/dev/null 2>&1
}

check_command() {
  local name="$1"
  local install_hint="$2"
  if have "$name"; then
    ok "$name found: $($name --version 2>/dev/null | head -n 1 || printf 'version unavailable')"
  else
    warn "$name is not installed"
    fix "$install_hint"
  fi
}

check_port() {
  local label="$1"
  local url="$2"
  local fix_hint="$3"
  if have curl && curl -fsS --max-time 2 "$url" >/dev/null 2>&1; then
    ok "$label reachable at $url"
  else
    warn "$label is not reachable at $url"
    fix "$fix_hint"
  fi
}

check_api_route() {
  local label="$1"
  local route="$2"
  local fix_hint="$3"
  if ! have curl || ! have uv; then
    warn "$label cannot be checked because curl or uv is unavailable"
    fix "$fix_hint"
    return
  fi
  if curl -fsS --max-time 2 "$API_BASE_URL/openapi.json" | uv run python -c 'import json, sys; route = sys.argv[1]; schema = json.load(sys.stdin); raise SystemExit(0 if route in schema.get("paths", {}) else 1)' "$route" >/dev/null 2>&1
  then
    ok "$label exposed at $route"
  else
    warn "$label is not exposed by the running API"
    fix "$fix_hint"
  fi
}

section "Local Tools"
check_command "uv" "Install uv: https://docs.astral.sh/uv/getting-started/installation/"
check_command "pnpm" "Enable pnpm with Corepack: corepack enable && corepack prepare pnpm@10.30.3 --activate"
check_command "node" "Install Node.js 20 or newer, then run pnpm install"
check_command "curl" "Install curl with your OS package manager"

if docker compose version >/dev/null 2>&1; then
  ok "docker compose found: $(docker compose version 2>/dev/null | head -n 1)"
elif have docker-compose; then
  ok "docker-compose found: $(docker-compose version 2>/dev/null | head -n 1)"
else
  warn "Docker Compose is not available"
  fix "Install Docker Desktop or the Docker Compose plugin, then run make infra-up"
fi

section "Project Files"
if [ -f "pyproject.toml" ] && [ -f "package.json" ] && [ -f "apps/web/package.json" ]; then
  ok "project manifests found"
else
  warn "expected project manifests are missing"
  fix "Run this command from the harnessGraph repository root"
fi

if [ -d "research/repos/oh-my-codex" ]; then
  ok "research/repos/oh-my-codex exists"
else
  warn "research/repos/oh-my-codex is missing"
  fix "Fetch or clone the target repository before running the demo"
fi

if [ -d "research/repos/superpowers" ]; then
  ok "research/repos/superpowers exists"
else
  warn "research/repos/superpowers is missing"
  fix "Fetch or clone the target repository before running the demo"
fi

section "Python Package"
if have uv; then
  if uv run harnessgraph --help >/dev/null 2>&1; then
    ok "harnessgraph CLI imports"
  else
    warn "harnessgraph CLI did not import"
    fix "Run uv sync --extra dev, then retry make doctor"
  fi
  if uv run --extra api python - <<'PY' >/dev/null 2>&1
from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.main import create_app

app = create_app(Settings())
assert app.title == "harnessGraph API"
PY
  then
    ok "FastAPI app imports"
  else
    warn "FastAPI app import check failed"
    fix "Run uv sync --extra api and inspect the Python traceback with make smoke"
  fi
fi

section "Frontend Package"
if have pnpm; then
  if pnpm --dir apps/web exec next --version >/dev/null 2>&1; then
    ok "Next.js package is installed"
  else
    warn "Next.js package is not installed"
    fix "Run pnpm install"
  fi
fi

section "Local Services"
check_port "API health" "$API_BASE_URL/health" "Start the API with make api-dev"
check_api_route "timeline lanes API route" "/api/repos/{repo_id}/evolution-lanes" "Restart the API with make api-dev so the latest backend route table is loaded"
check_port "web app" "$WEB_BASE_URL/dashboard" "Start the web app with make web-dev"
check_port "Qdrant" "${HARNESSGRAPH_QDRANT_URL:-http://127.0.0.1:${QDRANT_HTTP_PORT}}/healthz" "Start infra with make infra-up"
check_port "Neo4j browser" "http://127.0.0.1:${NEO4J_HTTP_PORT}" "Start infra with make infra-up; default password is harnessgraph"

section "Environment"
printf 'HARNESSGRAPH_API_BASE_URL=%s\n' "$API_BASE_URL"
printf 'HARNESSGRAPH_WEB_BASE_URL=%s\n' "$WEB_BASE_URL"
printf 'NEXT_PUBLIC_API_BASE_URL=%s\n' "${NEXT_PUBLIC_API_BASE_URL:-$API_BASE_URL}"
printf 'NEXT_PUBLIC_WS_BASE_URL=%s\n' "${NEXT_PUBLIC_WS_BASE_URL:-ws://127.0.0.1:${API_PORT}}"
printf 'HARNESSGRAPH_REPORT_AGENT_MODE=%s\n' "${HARNESSGRAPH_REPORT_AGENT_MODE:-deterministic}"
if [ -n "${OPENAI_API_KEY:-}" ]; then
  ok "OPENAI_API_KEY is set"
else
  warn "OPENAI_API_KEY is not set"
  fix "Read-only analysis still works, but OpenAI-backed semantic search, Ask, Qdrant indexing, and live report regeneration require OPENAI_API_KEY"
fi

section "Summary"
printf 'checks passed: %s\n' "$PASS_COUNT"
printf 'warnings: %s\n' "$WARN_COUNT"
if [ "$WARN_COUNT" -gt 0 ]; then
  printf 'doctor completed with warnings; apply the fix lines above for the local flow you want to run.\n'
else
  printf 'doctor completed with no warnings.\n'
fi
