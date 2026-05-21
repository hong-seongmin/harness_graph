#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/dev_ports.sh"
hg_load_dev_env

API_PORT="${API_PORT:-8010}"
API_BASE_URL="${HARNESSGRAPH_API_BASE_URL:-http://127.0.0.1:${API_PORT}}"
QDRANT_HTTP_PORT="${HARNESSGRAPH_QDRANT_HTTP_PORT:-6333}"

if [ -z "${OPENAI_API_KEY:-}" ]; then
  echo "e2e-openai-demo error: OPENAI_API_KEY is not set." >&2
  echo "Add it to .env, then run: make openai-demo-env" >&2
  exit 1
fi

if ! curl -fsS "$API_BASE_URL/health" >/dev/null; then
  echo "e2e-openai-demo error: API is not reachable at $API_BASE_URL" >&2
  echo "Start or restart it with: make api-dev" >&2
  exit 1
fi

./scripts/seed_demo_repos.sh >/dev/null

export HARNESSGRAPH_API_BASE_URL="$API_BASE_URL"
export HARNESSGRAPH_QDRANT_URL="${HARNESSGRAPH_QDRANT_URL:-http://localhost:${QDRANT_HTTP_PORT}}"
export HARNESSGRAPH_QDRANT_COLLECTION_PREFIX="${HARNESSGRAPH_QDRANT_COLLECTION_PREFIX:-harnessgraph}"
export HARNESSGRAPH_OPENAI_EMBEDDING_MODEL="${HARNESSGRAPH_OPENAI_EMBEDDING_MODEL:-text-embedding-3-small}"
export HARNESSGRAPH_LLM_MODEL="${HARNESSGRAPH_LLM_MODEL:-gpt-5-nano}"
export HARNESSGRAPH_REPORT_MODEL="${HARNESSGRAPH_REPORT_MODEL:-gpt-5-nano}"
export HARNESSGRAPH_SURFACE_MODEL="${HARNESSGRAPH_SURFACE_MODEL:-gpt-5-nano}"
export HARNESSGRAPH_BEHAVIOR_MODEL="${HARNESSGRAPH_BEHAVIOR_MODEL:-gpt-5-mini}"
export HARNESSGRAPH_IMPLICATION_MODEL="${HARNESSGRAPH_IMPLICATION_MODEL:-gpt-5-mini}"
export HARNESSGRAPH_WRITER_MODEL="${HARNESSGRAPH_WRITER_MODEL:-gpt-5-mini}"
export HARNESSGRAPH_CHECKER_MODEL="${HARNESSGRAPH_CHECKER_MODEL:-gpt-5-nano}"
export HARNESSGRAPH_REPORT_CRITIC_MODEL="${HARNESSGRAPH_REPORT_CRITIC_MODEL:-gpt-5-mini}"

uv run --extra api python - <<'PY'
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

from qdrant_client import QdrantClient

API_BASE_URL = os.environ["HARNESSGRAPH_API_BASE_URL"].rstrip("/")
QDRANT_URL = os.environ["HARNESSGRAPH_QDRANT_URL"]
COLLECTION_PREFIX = os.environ["HARNESSGRAPH_QDRANT_COLLECTION_PREFIX"]
EMBEDDING_MODEL = os.environ["HARNESSGRAPH_OPENAI_EMBEDDING_MODEL"]
LLM_MODEL = os.environ["HARNESSGRAPH_LLM_MODEL"]
REPORT_MODEL = os.environ["HARNESSGRAPH_REPORT_MODEL"]
SURFACE_MODEL = os.environ["HARNESSGRAPH_SURFACE_MODEL"]
BEHAVIOR_MODEL = os.environ["HARNESSGRAPH_BEHAVIOR_MODEL"]
IMPLICATION_MODEL = os.environ["HARNESSGRAPH_IMPLICATION_MODEL"]
WRITER_MODEL = os.environ["HARNESSGRAPH_WRITER_MODEL"]
CHECKER_MODEL = os.environ["HARNESSGRAPH_CHECKER_MODEL"]
REPORT_CRITIC_MODEL = os.environ["HARNESSGRAPH_REPORT_CRITIC_MODEL"]
REPOS = ("oh-my-codex", "superpowers")
SEARCH_QUERIES = ("review gate", "durable state", "planning workflow", "subagent delegation", "TDD")


def request_json(method: str, path: str, payload: dict[str, Any] | None = None, *, timeout: int = 60) -> dict[str, Any]:
    data = json.dumps(payload or {}).encode("utf-8") if method != "GET" else None
    request = urllib.request.Request(
        f"{API_BASE_URL}{path}",
        data=data,
        method=method,
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {path} failed with HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"{method} {path} failed: {exc}") from exc


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def collection_name(repo_id: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in {"_", "-"} else "_" for ch in repo_id)
    return f"{COLLECTION_PREFIX}_{safe}_chunks"


def vector_size(info: Any) -> int | None:
    vectors = getattr(getattr(info, "config", None), "params", None)
    vectors = getattr(vectors, "vectors", None)
    if hasattr(vectors, "size"):
        return int(vectors.size)
    if isinstance(vectors, dict):
        for value in vectors.values():
            if hasattr(value, "size"):
                return int(value.size)
            if isinstance(value, dict) and "size" in value:
                return int(value["size"])
    return None


def verify_model_access() -> None:
    if os.environ.get("HARNESSGRAPH_SKIP_OPENAI_MODEL_CHECK") == "1":
        print("[openai] model access check skipped")
        return
    request = urllib.request.Request(
        "https://api.openai.com/v1/models",
        headers={"authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        models = json.loads(response.read().decode("utf-8"))
    ids = {item.get("id") for item in models.get("data", []) if isinstance(item, dict)}
    required_models = (
        EMBEDDING_MODEL,
        LLM_MODEL,
        REPORT_MODEL,
        SURFACE_MODEL,
        BEHAVIOR_MODEL,
        IMPLICATION_MODEL,
        WRITER_MODEL,
        CHECKER_MODEL,
        REPORT_CRITIC_MODEL,
    )
    missing = [model for model in required_models if model not in ids]
    assert_true(not missing, f"OpenAI key cannot list required model(s): {', '.join(missing)}")
    print(f"[openai] model access ok: {', '.join(dict.fromkeys(required_models))}")


def verify_health() -> None:
    body = request_json("GET", "/api/health/dependencies")
    deps = body.get("dependencies", {})
    embedding_detail = str(deps.get("embedding_provider", {}).get("detail", ""))
    llm_detail = str(deps.get("llm_provider", {}).get("detail", ""))
    report_detail = str(deps.get("report_agent", {}).get("detail", ""))
    assert_true(deps.get("embedding_provider", {}).get("status") == "ok", f"embedding provider is not ok: {deps.get('embedding_provider')}")
    assert_true(f"openai:{EMBEDDING_MODEL}" in embedding_detail, f"API is not using {EMBEDDING_MODEL}: {embedding_detail}")
    assert_true(deps.get("llm_provider", {}).get("status") == "ok", f"LLM provider is not ok: {deps.get('llm_provider')}")
    assert_true(f"openai:{LLM_MODEL}" in llm_detail, f"API is not using {LLM_MODEL}: {llm_detail}")
    assert_true(deps.get("report_agent", {}).get("status") == "ok", f"report agent is not ok: {deps.get('report_agent')}")
    assert_true(f"deepagents:{REPORT_MODEL}" in report_detail, f"report agent is not using {REPORT_MODEL}: {report_detail}")
    assert_true(f"critic:{REPORT_CRITIC_MODEL}" in report_detail, f"report critic is not using {REPORT_CRITIC_MODEL}: {report_detail}")
    for expected in (
        f"surface:{SURFACE_MODEL}",
        f"behavior:{BEHAVIOR_MODEL}",
        f"implication:{IMPLICATION_MODEL}",
        f"writer:{WRITER_MODEL}",
        f"checker:{CHECKER_MODEL}",
    ):
        assert_true(expected in report_detail, f"report route missing {expected}: {report_detail}")
    print("[health] API is using OpenAI embeddings, Ask classifier, and DeepAgents report model")


def index_and_verify_qdrant() -> None:
    for repo_id in REPOS:
        body = request_json("POST", f"/api/repos/{repo_id}/index/qdrant", timeout=900)
        assert_true(body.get("chunk_count", 0) > 0, f"{repo_id} indexed no chunks: {body}")
        print(f"[qdrant] {repo_id}: indexed {body['chunk_count']} chunks into {body['collection_name']}")
    client = QdrantClient(url=QDRANT_URL)
    for repo_id in REPOS:
        name = collection_name(repo_id)
        size = vector_size(client.get_collection(name))
        assert_true(size == 1536, f"{name} vector size is {size}, expected 1536")
        print(f"[qdrant] {name}: vector size {size}")


def verify_search() -> None:
    for repo_id in REPOS:
        for query in SEARCH_QUERIES:
            body = request_json("POST", "/api/search/semantic", {"repo_id": repo_id, "query": query, "mode": "hybrid", "limit": 5}, timeout=120)
            hits = body.get("hits", [])
            assert_true(bool(hits), f"{repo_id} semantic search returned no hits for {query!r}")
            first = hits[0]
            required = ["repo_id", "path", "line_start", "line_end", "text_preview"]
            missing = [key for key in required if first.get(key) in (None, "")]
            assert_true(not missing, f"{repo_id} search hit for {query!r} is missing {missing}: {first}")
        print(f"[search] {repo_id}: semantic checks passed for {len(SEARCH_QUERIES)} queries")


def verify_ask() -> None:
    operation = request_json(
        "POST",
        "/api/ask",
        {"repo_id": "oh-my-codex", "question": "How does Team operation execute?", "limit": 8},
        timeout=180,
    )
    assert_true(operation.get("question_type") == "operation_flow", f"operation Ask classified incorrectly: {operation.get('question_type')}")
    assert_true(operation.get("evidence"), "operation Ask returned no evidence")
    print(f"[ask] operation question: {operation['question_type']} evidence={len(operation['evidence'])}")

    ambiguous = request_json(
        "POST",
        "/api/ask",
        {"repo_id": "oh-my-codex", "question": "subagent delegation", "limit": 8},
        timeout=180,
    )
    classifier = str(ambiguous.get("retrieval_plan", {}).get("classifier") or "")
    assert_true(classifier == f"llm:{LLM_MODEL}", f"ambiguous Ask did not use {LLM_MODEL} classifier: {classifier}")
    assert_true(ambiguous.get("evidence"), "ambiguous Ask returned no evidence")
    print(f"[ask] ambiguous question: {ambiguous.get('question_type')} classifier={classifier} evidence={len(ambiguous['evidence'])}")


def verify_reports() -> None:
    reports = [
        ("repo teardown oh-my-codex", "/api/reports/generate", {"report_type": "repo_teardown", "repo_ids": ["oh-my-codex"], "title": "Oh My Codex Teardown"}),
        ("repo teardown superpowers", "/api/reports/generate", {"report_type": "repo_teardown", "repo_ids": ["superpowers"], "title": "Superpowers Teardown"}),
        ("comparison", "/api/compare", {"repo_ids": ["oh-my-codex", "superpowers"], "title": "OMX vs Superpowers"}),
    ]
    for label, path, payload in reports:
        body = request_json("POST", path, payload, timeout=300)
        check = body.get("evidence_check", {})
        assert_true("generator_fallback" not in check, f"{label} fell back to deterministic report: {check.get('generator_fallback')}")
        assert_true("Source Appendix" in body.get("markdown", ""), f"{label} markdown is missing Source Appendix")
        print(f"[report] {label}: report={body['report_id']} artifact={body['artifact_id']}")


def main() -> int:
    verify_model_access()
    verify_health()
    index_and_verify_qdrant()
    verify_search()
    verify_ask()
    verify_reports()
    print("OpenAI demo E2E ok")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"e2e-openai-demo error: {exc}", file=sys.stderr)
        print("Check .env, run make openai-demo-env, then restart make api-dev and make worker.", file=sys.stderr)
        raise SystemExit(1)
PY
