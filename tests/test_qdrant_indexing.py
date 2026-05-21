from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from tests.support.embeddings import DeterministicEmbeddingProvider

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.main import create_app
from harnessgraph.db import Repo, create_engine, create_sessionmaker, init_database
from harnessgraph.qdrant_index import QdrantCollectionMissingError, create_qdrant_client, index_repo_chunks, search_semantic
from harnessgraph.retrieval_eval import evaluate_retrieval, render_retrieval_eval

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "repos"


def sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'qdrant.db'}"


def copy_git_fixture(tmp_path: Path) -> Path:
    repo_path = tmp_path / "fixture-oh-my-codex"
    shutil.copytree(FIXTURES / "fixture-oh-my-codex", repo_path)
    subprocess.run(["git", "init"], cwd=repo_path, check=True, capture_output=True, text=True)
    subprocess.run(["git", "config", "user.email", "test@example.test"], cwd=repo_path, check=True)
    subprocess.run(["git", "config", "user.name", "harnessGraph Test"], cwd=repo_path, check=True)
    subprocess.run(["git", "add", "."], cwd=repo_path, check=True)
    subprocess.run(["git", "commit", "-m", "initial fixture"], cwd=repo_path, check=True, capture_output=True, text=True)
    return repo_path


def run_worker_once(tmp_path: Path, database_url: str, artifact_root: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["HARNESSGRAPH_DATABASE_URL"] = database_url
    env["HARNESSGRAPH_ARTIFACT_ROOT"] = str(artifact_root)
    env["HARNESSGRAPH_ROOT"] = str(tmp_path)
    return subprocess.run(
        [sys.executable, "-m", "harnessgraph.cli", "worker", "run-once"],
        check=False,
        text=True,
        capture_output=True,
        env=env,
    )


def analyzed_app(tmp_path: Path) -> tuple[TestClient, str]:
    repo_path = copy_git_fixture(tmp_path)
    database_url = sqlite_url(tmp_path)
    artifact_root = tmp_path / "artifacts"
    asyncio.run(init_database(database_url))
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=artifact_root,
            qdrant_url=":memory:",
            embedding_dimension=32,
        )
    )
    client = TestClient(app)
    client.__enter__()
    app.state.embedding_provider = DeterministicEmbeddingProvider(dimension=32)
    created = client.post(
        "/api/repos",
        json={
            "repo_id": "fixture-oh-my-codex",
            "display_name": "Fixture OMX",
            "local_path": str(repo_path),
        },
    )
    assert created.status_code == 201
    queued = client.post("/api/repos/fixture-oh-my-codex/analyze")
    assert queued.status_code == 202
    worker = run_worker_once(tmp_path, database_url, artifact_root)
    assert worker.returncode == 0, worker.stderr
    return client, queued.json()["run_id"]


def test_qdrant_index_and_semantic_search_api(tmp_path: Path) -> None:
    client, run_id = analyzed_app(tmp_path)
    try:
        indexed = client.post("/api/repos/fixture-oh-my-codex/index/qdrant")
        assert indexed.status_code == 200
        index_body = indexed.json()
        assert index_body["status"] == "indexed"
        assert index_body["repo_id"] == "fixture-oh-my-codex"
        assert index_body["run_id"] == run_id
        assert index_body["chunk_count"] > 0

        dense = client.post(
            "/api/search/semantic",
            json={
                "repo_id": "fixture-oh-my-codex",
                "query": "Review Skill",
                "mode": "dense",
                "limit": 5,
            },
        )
        assert dense.status_code == 200
        hits = dense.json()["hits"]
        assert hits
        first_payload = hits[0]["payload"]
        for key in (
            "repo_id",
            "run_id",
            "commit_sha",
            "path",
            "line_start",
            "line_end",
            "heading_path",
            "entity_type",
            "entity_id",
            "entity_name",
            "chunk_type",
            "chunk_hash",
            "text_hash",
            "evidence_id",
        ):
            assert key in first_payload
        assert hits[0]["heading_path"]
        assert hits[0]["evidence_id"]
        assert any("SKILL.md" in hit["path"] for hit in hits)
        evidence = client.get(f"/api/evidence/{hits[0]['evidence_id']}")
        assert evidence.status_code == 200
        assert evidence.json()["source_path"] == hits[0]["path"]

        filtered = client.post(
            "/api/search/semantic",
            json={
                "repo_id": "fixture-oh-my-codex",
                "query": "review gate",
                "mode": "hybrid",
                "top_k": 3,
                "entity_type": "hook",
                "chunk_type": "hook_script",
            },
        )
        assert filtered.status_code == 200
        filtered_hits = filtered.json()["hits"]
        assert filtered_hits
        assert all(hit["entity_type"] == "hook" for hit in filtered_hits)
        assert all(hit["chunk_type"] == "hook_script" for hit in filtered_hits)

        hybrid = client.post(
            "/api/search/semantic",
            json={
                "repo_id": "fixture-oh-my-codex",
                "query": "Review Skill",
                "mode": "hybrid",
                "limit": 5,
            },
        )
        assert hybrid.status_code == 200
        assert hybrid.json()["mode"] == "hybrid"
        assert hybrid.json()["hits"]
    finally:
        client.__exit__(None, None, None)


def test_exact_search_and_ask_api_use_real_repo_data(tmp_path: Path) -> None:
    client, _run_id = analyzed_app(tmp_path)
    try:
        exact = client.post(
            "/api/search/exact",
            json={
                "repo_id": "fixture-oh-my-codex",
                "query": "Review Skill",
                "limit": 10,
            },
        )
        assert exact.status_code == 200
        exact_hits = exact.json()["hits"]
        assert exact_hits
        assert any("SKILL.md" in hit["path"] for hit in exact_hits)

        answer = client.post(
            "/api/ask",
            json={
                "repo_id": "fixture-oh-my-codex",
                "question": "Review Skill",
                "limit": 5,
            },
        )
        assert answer.status_code == 200
        body = answer.json()
        assert body["repo_ids"] == ["fixture-oh-my-codex"]
        assert "evidence-backed" in body["answer"].lower()
        assert any(item["source"] == "exact" for item in body["evidence"])
        runs = client.get("/api/runs")
        assert runs.status_code == 200
        ask_runs = [run for run in runs.json() if run["kind"] == "ask"]
        assert ask_runs
        assert ask_runs[0]["status"] == "succeeded"
        state = client.get(f"/api/runs/{ask_runs[0]['run_id']}/state")
        assert state.status_code == 200
        workflow_state = state.json()["state"]
        assert workflow_state["task_type"] == "ask"
        assert "answer" not in workflow_state
        run_detail = client.get(f"/api/runs/{ask_runs[0]['run_id']}")
        assert run_detail.status_code == 200
        assert run_detail.json()["metadata_json"]["retrieval_plan"]["question_type"] == body["question_type"]
    finally:
        client.__exit__(None, None, None)


def test_semantic_search_reports_qdrant_unavailable(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url="http://127.0.0.1:1",
        )
    )

    with TestClient(app) as client:
        app.state.embedding_provider = DeterministicEmbeddingProvider(dimension=32)
        response = client.post(
            "/api/search/semantic",
            json={"repo_id": "missing", "query": "anything"},
        )

    assert response.status_code == 503
    assert "Qdrant collection check failed" in response.json()["detail"]


def test_semantic_search_reports_missing_index_as_precondition(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )

    with TestClient(app) as client:
        app.state.embedding_provider = DeterministicEmbeddingProvider(dimension=32)
        response = client.post(
            "/api/search/semantic",
            json={"repo_id": "fixture-oh-my-codex", "query": "anything"},
        )

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "semantic_index_missing"
    assert detail["repo_id"] == "fixture-oh-my-codex"
    assert detail["collection_name"] == "harnessgraph_fixture-oh-my-codex_chunks"


def test_retrieval_eval_compares_exact_and_semantic_search(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    database_url = sqlite_url(tmp_path)
    qdrant_path = tmp_path / "qdrant-local"
    asyncio.run(init_database(database_url))
    asyncio.run(seed_repo(database_url, repo_path))

    client = create_qdrant_client(path=qdrant_path)
    try:
        index_repo_chunks(
            client=client,
            embedding_provider=DeterministicEmbeddingProvider(dimension=32),
            repo_id="fixture-oh-my-codex",
            repo_path=repo_path,
            run_id="run-1",
        )
    finally:
        client.close()

    rows = asyncio.run(
        evaluate_retrieval(
            database_url=database_url,
            repo_ids=["fixture-oh-my-codex"],
            queries=["review gate"],
            qdrant_path=qdrant_path,
            embedding_dimension=32,
            embedding_provider=DeterministicEmbeddingProvider(dimension=32),
            limit=3,
        )
    )

    assert rows[0].exact_hits > 0
    assert rows[0].semantic_hits > 0
    assert rows[0].semantic_error is None
    rendered = render_retrieval_eval(rows)
    assert "review gate" in rendered
    assert "Semantic" in rendered


def test_qdrant_index_recreates_collection_when_embedding_dimension_changes(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    client = create_qdrant_client(path=tmp_path / "qdrant-dimension-change")
    try:
        first = index_repo_chunks(
            client=client,
            embedding_provider=DeterministicEmbeddingProvider(dimension=32),
            repo_id="fixture-oh-my-codex",
            repo_path=repo_path,
            run_id="run-1",
        )
        assert client.get_collection(first.collection_name).config.params.vectors.size == 32

        second = index_repo_chunks(
            client=client,
            embedding_provider=DeterministicEmbeddingProvider(dimension=64),
            repo_id="fixture-oh-my-codex",
            repo_path=repo_path,
            run_id="run-2",
        )
        collection = client.get_collection(second.collection_name)
        assert collection.config.params.vectors.size == 64
        assert client.count(collection_name=second.collection_name, exact=True).count == second.chunk_count
    finally:
        client.close()


def test_semantic_search_missing_collection_does_not_embed_query(tmp_path: Path) -> None:
    client = create_qdrant_client(path=tmp_path / "qdrant-missing")
    provider = CountingEmbeddingProvider(dimension=32)
    try:
        try:
            search_semantic(
                client=client,
                embedding_provider=provider,
                repo_id="fixture-oh-my-codex",
                query="subagent",
                limit=3,
            )
        except QdrantCollectionMissingError as exc:
            assert exc.collection_name == "harnessgraph_fixture-oh-my-codex_chunks"
        else:
            raise AssertionError("Expected QdrantCollectionMissingError.")
        assert provider.query_calls == 0
    finally:
        client.close()


async def seed_repo(database_url: str, repo_path: Path) -> None:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            session.add(
                Repo(
                    repo_id="fixture-oh-my-codex",
                    display_name="Fixture OMX",
                    local_path=str(repo_path),
                    upstream_url=None,
                    read_only=True,
                )
            )
            await session.commit()
    finally:
        await engine.dispose()


class CountingEmbeddingProvider:
    def __init__(self, *, dimension: int) -> None:
        self.dimension = dimension
        self.query_calls = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] * self.dimension for _text in texts]

    def embed_query(self, text: str) -> list[float]:
        self.query_calls += 1
        return [0.0] * self.dimension
