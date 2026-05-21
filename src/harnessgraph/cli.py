from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import warnings
from collections.abc import Callable
from pathlib import Path

from harnessgraph import __version__
from harnessgraph.file_index import (
    build_file_index,
    file_map_path,
    index_path,
    load_file_index,
    render_file_inspection,
    write_file_index,
    write_file_map,
)
from harnessgraph.manifest import count_sources, default_manifest_path, find_project_root, load_manifest
from harnessgraph.research_notes import (
    default_note_path,
    project_root_for_manifest,
    write_research_index,
)

Handler = Callable[[argparse.Namespace], int]


def cmd_research_list(args: argparse.Namespace) -> int:
    manifest = load_manifest(args.manifest)
    counts = count_sources(manifest)
    manifest_path = args.manifest or default_manifest_path()

    print("Research sources")
    print(f"manifest: {manifest_path}")
    print(f"papers: {counts.papers}")
    print(f"repos: {counts.repos}")
    print(f"docs: {counts.docs}")
    return 0


def cmd_research_fetch(_: argparse.Namespace) -> int:
    print("research fetch is a Milestone 0 stub.")
    print("Use scripts/fetch_research.py intentionally when populating the local research cache.")
    return 0


def cmd_research_note(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest).expanduser() if args.manifest else default_manifest_path()
    manifest = load_manifest(manifest_path)
    output_path = default_note_path(project_root_for_manifest(manifest_path))

    write_research_index(manifest, output_path)
    print(f"wrote {output_path}")
    return 0


def cmd_ingest_local(args: argparse.Namespace) -> int:
    project_root = find_project_root()
    index = build_file_index(args.repo_id, Path(args.path))
    output_path = write_file_index(index, index_path(project_root, args.repo_id))
    print(f"indexed {index['file_count']} files for {args.repo_id}")
    print(f"wrote {output_path}")
    return 0


def cmd_inspect_files(args: argparse.Namespace) -> int:
    project_root = find_project_root()
    index = load_file_index(project_root, args.repo_id)
    print(render_file_inspection(index), end="")
    return 0


def cmd_report_file_map(args: argparse.Namespace) -> int:
    project_root = find_project_root()
    index = load_file_index(project_root, args.repo_id)
    output_path = write_file_map(index, file_map_path(project_root, args.repo_id))
    print(f"wrote {output_path}")
    return 0


def cmd_db_init(args: argparse.Namespace) -> int:
    from harnessgraph.db import get_database_url, init_database, redact_database_url

    database_url = get_database_url(args.database_url)
    asyncio.run(init_database(database_url))
    print(f"initialized database: {redact_database_url(database_url)}")
    return 0


def cmd_storage_audit(args: argparse.Namespace) -> int:
    from harnessgraph.storage_audit import audit_storage_sync, render_audit

    print(render_audit(audit_storage_sync(args.database_url)), end="")
    return 0


def cmd_storage_reset_demo(args: argparse.Namespace) -> int:
    from harnessgraph.storage_audit import reset_demo_storage_sync

    if not args.confirm:
        print("storage reset-demo requires --confirm to remove demo repo metadata and derived records.", file=sys.stderr)
        return 2
    deleted = reset_demo_storage_sync(args.database_url)
    print("reset demo storage")
    for key, value in deleted.items():
        print(f"{key}: {value}")
    return 0


def cmd_worker_run_once(args: argparse.Namespace) -> int:
    from harnessgraph.worker import run_once

    run_id = asyncio.run(
        run_once(
            database_url=args.database_url,
            artifact_root=args.artifact_root,
            reports_root=args.reports_root,
        )
    )
    if run_id is None:
        print("no queued runs")
    else:
        print(f"processed run: {run_id}")
    return 0


def cmd_worker_run(args: argparse.Namespace) -> int:
    from harnessgraph.worker import run_forever

    asyncio.run(
        run_forever(
            database_url=args.database_url,
            artifact_root=args.artifact_root,
            reports_root=args.reports_root,
            poll_interval=args.poll_interval,
        )
    )
    return 0


def cmd_runs_reap_stale(args: argparse.Namespace) -> int:
    from harnessgraph.db import create_engine, create_sessionmaker, get_database_url
    from harnessgraph.worker import reap_stale_report_runs

    async def run() -> int:
        engine = create_engine(get_database_url(args.database_url))
        sessionmaker = create_sessionmaker(engine)
        try:
            return await reap_stale_report_runs(sessionmaker, stale_after_seconds=args.older_than_seconds)
        finally:
            await engine.dispose()

    count = asyncio.run(run())
    print(f"reaped stale report runs: {count}")
    return 0


def cmd_index_qdrant(args: argparse.Namespace) -> int:
    from sqlalchemy import select

    from harnessgraph.db import AnalysisRun, Repo, create_engine, create_sessionmaker, get_database_url
    from harnessgraph.embeddings import create_embedding_provider
    from harnessgraph.qdrant_index import create_qdrant_client, index_repo_chunks

    async def run() -> tuple[str, int]:
        engine = create_engine(get_database_url(args.database_url))
        sessionmaker = create_sessionmaker(engine)
        try:
            async with sessionmaker() as session:
                repo = await session.get(Repo, args.repo_id)
                if repo is None:
                    raise SystemExit(f"Repository not found: {args.repo_id}")
                latest_run_result = await session.scalars(
                    select(AnalysisRun)
                    .where(
                        AnalysisRun.repo_id == args.repo_id,
                        AnalysisRun.kind == "analysis",
                        AnalysisRun.status == "succeeded",
                    )
                    .order_by(AnalysisRun.updated_at.desc())
                    .limit(1)
                )
                latest_run = latest_run_result.first()
                result = index_repo_chunks(
                    client=create_qdrant_client(url=args.qdrant_url, path=args.qdrant_path),
                    embedding_provider=create_embedding_provider(args.embedding_provider, dimension=args.embedding_dimension),
                    repo_id=args.repo_id,
                    repo_path=Path(repo.local_path),
                    run_id=latest_run.run_id if latest_run else None,
                    collection_prefix=args.collection_prefix,
                )
                return result.collection_name, result.chunk_count
        finally:
            await engine.dispose()

    collection_name, chunk_count = asyncio.run(run())
    print(f"indexed {chunk_count} chunks into {collection_name}")
    return 0


def cmd_search_semantic(args: argparse.Namespace) -> int:
    from harnessgraph.embeddings import create_embedding_provider
    from harnessgraph.qdrant_index import create_qdrant_client, search_semantic

    limit = args.top_k or args.limit
    try:
        results = search_semantic(
            client=create_qdrant_client(url=args.qdrant_url, path=args.qdrant_path),
            embedding_provider=create_embedding_provider(args.embedding_provider, dimension=args.embedding_dimension),
            repo_id=args.repo_id,
            query=args.query,
            mode=args.mode,
            limit=limit,
            entity_type=args.entity_type,
            chunk_type=args.chunk_type,
            collection_prefix=args.collection_prefix,
        )
    except Exception as exc:
        print(f"semantic search error: {exc}", file=sys.stderr)
        return 1
    for result in results:
        payload = result.payload
        print(
            f"{result.score:.4f}\t{payload.get('path')}:{payload.get('line_start')}-{payload.get('line_end')}\t"
            f"{payload.get('chunk_type')}\t{payload.get('text_preview', '')[:120].replace(chr(10), ' ')}"
        )
    return 0


def cmd_eval_retrieval(args: argparse.Namespace) -> int:
    from harnessgraph.retrieval_eval import CURATED_QUERIES, evaluate_retrieval, render_retrieval_eval

    queries = args.query if args.query else list(CURATED_QUERIES)
    try:
        rows = asyncio.run(
            evaluate_retrieval(
                database_url=args.database_url,
                repo_ids=args.repo_id,
                queries=queries,
                qdrant_url=args.qdrant_url,
                qdrant_path=args.qdrant_path,
                collection_prefix=args.collection_prefix,
                embedding_provider_name=args.embedding_provider,
                embedding_dimension=args.embedding_dimension,
                mode=args.mode,
                limit=args.limit,
            )
        )
    except Exception as exc:
        print(f"retrieval evaluation error: {exc}", file=sys.stderr)
        print("Check DATABASE_URL/HARNESSGRAPH_DATABASE_URL and Qdrant health before running retrieval eval.", file=sys.stderr)
        return 1
    print(render_retrieval_eval(rows), end="")
    if any(row.semantic_error for row in rows):
        print("")
        print("semantic search dependency warning: Qdrant search returned errors for one or more rows.")
    return 0


def cmd_graph_init(args: argparse.Namespace) -> int:
    from harnessgraph.neo4j_graph import create_neo4j_client, init_graph_schema

    client = create_neo4j_client(
        args.neo4j_uri or os.environ.get("NEO4J_URI") or os.environ.get("HARNESSGRAPH_NEO4J_URI") or "bolt://localhost:7687",
        args.neo4j_user or os.environ.get("NEO4J_USER") or os.environ.get("HARNESSGRAPH_NEO4J_USER") or "neo4j",
        args.neo4j_password
        or os.environ.get("NEO4J_PASSWORD")
        or os.environ.get("HARNESSGRAPH_NEO4J_PASSWORD")
        or "neo4j",
    )
    try:
        constraint_count = init_graph_schema(client)
    finally:
        client.close()
    print(f"initialized Neo4j graph schema with {constraint_count} constraints")
    return 0


def cmd_graph_import(args: argparse.Namespace) -> int:
    from sqlalchemy import select

    from harnessgraph.db import AnalysisRun, Repo, create_engine, create_sessionmaker, get_database_url
    from harnessgraph.neo4j_graph import create_neo4j_client, import_repo_graph, init_graph_schema

    async def repo_context() -> tuple[Repo, str | None]:
        engine = create_engine(get_database_url(args.database_url))
        sessionmaker = create_sessionmaker(engine)
        try:
            async with sessionmaker() as session:
                repo = await session.get(Repo, args.repo_id)
                if repo is None:
                    raise SystemExit(f"Repository not found: {args.repo_id}")
                latest_run_result = await session.scalars(
                    select(AnalysisRun)
                    .where(
                        AnalysisRun.repo_id == args.repo_id,
                        AnalysisRun.kind == "analysis",
                        AnalysisRun.status == "succeeded",
                    )
                    .order_by(AnalysisRun.updated_at.desc())
                    .limit(1)
                )
                latest_run = latest_run_result.first()
                return repo, latest_run.run_id if latest_run else None
        finally:
            await engine.dispose()

    repo, run_id = asyncio.run(repo_context())
    client = create_neo4j_client(
        args.neo4j_uri or os.environ.get("NEO4J_URI") or os.environ.get("HARNESSGRAPH_NEO4J_URI") or "bolt://localhost:7687",
        args.neo4j_user or os.environ.get("NEO4J_USER") or os.environ.get("HARNESSGRAPH_NEO4J_USER") or "neo4j",
        args.neo4j_password
        or os.environ.get("NEO4J_PASSWORD")
        or os.environ.get("HARNESSGRAPH_NEO4J_PASSWORD")
        or "neo4j",
    )
    try:
        init_graph_schema(client)
        result = import_repo_graph(client, repo.repo_id, Path(repo.local_path), run_id=run_id)
    finally:
        client.close()
    print(f"imported {result.node_count} nodes and {result.edge_count} edges for {result.repo_id}")
    return 0


def cmd_graph_query(args: argparse.Namespace) -> int:
    from harnessgraph.neo4j_graph import create_neo4j_client, graph_schema_metadata, run_named_query

    if args.name == "schema":
        print(json.dumps(graph_schema_metadata(), indent=2, sort_keys=True))
        return 0

    client = create_neo4j_client(
        args.neo4j_uri or os.environ.get("NEO4J_URI") or os.environ.get("HARNESSGRAPH_NEO4J_URI") or "bolt://localhost:7687",
        args.neo4j_user or os.environ.get("NEO4J_USER") or os.environ.get("HARNESSGRAPH_NEO4J_USER") or "neo4j",
        args.neo4j_password
        or os.environ.get("NEO4J_PASSWORD")
        or os.environ.get("HARNESSGRAPH_NEO4J_PASSWORD")
        or "neo4j",
    )
    try:
        graph = run_named_query(client, args.name, repo_id=args.repo_id)
    finally:
        client.close()
    print(json.dumps(graph.to_dict(), indent=2, sort_keys=True))
    return 0


def cmd_api_export_openapi(args: argparse.Namespace) -> int:
    project_root = find_project_root()
    project_root_text = str(project_root)
    if project_root_text not in sys.path:
        sys.path.insert(0, project_root_text)

    try:
        from langchain_core._api.deprecation import LangChainPendingDeprecationWarning

        warnings.filterwarnings("ignore", category=LangChainPendingDeprecationWarning)
    except ImportError:
        warnings.filterwarnings("ignore")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from apps.api.harnessgraph_api.config import Settings
        from apps.api.harnessgraph_api.main import create_app

        app = create_app(Settings())
        schema = json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"
    if args.output:
        output_path = Path(args.output).expanduser()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(schema, encoding="utf-8")
        print(f"wrote {output_path}")
    else:
        try:
            sys.stdout.write(schema)
        except BrokenPipeError:
            return 0
    return 0


def cmd_stub(args: argparse.Namespace) -> int:
    print(f"{args.command} is not available as a standalone CLI workflow in this release.")
    print("Use the FastAPI or web workflow for evidence-backed comparison.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harnessgraph",
        description=(
            "Analyze AI coding agent harness repositories and generate evidence-backed "
            "architecture, workflow, skill, timeline, and comparison maps."
        ),
    )
    parser.add_argument(
        "--manifest",
        default=None,
        help="Path to research/sources.json. Defaults to the project research manifest.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
    subparsers.required = True

    research_parser = subparsers.add_parser("research", help="Manage research source metadata.")
    research_subparsers = research_parser.add_subparsers(dest="research_command", metavar="COMMAND")
    research_subparsers.required = True

    research_list = research_subparsers.add_parser("list", help="Show research source counts.")
    research_list.set_defaults(handler=cmd_research_list)

    research_fetch = research_subparsers.add_parser("fetch", help="Stub for research source fetching.")
    research_fetch.set_defaults(handler=cmd_research_fetch)

    research_note = research_subparsers.add_parser("note", help="Write research/notes/research-index.md.")
    research_note.set_defaults(handler=cmd_research_note)

    ingest_parser = subparsers.add_parser("ingest", help="Create read-only local repository indexes.")
    ingest_subparsers = ingest_parser.add_subparsers(dest="ingest_command", metavar="COMMAND")
    ingest_subparsers.required = True

    ingest_local = ingest_subparsers.add_parser("local", help="Index a local repository path.")
    ingest_local.add_argument("repo_id", help="Stable repository id for output paths.")
    ingest_local.add_argument("path", help="Local repository path to scan read-only.")
    ingest_local.set_defaults(handler=cmd_ingest_local)

    inspect_parser = subparsers.add_parser("inspect", help="Inspect generated indexes.")
    inspect_subparsers = inspect_parser.add_subparsers(dest="inspect_command", metavar="COMMAND")
    inspect_subparsers.required = True

    inspect_files = inspect_subparsers.add_parser("files", help="Show file index category counts.")
    inspect_files.add_argument("repo_id", help="Repository id previously indexed.")
    inspect_files.set_defaults(handler=cmd_inspect_files)

    report_parser = subparsers.add_parser("report", help="Generate reports from indexes.")
    report_subparsers = report_parser.add_subparsers(dest="report_command", metavar="COMMAND")
    report_subparsers.required = True

    report_file_map = report_subparsers.add_parser("file-map", help="Write reports/<repo-id>/file-map.md.")
    report_file_map.add_argument("repo_id", help="Repository id previously indexed.")
    report_file_map.set_defaults(handler=cmd_report_file_map)

    db_parser = subparsers.add_parser("db", help="Manage harnessGraph metadata database.")
    db_subparsers = db_parser.add_subparsers(dest="db_command", metavar="COMMAND")
    db_subparsers.required = True

    db_init = db_subparsers.add_parser("init", help="Create database tables deterministically.")
    db_init.add_argument(
        "--database-url",
        default=None,
        help="Database URL. Defaults to DATABASE_URL, HARNESSGRAPH_DATABASE_URL, then local Postgres config.",
    )
    db_init.set_defaults(handler=cmd_db_init)

    storage_parser = subparsers.add_parser("storage", help="Inspect and reset harnessGraph-owned storage.")
    storage_subparsers = storage_parser.add_subparsers(dest="storage_command", metavar="COMMAND")
    storage_subparsers.required = True

    storage_audit = storage_subparsers.add_parser("audit", help="Print database storage counts and latest repo runs.")
    storage_audit.add_argument("--database-url", default=None, help="Database URL override.")
    storage_audit.set_defaults(handler=cmd_storage_audit)

    storage_reset_demo = storage_subparsers.add_parser(
        "reset-demo",
        help="Delete harnessGraph-owned demo metadata for oh-my-codex and superpowers.",
    )
    storage_reset_demo.add_argument("--database-url", default=None, help="Database URL override.")
    storage_reset_demo.add_argument("--confirm", action="store_true", help="Confirm deletion of derived demo storage records.")
    storage_reset_demo.set_defaults(handler=cmd_storage_reset_demo)

    worker_parser = subparsers.add_parser("worker", help="Run queued harnessGraph analysis jobs.")
    worker_subparsers = worker_parser.add_subparsers(dest="worker_command", metavar="COMMAND")
    worker_subparsers.required = True

    worker_run_once = worker_subparsers.add_parser("run-once", help="Process one queued analysis run.")
    worker_run_once.add_argument("--database-url", default=None, help="Database URL override.")
    worker_run_once.add_argument("--artifact-root", default=None, help="Artifact root override.")
    worker_run_once.add_argument("--reports-root", default=None, help="Reports root override.")
    worker_run_once.set_defaults(handler=cmd_worker_run_once)

    worker_run = worker_subparsers.add_parser("run", help="Continuously process queued analysis runs.")
    worker_run.add_argument("--database-url", default=None, help="Database URL override.")
    worker_run.add_argument("--artifact-root", default=None, help="Artifact root override.")
    worker_run.add_argument("--reports-root", default=None, help="Reports root override.")
    worker_run.add_argument("--poll-interval", type=float, default=2.0, help="Seconds between polling attempts.")
    worker_run.set_defaults(handler=cmd_worker_run)

    runs_parser = subparsers.add_parser("runs", help="Inspect and repair analysis/report runs.")
    runs_subparsers = runs_parser.add_subparsers(dest="runs_command", metavar="COMMAND")
    runs_subparsers.required = True

    runs_reap_stale = runs_subparsers.add_parser("reap-stale", help="Mark stale running report runs as failed.")
    runs_reap_stale.add_argument("--database-url", default=None, help="Database URL override.")
    runs_reap_stale.add_argument(
        "--older-than-seconds",
        type=float,
        default=300.0,
        help="Fail running report runs whose latest event is older than this many seconds.",
    )
    runs_reap_stale.set_defaults(handler=cmd_runs_reap_stale)

    index_parser = subparsers.add_parser("index", help="Build retrieval indexes.")
    index_subparsers = index_parser.add_subparsers(dest="index_command", metavar="COMMAND")
    index_subparsers.required = True

    index_qdrant = index_subparsers.add_parser("qdrant", help="Index a registered repository into Qdrant.")
    index_qdrant.add_argument("repo_id", help="Repository id to index.")
    index_qdrant.add_argument("--database-url", default=None, help="Database URL override.")
    index_qdrant.add_argument("--qdrant-url", default="http://localhost:6333", help="Qdrant URL, or :memory: for tests.")
    index_qdrant.add_argument("--qdrant-path", default=None, help="Local Qdrant path override.")
    index_qdrant.add_argument("--collection-prefix", default="harnessgraph", help="Qdrant collection prefix.")
    index_qdrant.add_argument("--embedding-provider", default=None, choices=["openai"], help="Embedding provider override.")
    index_qdrant.add_argument("--embedding-dimension", type=int, default=None, help="Embedding dimension override.")
    index_qdrant.set_defaults(handler=cmd_index_qdrant)

    search_parser = subparsers.add_parser("search", help="Search retrieval indexes.")
    search_subparsers = search_parser.add_subparsers(dest="search_command", metavar="COMMAND")
    search_subparsers.required = True

    search_semantic_parser = search_subparsers.add_parser("semantic", help="Run semantic search over Qdrant chunks.")
    search_semantic_parser.add_argument("repo_id", help="Repository id to search.")
    search_semantic_parser.add_argument("query", help="Semantic query.")
    search_semantic_parser.add_argument("--qdrant-url", default="http://localhost:6333", help="Qdrant URL, or :memory: for tests.")
    search_semantic_parser.add_argument("--qdrant-path", default=None, help="Local Qdrant path override.")
    search_semantic_parser.add_argument("--collection-prefix", default="harnessgraph", help="Qdrant collection prefix.")
    search_semantic_parser.add_argument("--embedding-provider", default=None, choices=["openai"], help="Embedding provider override.")
    search_semantic_parser.add_argument("--embedding-dimension", type=int, default=None, help="Embedding dimension override.")
    search_semantic_parser.add_argument("--mode", choices=["dense", "hybrid"], default="dense", help="Search mode.")
    search_semantic_parser.add_argument("--limit", type=int, default=10, help="Maximum hits.")
    search_semantic_parser.add_argument("--top-k", type=int, default=None, help="Maximum hits. Overrides --limit.")
    search_semantic_parser.add_argument("--entity-type", default=None, help="Filter by chunk payload entity_type.")
    search_semantic_parser.add_argument("--chunk-type", default=None, help="Filter by chunk payload chunk_type.")
    search_semantic_parser.set_defaults(handler=cmd_search_semantic)

    eval_parser = subparsers.add_parser("eval", help="Run retrieval and product quality evaluations.")
    eval_subparsers = eval_parser.add_subparsers(dest="eval_command", metavar="COMMAND")
    eval_subparsers.required = True

    eval_retrieval = eval_subparsers.add_parser("retrieval", help="Compare exact search with Qdrant semantic search.")
    eval_retrieval.add_argument("--database-url", default=None, help="Database URL override.")
    eval_retrieval.add_argument("--repo-id", action="append", default=None, help="Repository id to evaluate. Repeat for multiple repos.")
    eval_retrieval.add_argument("--query", action="append", default=None, help="Query to evaluate. Repeat for multiple queries.")
    eval_retrieval.add_argument("--qdrant-url", default="http://localhost:6333", help="Qdrant URL, or :memory: for tests.")
    eval_retrieval.add_argument("--qdrant-path", default=None, help="Local Qdrant path override.")
    eval_retrieval.add_argument("--collection-prefix", default="harnessgraph", help="Qdrant collection prefix.")
    eval_retrieval.add_argument("--embedding-provider", default=None, choices=["openai"], help="Embedding provider override.")
    eval_retrieval.add_argument("--embedding-dimension", type=int, default=None, help="Embedding dimension override.")
    eval_retrieval.add_argument("--mode", choices=["dense", "hybrid"], default="hybrid", help="Semantic search mode.")
    eval_retrieval.add_argument("--limit", type=int, default=5, help="Hits per retrieval method.")
    eval_retrieval.set_defaults(handler=cmd_eval_retrieval)

    graph_parser = subparsers.add_parser("graph", help="Manage and query the Neo4j harness graph.")
    graph_subparsers = graph_parser.add_subparsers(dest="graph_command", metavar="COMMAND")
    graph_subparsers.required = True

    graph_init = graph_subparsers.add_parser("init", help="Create Neo4j graph constraints.")
    graph_init.add_argument("--neo4j-uri", default=None, help="Neo4j URI override.")
    graph_init.add_argument("--neo4j-user", default=None, help="Neo4j user override.")
    graph_init.add_argument("--neo4j-password", default=None, help="Neo4j password override.")
    graph_init.set_defaults(handler=cmd_graph_init)

    graph_import = graph_subparsers.add_parser("import", help="Import a registered repository into Neo4j.")
    graph_import.add_argument("repo_id", help="Repository id to import.")
    graph_import.add_argument("--database-url", default=None, help="Database URL override.")
    graph_import.add_argument("--neo4j-uri", default=None, help="Neo4j URI override.")
    graph_import.add_argument("--neo4j-user", default=None, help="Neo4j user override.")
    graph_import.add_argument("--neo4j-password", default=None, help="Neo4j password override.")
    graph_import.set_defaults(handler=cmd_graph_import)

    graph_query = graph_subparsers.add_parser("query", help="Run a named graph query.")
    graph_query.add_argument("name", help="Named query: schema, repos, overview, workflow, skill_command, evolution, or comparison.")
    graph_query.add_argument("--repo-id", default=None, help="Repository id for repo-scoped queries.")
    graph_query.add_argument("--neo4j-uri", default=None, help="Neo4j URI override.")
    graph_query.add_argument("--neo4j-user", default=None, help="Neo4j user override.")
    graph_query.add_argument("--neo4j-password", default=None, help="Neo4j password override.")
    graph_query.set_defaults(handler=cmd_graph_query)

    api_parser = subparsers.add_parser("api", help="Manage API contract artifacts.")
    api_subparsers = api_parser.add_subparsers(dest="api_command", metavar="COMMAND")
    api_subparsers.required = True

    api_export_openapi = api_subparsers.add_parser("export-openapi", help="Export the FastAPI OpenAPI schema as JSON.")
    api_export_openapi.add_argument("-o", "--output", default=None, help="Write the schema to this file instead of stdout.")
    api_export_openapi.set_defaults(handler=cmd_api_export_openapi)

    compare_parser = subparsers.add_parser("compare", help="Stub for evidence-backed harness comparison.")
    compare_parser.set_defaults(handler=cmd_stub)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler: Handler = args.handler
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
