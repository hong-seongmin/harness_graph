#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [ "${1:-}" != "--confirm" ] || [ -z "${2:-}" ]; then
  echo "Usage: scripts/demo_bundle_restore.sh --confirm <bundle.tar.gz>" >&2
  echo "This replaces harnessGraph-owned Docker volumes and local derived data." >&2
  exit 2
fi

BUNDLE_ARCHIVE="$2"
if [ ! -f "$BUNDLE_ARCHIVE" ]; then
  echo "demo-bundle-restore error: bundle not found: $BUNDLE_ARCHIVE" >&2
  exit 1
fi

COMPOSE_BIN="${COMPOSE_BIN:-$(docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")}"
COMPOSE="$COMPOSE_BIN -f infra/docker-compose.app.yml"
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

container_id() {
  if $COMPOSE ps -a -q "$1" >/dev/null 2>&1; then
    $COMPOSE ps -a -q "$1"
  else
    $COMPOSE ps -q "$1"
  fi
}

volume_for() {
  local service="$1"
  local destination="$2"
  local cid
  cid="$(container_id "$service")"
  if [ -z "$cid" ]; then
    echo "demo-bundle-restore error: service '$service' container does not exist. Run make infra-up first." >&2
    return 1
  fi
  docker inspect "$cid" --format "{{range .Mounts}}{{if eq .Destination \"$destination\"}}{{.Name}}{{end}}{{end}}"
}

restore_volume() {
  local service="$1"
  local destination="$2"
  local input="$3"
  local volume
  volume="$(volume_for "$service" "$destination")"
  if [ -z "$volume" ]; then
    echo "demo-bundle-restore error: no volume mounted at $service:$destination" >&2
    return 1
  fi
  docker run --rm -v "$volume:/volume" -v "$WORK_DIR/volumes:/backup:ro" alpine:3.20 \
    sh -c "rm -rf /volume/* /volume/.[!.]* /volume/..?* 2>/dev/null || true; tar xzf /backup/$input -C /volume"
}

echo "Extracting $BUNDLE_ARCHIVE"
tar xzf "$BUNDLE_ARCHIVE" -C "$WORK_DIR"

echo "Stopping app and data services before restore..."
$COMPOSE stop api worker web postgres qdrant neo4j >/dev/null 2>&1 || true

restore_volume postgres /var/lib/postgresql/data postgres-data.tgz
restore_volume qdrant /qdrant/storage qdrant-data.tgz
restore_volume neo4j /data neo4j-data.tgz

for archive in "$WORK_DIR"/files/*.tgz; do
  [ -f "$archive" ] || continue
  tar xzf "$archive" -C "$ROOT_DIR"
done

echo "Demo bundle restored. Start services with make infra-up, then make api-dev / make worker / make web-dev."
