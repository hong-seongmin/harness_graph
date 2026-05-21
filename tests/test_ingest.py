from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "repos"


def run_cli(project_root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["HARNESSGRAPH_ROOT"] = str(project_root)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "harnessgraph.cli", *args],
        check=False,
        text=True,
        capture_output=True,
        env=env,
    )


def copy_fixture_repo(tmp_path: Path, fixture_name: str) -> Path:
    repo_path = tmp_path / fixture_name
    shutil.copytree(FIXTURES / fixture_name, repo_path)
    git_dir = repo_path / ".git"
    git_dir.mkdir()
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    return repo_path


def test_ingest_inspect_and_report_fixture_repos(tmp_path: Path) -> None:
    repos = {
        "fixture-oh-my-codex": copy_fixture_repo(tmp_path, "fixture-oh-my-codex"),
        "fixture-superpowers": copy_fixture_repo(tmp_path, "fixture-superpowers"),
    }

    for repo_id, repo_path in repos.items():
        ingest = run_cli(tmp_path, "ingest", "local", repo_id, str(repo_path))
        assert ingest.returncode == 0, ingest.stderr

        index_path = tmp_path / "data" / "index" / repo_id / "file_index.json"
        assert index_path.exists()

        index = json.loads(index_path.read_text(encoding="utf-8"))
        paths = [file_record["path"] for file_record in index["files"]]
        assert ".git/HEAD" not in paths
        assert all(not Path(path).is_absolute() for path in paths)
        assert all("\\" not in path for path in paths)
        assert index["category_counts"]["readme"] >= 1
        assert index["category_counts"]["skills"] >= 1
        assert index["category_counts"]["plugin_metadata"] >= 1
        assert index["category_counts"]["tests"] >= 1

        inspect = run_cli(tmp_path, "inspect", "files", repo_id)
        assert inspect.returncode == 0, inspect.stderr
        assert f"File index for {repo_id}" in inspect.stdout
        assert "skills:" in inspect.stdout

        report = run_cli(tmp_path, "report", "file-map", repo_id)
        assert report.returncode == 0, report.stderr

        report_path = tmp_path / "reports" / repo_id / "file-map.md"
        assert report_path.exists()
        report_text = report_path.read_text(encoding="utf-8")
        assert f"# File Map: {repo_id}" in report_text
        assert "## skills" in report_text
