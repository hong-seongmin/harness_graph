from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_makefile_exposes_complete_demo_targets() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")

    for target in (
        "doctor:",
        "infra-up:",
        "api-dev:",
        "worker:",
        "web-dev:",
        "demo-seed:",
        "demo-analyze:",
        "demo-status:",
        "demo-report:",
    ):
        assert target in makefile


def test_demo_scripts_are_executable_and_cover_required_flow() -> None:
    scripts = {
        "doctor": ROOT / "scripts" / "doctor.sh",
        "infra-up": ROOT / "scripts" / "infra_up.sh",
        "api-dev": ROOT / "scripts" / "dev_api.sh",
        "web-dev": ROOT / "scripts" / "dev_web.sh",
        "demo-seed": ROOT / "scripts" / "seed_demo_repos.sh",
        "demo-analyze": ROOT / "scripts" / "demo_analyze.sh",
        "demo-status": ROOT / "scripts" / "demo_status.sh",
        "demo-report": ROOT / "scripts" / "demo_report.sh",
    }

    for script in scripts.values():
        assert script.exists()
        assert os.access(script, os.X_OK)

    seed = scripts["demo-seed"].read_text(encoding="utf-8")
    assert "research/repos/oh-my-codex" in seed
    assert "research/repos/superpowers" in seed

    status = scripts["demo-status"].read_text(encoding="utf-8")
    for expected_text in ("registered repos", "latest run", "artifacts", "reports", "qdrant", "neo4j"):
        assert expected_text in status

    report = scripts["demo-report"].read_text(encoding="utf-8")
    assert '"report_type":"repo_teardown","repo_ids":["oh-my-codex"]' in report
    assert '"report_type":"repo_teardown","repo_ids":["superpowers"]' in report
    assert '"/api/compare"' in report

    doctor = scripts["doctor"].read_text(encoding="utf-8")
    for expected_text in ("uv", "pnpm", "docker", "FastAPI app imports", "Qdrant", "Neo4j"):
        assert expected_text in doctor

    infra = scripts["infra-up"].read_text(encoding="utf-8")
    assert "hg_find_free_port" in infra
    assert ".harnessgraph-dev.env" in (ROOT / "scripts" / "lib" / "dev_ports.sh").read_text(encoding="utf-8")

    api_dev = scripts["api-dev"].read_text(encoding="utf-8")
    assert 'API_HOST="${API_HOST:-127.0.0.1}"' in api_dev
    assert "hg_find_free_port" in api_dev

    web_dev = scripts["web-dev"].read_text(encoding="utf-8")
    assert 'WEB_HOST="${WEB_HOST:-127.0.0.1}"' in web_dev
    assert "hg_find_free_port" in web_dev


def test_demo_documentation_lists_exact_command_path() -> None:
    demo_doc = (ROOT / "docs" / "demo.md").read_text(encoding="utf-8")

    commands = (
        "make infra-up",
        "make doctor",
        "make api-dev",
        "make worker",
        "make web-dev",
        "make demo-seed",
        "make demo-analyze",
        "make demo-status",
        "make demo-report",
    )
    for command in commands:
        assert command in demo_doc

    assert "Expected output" in demo_doc
    assert "repo teardown oh-my-codex: ready" in demo_doc
