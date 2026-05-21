#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/dev_ports.sh"
hg_load_dev_env

choose_port() {
  local var_name="$1"
  local default_port="$2"
  local value="${!var_name:-}"
  if [ -z "$value" ]; then
    value="$(hg_find_free_port "127.0.0.1" "$default_port" 100)"
  fi
  printf '%s\n' "$value"
}

export HARNESSGRAPH_POSTGRES_PORT
export HARNESSGRAPH_QDRANT_HTTP_PORT
export HARNESSGRAPH_QDRANT_GRPC_PORT
export HARNESSGRAPH_NEO4J_HTTP_PORT
export HARNESSGRAPH_NEO4J_BOLT_PORT

HARNESSGRAPH_POSTGRES_PORT="$(choose_port HARNESSGRAPH_POSTGRES_PORT 55432)"
HARNESSGRAPH_QDRANT_HTTP_PORT="$(choose_port HARNESSGRAPH_QDRANT_HTTP_PORT 6333)"
HARNESSGRAPH_QDRANT_GRPC_PORT="$(choose_port HARNESSGRAPH_QDRANT_GRPC_PORT 6334)"
HARNESSGRAPH_NEO4J_HTTP_PORT="$(choose_port HARNESSGRAPH_NEO4J_HTTP_PORT 7474)"
HARNESSGRAPH_NEO4J_BOLT_PORT="$(choose_port HARNESSGRAPH_NEO4J_BOLT_PORT 7687)"

hg_upsert_dev_env "$HG_DEV_ENV_FILE" \
  "HARNESSGRAPH_POSTGRES_PORT=$HARNESSGRAPH_POSTGRES_PORT" \
  "HARNESSGRAPH_QDRANT_HTTP_PORT=$HARNESSGRAPH_QDRANT_HTTP_PORT" \
  "HARNESSGRAPH_QDRANT_GRPC_PORT=$HARNESSGRAPH_QDRANT_GRPC_PORT" \
  "HARNESSGRAPH_NEO4J_HTTP_PORT=$HARNESSGRAPH_NEO4J_HTTP_PORT" \
  "HARNESSGRAPH_NEO4J_BOLT_PORT=$HARNESSGRAPH_NEO4J_BOLT_PORT"

if docker compose version >/dev/null 2>&1; then
  COMPOSE_CMD=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE_CMD=(docker-compose)
else
  echo "infra-up error: Docker Compose is not installed." >&2
  exit 1
fi

echo "harnessGraph infra ports:"
echo "  postgres: $HARNESSGRAPH_POSTGRES_PORT"
echo "  qdrant http: $HARNESSGRAPH_QDRANT_HTTP_PORT"
echo "  qdrant grpc: $HARNESSGRAPH_QDRANT_GRPC_PORT"
echo "  neo4j http: $HARNESSGRAPH_NEO4J_HTTP_PORT"
echo "  neo4j bolt: $HARNESSGRAPH_NEO4J_BOLT_PORT"

"${COMPOSE_CMD[@]}" -f infra/docker-compose.app.yml up -d postgres qdrant neo4j
