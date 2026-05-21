from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "harnessgraph.cli", *args],
        check=False,
        text=True,
        capture_output=True,
        env=env,
    )


def test_cli_help() -> None:
    result = run_cli("--help")

    assert result.returncode == 0
    assert "usage: harnessgraph" in result.stdout
    assert "research" in result.stdout
    assert "eval" in result.stdout
    assert "compare" in result.stdout


def test_retrieval_eval_help() -> None:
    result = run_cli("eval", "retrieval", "--help")

    assert result.returncode == 0
    assert "semantic search mode" in result.stdout.lower()
    assert "--repo-id" in result.stdout
    assert "--query" in result.stdout


def test_retrieval_eval_reports_missing_database_without_traceback() -> None:
    result = run_cli(
        "eval",
        "retrieval",
        "--database-url",
        "postgresql+asyncpg://harnessgraph:harnessgraph@127.0.0.1:1/harnessgraph",
        "--query",
        "review gate",
    )

    assert result.returncode == 1
    assert "retrieval evaluation error:" in result.stderr
    assert "Traceback" not in result.stderr


def test_research_list_shows_manifest_counts() -> None:
    result = run_cli("research", "list")

    assert result.returncode == 0
    assert "papers: 7" in result.stdout
    assert "repos: 14" in result.stdout
    assert "docs: 9" in result.stdout


def test_research_note_writes_expected_sections() -> None:
    note_path = ROOT / "research" / "notes" / "research-index.md"
    if note_path.exists():
        note_path.unlink()

    result = run_cli("research", "note")

    assert result.returncode == 0
    assert note_path.exists()

    note = note_path.read_text(encoding="utf-8")
    assert "## Primary target repos" in note
    assert "oh-my-codex" in note
    assert "superpowers" in note
    assert "## LangGraph state references" in note
    assert "## Qdrant references" in note
    assert "## Codex references" in note


def test_db_init_command_creates_sqlite_database(tmp_path: Path) -> None:
    database_path = tmp_path / "metadata.db"
    result = run_cli("db", "init", "--database-url", f"sqlite+aiosqlite:///{database_path}")

    assert result.returncode == 0
    assert database_path.exists()
    assert "initialized database:" in result.stdout


def test_database_url_redaction_hides_password() -> None:
    from harnessgraph.db import redact_database_url

    redacted = redact_database_url("postgresql+asyncpg://harnessgraph:secret-password@example.invalid/harnessgraph")

    assert "secret-password" not in redacted
    assert "harnessgraph:***@example.invalid" in redacted


def test_api_export_openapi_outputs_schema() -> None:
    result = run_cli("api", "export-openapi")

    assert result.returncode == 0
    assert '"openapi"' in result.stdout
    assert '"/health"' in result.stdout
    assert '"/api/repos"' in result.stdout


def test_api_export_openapi_writes_output_file(tmp_path: Path) -> None:
    output_path = tmp_path / "openapi.json"
    result = run_cli("api", "export-openapi", "--output", str(output_path))

    assert result.returncode == 0
    assert output_path.exists()
    assert "wrote" in result.stdout
    assert '"/api/version"' in output_path.read_text(encoding="utf-8")
