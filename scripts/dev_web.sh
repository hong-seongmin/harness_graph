#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

WEB_HOST_WAS_SET="${WEB_HOST+x}"
WEB_HOST_VALUE="${WEB_HOST-}"
WEB_PORT_WAS_SET="${WEB_PORT+x}"
WEB_PORT_VALUE="${WEB_PORT-}"

# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/dev_ports.sh"
hg_load_dev_env
if [ -n "$WEB_HOST_WAS_SET" ]; then
  WEB_HOST="$WEB_HOST_VALUE"
fi
if [ -n "$WEB_PORT_WAS_SET" ]; then
  WEB_PORT="$WEB_PORT_VALUE"
fi

WEB_HOST="${WEB_HOST:-127.0.0.1}"
WEB_PUBLIC_HOST="$(hg_url_host_for_bind "$WEB_HOST")"
API_PUBLIC_HOST="${HARNESSGRAPH_PUBLIC_HOST:-$WEB_PUBLIC_HOST}"
API_PORT="${API_PORT:-8010}"

if [ "${HARNESSGRAPH_WEB_DEV_ALLOW_SECONDARY:-0}" != "1" ]; then
  EXISTING_WEB_PORT="$(hg_python - "$ROOT_DIR/apps/web" <<'PY'
from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

app_root = Path(sys.argv[1]).resolve()
for proc in Path("/proc").iterdir():
    if not proc.name.isdigit():
        continue
    try:
        cwd = Path(os.readlink(proc / "cwd")).resolve()
        if cwd != app_root:
            continue
        raw_cmdline = (proc / "cmdline").read_bytes()
    except (FileNotFoundError, OSError, PermissionError):
        continue
    cmdline = raw_cmdline.replace(b"\0", b" ").decode(errors="ignore")
    if "next" not in cmdline or " dev" not in cmdline:
        continue
    try:
        parts = shlex.split(cmdline)
    except ValueError:
        parts = cmdline.split()
    for index, part in enumerate(parts):
        if part == "--port" and index + 1 < len(parts):
            print(parts[index + 1])
            raise SystemExit(0)
        if part.startswith("--port="):
            print(part.split("=", 1)[1])
            raise SystemExit(0)
    print("")
    raise SystemExit(0)
PY
)"
  if [ -n "$EXISTING_WEB_PORT" ]; then
    EXISTING_WEB_URL="http://${WEB_PUBLIC_HOST}:${EXISTING_WEB_PORT}"
    hg_upsert_dev_env "$HG_DEV_ENV_FILE" \
      "WEB_HOST=$WEB_HOST" \
      "WEB_PORT=$EXISTING_WEB_PORT" \
      "HARNESSGRAPH_WEB_BASE_URL=$EXISTING_WEB_URL"
    echo "Web dev is already running for apps/web at $EXISTING_WEB_URL"
    echo "Stop that server before starting another, or set HARNESSGRAPH_WEB_DEV_ALLOW_SECONDARY=1 for an isolated secondary dev server."
    exit 0
  fi
fi

REQUESTED_WEB_PORT="${WEB_PORT:-3001}"
WEB_PORT="$(hg_find_free_port "$WEB_HOST" "$REQUESTED_WEB_PORT" 100)"
if [ "$WEB_PORT" != "$REQUESTED_WEB_PORT" ]; then
  echo "Web port $REQUESTED_WEB_PORT is busy; using $WEB_PORT instead." >&2
fi

export WEB_HOST
export WEB_PORT
USE_ISOLATED_DIST=0
if [ "${HARNESSGRAPH_WEB_DEV_ALLOW_SECONDARY:-0}" = "1" ] || [ "${HARNESSGRAPH_WEB_DEV_ISOLATED_DIST:-0}" = "1" ] || [ -n "${HARNESSGRAPH_NEXT_DIST_DIR_OVERRIDE:-}" ]; then
  USE_ISOLATED_DIST=1
fi
if [ "$USE_ISOLATED_DIST" = "1" ]; then
  export HARNESSGRAPH_NEXT_DIST_DIR="${HARNESSGRAPH_NEXT_DIST_DIR_OVERRIDE:-.next-dev-${WEB_PORT}}"
  export HARNESSGRAPH_NEXT_TSCONFIG_PATH="${HARNESSGRAPH_NEXT_TSCONFIG_PATH_OVERRIDE:-.tsconfig-dev-${WEB_PORT}.json}"
else
  export HARNESSGRAPH_NEXT_DIST_DIR=""
  export HARNESSGRAPH_NEXT_TSCONFIG_PATH=""
fi
export HARNESSGRAPH_NEXT_ALLOWED_DEV_ORIGINS="${HARNESSGRAPH_NEXT_ALLOWED_DEV_ORIGINS_OVERRIDE:-${WEB_PUBLIC_HOST}}"
export NEXT_PUBLIC_API_BASE_URL="${NEXT_PUBLIC_API_BASE_URL_OVERRIDE:-${HARNESSGRAPH_API_BASE_URL:-http://${API_PUBLIC_HOST}:${API_PORT}}}"
export NEXT_PUBLIC_WS_BASE_URL="${NEXT_PUBLIC_WS_BASE_URL_OVERRIDE:-ws://${API_PUBLIC_HOST}:${API_PORT}}"
export HARNESSGRAPH_WEB_BASE_URL="${HARNESSGRAPH_WEB_BASE_URL_OVERRIDE:-http://${WEB_PUBLIC_HOST}:${WEB_PORT}}"

hg_upsert_dev_env "$HG_DEV_ENV_FILE" \
  "WEB_HOST=$WEB_HOST" \
  "WEB_PORT=$WEB_PORT" \
  "HARNESSGRAPH_NEXT_DIST_DIR=$HARNESSGRAPH_NEXT_DIST_DIR" \
  "HARNESSGRAPH_NEXT_TSCONFIG_PATH=$HARNESSGRAPH_NEXT_TSCONFIG_PATH" \
  "HARNESSGRAPH_NEXT_ALLOWED_DEV_ORIGINS=$HARNESSGRAPH_NEXT_ALLOWED_DEV_ORIGINS" \
  "HARNESSGRAPH_WEB_BASE_URL=$HARNESSGRAPH_WEB_BASE_URL" \
  "NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL" \
  "NEXT_PUBLIC_WS_BASE_URL=$NEXT_PUBLIC_WS_BASE_URL"

if [ ! -d node_modules ]; then
  pnpm install
fi

if [ -n "$HARNESSGRAPH_NEXT_DIST_DIR" ]; then
  hg_python - "$ROOT_DIR/apps/web/$HARNESSGRAPH_NEXT_TSCONFIG_PATH" "$HARNESSGRAPH_NEXT_DIST_DIR" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
dist_dir = sys.argv[2].rstrip("/")
payload = {
    "extends": "./tsconfig.json",
    "compilerOptions": {"plugins": [{"name": "next"}]},
    "include": [
        "next-env.d.ts",
        "**/*.ts",
        "**/*.tsx",
        f"{dist_dir}/types/**/*.ts",
    ],
    "exclude": ["node_modules"],
}
path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
PY
fi

echo "Web binding on http://${WEB_HOST}:${WEB_PORT}"
echo "Web browser URL: $HARNESSGRAPH_WEB_BASE_URL"
echo "Web API base URL: $NEXT_PUBLIC_API_BASE_URL"
if [ -n "$HARNESSGRAPH_NEXT_DIST_DIR" ]; then
  echo "Web Next dist dir: apps/web/$HARNESSGRAPH_NEXT_DIST_DIR"
  echo "Web Next tsconfig: apps/web/$HARNESSGRAPH_NEXT_TSCONFIG_PATH"
else
  echo "Web Next dist dir: apps/web/.next"
fi
echo "Web allowed dev origins: $HARNESSGRAPH_NEXT_ALLOWED_DEV_ORIGINS"
exec pnpm --dir apps/web exec next dev \
  --hostname "$WEB_HOST" \
  --port "$WEB_PORT"
