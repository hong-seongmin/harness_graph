#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

COMPOSE_BIN="${COMPOSE_BIN:-$(docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")}"
COMPOSE="$COMPOSE_BIN -f infra/docker-compose.app.yml"
BUNDLE_DIR="${1:-dist/demo-bundle}"

mkdir -p "$BUNDLE_DIR/volumes" "$BUNDLE_DIR/files"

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
    echo "demo-bundle-build error: service '$service' container does not exist. Run make infra-up first." >&2
    return 1
  fi
  docker inspect "$cid" --format "{{range .Mounts}}{{if eq .Destination \"$destination\"}}{{.Name}}{{end}}{{end}}"
}

archive_volume() {
  local service="$1"
  local destination="$2"
  local output="$3"
  local volume
  volume="$(volume_for "$service" "$destination")"
  if [ -z "$volume" ]; then
    echo "demo-bundle-build error: no volume mounted at $service:$destination" >&2
    return 1
  fi
  docker run --rm -v "$volume:/volume:ro" -v "$PWD/$BUNDLE_DIR/volumes:/backup" alpine:3.20 \
    tar czf "/backup/$output" -C /volume .
}

echo "Building demo bundle in $BUNDLE_DIR"
echo "Pausing app containers for a consistent bundle..."
$COMPOSE stop api worker web >/dev/null 2>&1 || true

archive_volume postgres /var/lib/postgresql/data postgres-data.tgz
archive_volume qdrant /qdrant/storage qdrant-data.tgz
archive_volume neo4j /data neo4j-data.tgz

for path in data/artifacts data/repos reports; do
  if [ -d "$path" ]; then
    tar czf "$BUNDLE_DIR/files/${path//\//__}.tgz" "$path"
  fi
done

cat >"$BUNDLE_DIR/manifest.json" <<JSON
{
  "schema_version": 1,
  "description": "harnessGraph demo seed bundle: Postgres, Qdrant, Neo4j, artifact store, reports, and managed repo cache.",
  "created_by": "scripts/demo_bundle_build.sh"
}
JSON

tar czf "$BUNDLE_DIR.tar.gz" -C "$BUNDLE_DIR" .
echo "Demo bundle written to $BUNDLE_DIR.tar.gz"
