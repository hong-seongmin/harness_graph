#!/usr/bin/env bash

HG_DEV_ENV_FILE="${HG_DEV_ENV_FILE:-.harnessgraph-dev.env}"

hg_load_dev_env() {
  if [ -f "$HG_DEV_ENV_FILE" ]; then
    set -a
    # shellcheck disable=SC1090
    . "$HG_DEV_ENV_FILE"
    set +a
  fi
  if [ -f ".env" ]; then
    set -a
    # shellcheck disable=SC1091
    . ".env"
    set +a
  fi
}

hg_configure_ai_defaults() {
  export HARNESSGRAPH_OPENAI_EMBEDDING_MODEL="${HARNESSGRAPH_OPENAI_EMBEDDING_MODEL:-text-embedding-3-small}"
  export HARNESSGRAPH_OPENAI_EMBEDDING_DIM="${HARNESSGRAPH_OPENAI_EMBEDDING_DIM:-1536}"
  if [ -n "${OPENAI_API_KEY:-}" ]; then
    if [ "${HARNESSGRAPH_LLM_PROVIDER:-}" = "disabled" ] && [ "${HARNESSGRAPH_KEEP_LLM_DISABLED:-0}" != "1" ]; then
      export HARNESSGRAPH_LLM_PROVIDER="openai"
    fi
    if [ "${HARNESSGRAPH_REPORT_AGENT_MODE:-}" = "deterministic" ] && [ "${HARNESSGRAPH_KEEP_DETERMINISTIC_REPORTS:-0}" != "1" ]; then
      export HARNESSGRAPH_REPORT_AGENT_MODE="deepagents"
    fi
    if [ -z "${HARNESSGRAPH_LLM_TIMEOUT_MS:-}" ] || [ "${HARNESSGRAPH_LLM_TIMEOUT_MS:-}" = "3000" ] || [ "${HARNESSGRAPH_LLM_TIMEOUT_MS:-}" = "10000" ]; then
      export HARNESSGRAPH_LLM_TIMEOUT_MS="30000"
    fi
    export HARNESSGRAPH_EMBEDDING_PROVIDER="${HARNESSGRAPH_EMBEDDING_PROVIDER:-openai}"
    export HARNESSGRAPH_LLM_PROVIDER="${HARNESSGRAPH_LLM_PROVIDER:-openai}"
    export HARNESSGRAPH_LLM_MODEL="${HARNESSGRAPH_LLM_MODEL:-gpt-5-nano}"
    export HARNESSGRAPH_LLM_CLASSIFIER_ENABLED="${HARNESSGRAPH_LLM_CLASSIFIER_ENABLED:-1}"
    export HARNESSGRAPH_REPORT_AGENT_MODE="${HARNESSGRAPH_REPORT_AGENT_MODE:-deepagents}"
    export HARNESSGRAPH_REPORT_MODEL="${HARNESSGRAPH_REPORT_MODEL:-gpt-5-nano}"
    export HARNESSGRAPH_SURFACE_MODEL="${HARNESSGRAPH_SURFACE_MODEL:-gpt-5-nano}"
    export HARNESSGRAPH_BEHAVIOR_MODEL="${HARNESSGRAPH_BEHAVIOR_MODEL:-gpt-5-mini}"
    export HARNESSGRAPH_IMPLICATION_MODEL="${HARNESSGRAPH_IMPLICATION_MODEL:-gpt-5-mini}"
    export HARNESSGRAPH_WRITER_MODEL="${HARNESSGRAPH_WRITER_MODEL:-gpt-5-mini}"
    export HARNESSGRAPH_CHECKER_MODEL="${HARNESSGRAPH_CHECKER_MODEL:-gpt-5-nano}"
    export HARNESSGRAPH_REPORT_CRITIC_MODEL="${HARNESSGRAPH_REPORT_CRITIC_MODEL:-gpt-5-mini}"
    export HARNESSGRAPH_REPORT_SECONDARY_MODEL="${HARNESSGRAPH_REPORT_SECONDARY_MODEL:-gpt-4.1-nano}"
    export HARNESSGRAPH_REPORT_MAX_REFINEMENT_ROUNDS="${HARNESSGRAPH_REPORT_MAX_REFINEMENT_ROUNDS:-2}"
  else
    export HARNESSGRAPH_EMBEDDING_PROVIDER="${HARNESSGRAPH_EMBEDDING_PROVIDER:-openai}"
    export HARNESSGRAPH_REPORT_AGENT_MODE="${HARNESSGRAPH_REPORT_AGENT_MODE:-deterministic}"
    export HARNESSGRAPH_LLM_PROVIDER="${HARNESSGRAPH_LLM_PROVIDER:-disabled}"
    export HARNESSGRAPH_LLM_MODEL="${HARNESSGRAPH_LLM_MODEL:-gpt-5-nano}"
    export HARNESSGRAPH_LLM_CLASSIFIER_ENABLED="${HARNESSGRAPH_LLM_CLASSIFIER_ENABLED:-0}"
    export HARNESSGRAPH_LLM_TIMEOUT_MS="${HARNESSGRAPH_LLM_TIMEOUT_MS:-3000}"
  fi
  export HARNESSGRAPH_LLM_POLISH_ENABLED="${HARNESSGRAPH_LLM_POLISH_ENABLED:-0}"
}

hg_python() {
  if command -v python3 >/dev/null 2>&1; then
    python3 "$@"
  elif command -v uv >/dev/null 2>&1; then
    uv run python "$@"
  else
    echo "harnessGraph dev error: python3 or uv is required for port checks." >&2
    return 1
  fi
}

hg_find_free_port() {
  local host="$1"
  local start_port="$2"
  local attempts="${3:-100}"
  hg_python - "$host" "$start_port" "$attempts" <<'PY'
import socket
import sys

host = sys.argv[1]
start = int(sys.argv[2])
attempts = int(sys.argv[3])

for port in range(start, start + attempts):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            continue
        print(port)
        raise SystemExit(0)

print(f"No free port found from {start} to {start + attempts - 1} on {host}.", file=sys.stderr)
raise SystemExit(1)
PY
}

hg_detect_public_host() {
  hg_python - <<'PY'
import socket

try:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect(("8.8.8.8", 80))
        print(sock.getsockname()[0])
except OSError:
    print("127.0.0.1")
PY
}

hg_url_host_for_bind() {
  local bind_host="$1"
  if [ -n "${HARNESSGRAPH_PUBLIC_HOST:-}" ]; then
    printf '%s\n' "$HARNESSGRAPH_PUBLIC_HOST"
    return 0
  fi
  case "$bind_host" in
    0.0.0.0|"::")
      hg_detect_public_host
      ;;
    *)
      printf '%s\n' "$bind_host"
      ;;
  esac
}

hg_upsert_dev_env() {
  local file="$1"
  shift
  hg_python - "$file" "$@" <<'PY'
from __future__ import annotations

import sys
from pathlib import Path

path = Path(sys.argv[1])
updates = dict(arg.split("=", 1) for arg in sys.argv[2:])
lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
seen: set[str] = set()
next_lines: list[str] = []

for line in lines:
    if not line or line.lstrip().startswith("#") or "=" not in line:
        next_lines.append(line)
        continue
    key, _value = line.split("=", 1)
    if key in updates:
        next_lines.append(f"{key}={updates[key]}")
        seen.add(key)
    else:
        next_lines.append(line)

for key, value in updates.items():
    if key not in seen:
        next_lines.append(f"{key}={value}")

path.write_text("\n".join(next_lines).rstrip() + "\n", encoding="utf-8")
PY
}

hg_cors_origins() {
  local start="${1:-3000}"
  local end="${2:-3099}"
  local public_host
  public_host="$(hg_detect_public_host)"
  hg_python - "$start" "$end" "$public_host" <<'PY'
import sys

start = int(sys.argv[1])
end = int(sys.argv[2])
public_host = sys.argv[3]
hosts = ["localhost", "127.0.0.1", "0.0.0.0"]
if public_host not in hosts:
    hosts.append(public_host)

origins = [f"http://{host}:{port}" for port in range(start, end + 1) for host in hosts]
print(",".join(origins))
PY
}
