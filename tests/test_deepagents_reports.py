from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

import harnessgraph.agents.report_agent as report_agent_module
from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.main import create_app
from harnessgraph.agents.evidence_checker import check_report_evidence
from harnessgraph.agents.report_agent import (
    ReportAgentContext,
    ReportGenerationRequest,
    ReportGenerationResult,
    StructuredComparisonReport,
    StructuredHarnessReport,
    StructuredReportClaim,
    StructuredReportSection,
    _apply_section_generation_quality_adjustments,
    _claim_quality_issues_for_claim,
    _comparison_claim_quality_issues,
    _comparison_implication_diversity,
    _comparison_quality_payload,
    _comparison_section_coverage,
    _diversity_repair_claim_diagnostics,
    _drop_degenerate_comparison_claim_lines,
    _parse_comparative_claim_line,
    _render_agent_prompt,
    _render_comparison_template,
    _report_quality_rank,
    _salvage_comparison_sections,
    _structured_comparison_claim_flow,
    collect_evidence_bundle,
    ensure_comparison_repo_coverage,
    ensure_report_shape,
    evidence_markers,
    generate_report,
    render_structured_report,
)
from harnessgraph.agents.subagents import build_report_subagents
from harnessgraph.agents.tools import ReportToolbox, ReportToolContext
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import (
    AnalysisEvent,
    AnalysisRun,
    Artifact,
    CanonicalEntity,
    Evidence,
    Repo,
    Report,
    create_engine,
    create_sessionmaker,
    init_database,
    utc_now,
)
from harnessgraph.worker import reap_stale_report_runs, run_once
from harnessgraph.workflows.context import make_runtime_context
from harnessgraph.workflows.report_graph import run_report_workflow


class MockDeepAgentsRunner:
    async def generate(self, *, request: ReportGenerationRequest, evidence_bundle: dict, tools: list) -> str:
        del tools
        evidence_id = evidence_bundle["repos"][0]["evidence"][0]["evidence_id"]
        if request.report_type == "comparison":
            repo_a = evidence_bundle["repos"][0]
            repo_b = evidence_bundle["repos"][1]
            evidence_b = repo_b["evidence"][0]["evidence_id"]
            title = request.title or f"{request.repo_ids[0]} vs. {request.repo_ids[1]}"
            return f"""# {title}

## Executive Summary

- **shared_different**: Both fixture repositories expose readme evidence, but {repo_a["repo_id"]} anchors it in README.md while {repo_b["repo_id"]} anchors a separate source record in README.md. Implication (design_intent): The pair should be compared as source-backed documentation surfaces before making deeper workflow claims. (evidence:{evidence_id}, evidence:{evidence_b})

## Architecture Comparison

- **shared_same**: Both repositories provide source evidence for their top-level README surface. Implication (discoverability): Analysts can begin with comparable README evidence before following operation-specific evidence. (evidence:{evidence_id}, evidence:{evidence_b})

## Workflow Comparison

- **shared_same**: Neither mocked fixture contributes workflow-specific evidence beyond the README records in this test bundle. Implication (trade_off): The report should avoid workflow conclusions when only README evidence is present. (evidence:{evidence_id}, evidence:{evidence_b})

## Skill/Command Comparison

- **shared_same**: The mocked fixture bundle does not expose skill or command evidence for either repository. Implication (trade_off): Skill comparison is intentionally bounded by the selected evidence pack. (evidence:{evidence_id}, evidence:{evidence_b})

## Evolution Comparison

- **shared_same**: The mocked fixture bundle has no commit-backed evolution evidence for either repository. Implication (trade_off): Evolution claims require additional timeline artifacts before comparison. (evidence:{evidence_id}, evidence:{evidence_b})

## Evidence Appendix

- evidence:{evidence_id}
- evidence:{evidence_b}

## Source Appendix

- evidence:{evidence_id} | repo:`{repo_a["repo_id"]}` | `README.md:1-1` | commit: not available | kind:`readme`
- evidence:{evidence_b} | repo:`{repo_b["repo_id"]}` | `README.md:1-1` | commit: not available | kind:`readme`

## Unsupported Claims

- None.
"""
        title = request.title or f"Mock {request.report_type}"
        return f"""# {title}

## Executive Summary

- {request.report_type} generated for {", ".join(request.repo_ids)}. (evidence:{evidence_id})

## Architecture Map

- The repo has a documented entry point. (evidence:{evidence_id})
- This unsupported architecture claim has no citation.

## Workflow Map

- Workflow analysis is bounded by available evidence. (evidence:{evidence_id})

## Skill/Command Map

- Skill and command claims use stored evidence only. (evidence:{evidence_id})

## Evolution Analysis

- Evolution details are not inferred beyond evidence. (evidence:{evidence_id})

## Evidence Appendix

- evidence:{evidence_id}

## Source Appendix

- evidence:{evidence_id} | repo:`{request.repo_ids[0]}` | `README.md:1-1` | commit: not available | kind:`readme`

## Unsupported Claims

- None.
"""


class UnsupportedOnlyRunner:
    async def generate(self, *, request: ReportGenerationRequest, evidence_bundle: dict, tools: list) -> str:
        del evidence_bundle, tools
        return f"""# {request.title or "Broken Report"}

## Unsupported Claims

- This generated report failed to cite repository evidence.
- The generated comparison omitted required sections.
"""


class SlowComparisonRunner:
    async def generate(self, *, request: ReportGenerationRequest, evidence_bundle: dict, tools: list) -> str:
        del request, evidence_bundle, tools
        await asyncio.sleep(0.2)
        return "# Too late"


class DegenerateThenFixedComparisonRunner:
    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, *, request: ReportGenerationRequest, evidence_bundle: dict, tools: list) -> str:
        del tools
        self.calls += 1
        repo_a = evidence_bundle["repos"][0]
        repo_b = evidence_bundle["repos"][1]
        evidence_a = repo_a["evidence"][0]["evidence_id"]
        evidence_b = repo_b["evidence"][0]["evidence_id"]
        implication = (
            "design_intent"
            if self.calls == 1
            else "This points to a documentation governance tradeoff: the comparison can discuss orientation behavior, but it cannot infer runtime design without stronger execution evidence."
        )
        return f"""# {request.title or "Comparison"}

## Executive Summary

- **shared_different**: Both fixture repositories expose readme evidence, but {repo_a["repo_id"]} and {repo_b["repo_id"]} anchor it in separate README records. Implication (design_intent): {implication}. (evidence:{evidence_a}, evidence:{evidence_b})

## Architecture Comparison

- **shared_same**: Both repositories provide source evidence for their top-level README surface. Implication (discoverability): The comparable root documentation reduces orientation cost for analysts before they inspect deeper operation evidence. (evidence:{evidence_a}, evidence:{evidence_b})

## Workflow Comparison

- **shared_same**: Neither mocked fixture contributes workflow-specific evidence beyond README records. Implication (trade_off): This evidence gap prevents a responsible workflow comparison without additional artifacts. (evidence:{evidence_a}, evidence:{evidence_b})

## Skill/Command Comparison

- **shared_same**: The mocked fixture bundle does not expose skill or command evidence for either repository. Implication (trade_off): The comparison should preserve that limit instead of inventing skill behavior. (evidence:{evidence_a}, evidence:{evidence_b})

## Evolution Comparison

- **shared_same**: The mocked fixture bundle has no commit-backed evolution evidence for either repository. Implication (trade_off): Evolution comparison needs timeline artifacts because otherwise analysts cannot distinguish real change behavior from a missing evidence gap. (evidence:{evidence_a}, evidence:{evidence_b})

## Evidence Appendix

- evidence:{evidence_a}
- evidence:{evidence_b}

## Source Appendix

- evidence:{evidence_a} | repo:`{repo_a["repo_id"]}` | `README.md:1-1` | commit: not available | kind:`readme`
- evidence:{evidence_b} | repo:`{repo_b["repo_id"]}` | `README.md:1-1` | commit: not available | kind:`readme`

## Unsupported Claims

- None.
"""


class LowDiversityThenFixedComparisonRunner:
    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, *, request: ReportGenerationRequest, evidence_bundle: dict, tools: list) -> str:
        del tools
        self.calls += 1
        repo_a = evidence_bundle["repos"][0]
        repo_b = evidence_bundle["repos"][1]
        evidence_a = repo_a["evidence"][0]["evidence_id"]
        evidence_b = repo_b["evidence"][0]["evidence_id"]
        kinds = (
            ["design_intent"] * 5
            if self.calls == 1
            else ["design_intent", "behavioral_diff", "audience_diff", "trade_off", "discoverability"]
        )
        implications = {
            "design_intent": "This framing points to different design priorities for repository-level orientation.",
            "behavioral_diff": "This changes contributor behavior because one path starts from central guidance while the other depends on task-specific delegation.",
            "audience_diff": "This targets different readers: one favors maintainers scanning repository policy, while the other favors operators invoking specialized agents.",
            "trade_off": "The specialized model improves delegation precision, but it increases the burden to verify that roles are not repeated boilerplate.",
            "discoverability": "The shared root documentation placement reduces first-pass orientation cost before deeper evidence inspection.",
        }
        sections = [
            ("Executive Summary", "shared_different"),
            ("Architecture Comparison", "shared_different"),
            ("Workflow Comparison", "shared_different"),
            ("Skill/Command Comparison", "shared_different"),
            ("Evolution Comparison", "shared_same"),
        ]
        lines = [f"# {request.title or 'Comparison'}", ""]
        for index, (section, claim_type) in enumerate(sections):
            kind = kinds[index]
            lines.extend(
                [
                    f"## {section}",
                    "",
                    (
                        f"- **{claim_type}**: Both fixture repositories expose comparable README evidence, "
                        f"but {repo_a['repo_id']} and {repo_b['repo_id']} route analyst attention through different "
                        f"source records. Implication ({kind}): {implications[kind]} "
                        f"(evidence:{evidence_a}, evidence:{evidence_b})"
                    ),
                    "",
                ]
            )
        lines.extend(
            [
                "## Evidence Appendix",
                "",
                f"- evidence:{evidence_a}",
                f"- evidence:{evidence_b}",
                "",
                "## Source Appendix",
                "",
                f"- evidence:{evidence_a} | repo:`{repo_a['repo_id']}` | `README.md:1-1` | commit: not available | kind:`readme`",
                f"- evidence:{evidence_b} | repo:`{repo_b['repo_id']}` | `README.md:1-1` | commit: not available | kind:`readme`",
                "",
                "## Unsupported Claims",
                "",
                "- None.",
            ]
        )
        return "\n".join(lines)


class LowDiversityThenFailingRefinementRunner(LowDiversityThenFixedComparisonRunner):
    async def generate(self, *, request: ReportGenerationRequest, evidence_bundle: dict, tools: list) -> str:
        if self.calls >= 1:
            self.calls += 1
            raise ValueError("structured refinement output omitted required fields")
        return await super().generate(request=request, evidence_bundle=evidence_bundle, tools=tools)


class HardFailComparisonRunner:
    async def generate(self, *, request: ReportGenerationRequest, evidence_bundle: dict, tools: list) -> str:
        del tools
        repo_a = evidence_bundle["repos"][0]
        repo_b = evidence_bundle["repos"][1]
        evidence_a = repo_a["evidence"][0]["evidence_id"]
        evidence_b = repo_b["evidence"][0]["evidence_id"]
        return f"""# {request.title or "Comparison"}

## Architecture Comparison

- **shared_different**: Both repositories expose README evidence, but {repo_a["repo_id"]} frames governance centrally while {repo_b["repo_id"]} uses a separate repository surface. Implication (audience_diff): This targets different readers because maintainers get a central policy path while external users inspect a separate integration surface. (evidence:{evidence_a}, evidence:{evidence_b})

## Workflow Comparison

- **shared_different**: Both repositories expose workflow evidence through README records. Implication (design_intent): design_intent. (evidence:{evidence_a}, evidence:{evidence_b})

## Skill/Command Comparison

- **shared_same**: Both repositories expose skill evidence through README records. Implication (design_intent): design_intent. (evidence:{evidence_a}, evidence:{evidence_b})

## Evolution Comparison

- **quantitative_diff**: Both repositories expose evolution evidence through README records. Implication (design_intent): design_intent. (evidence:{evidence_a}, evidence:{evidence_b})

## Evidence Appendix

- evidence:{evidence_a}
- evidence:{evidence_b}

## Source Appendix

- evidence:{evidence_a} | repo:`{repo_a["repo_id"]}` | `README.md:1-1` | commit: not available | kind:`readme`
- evidence:{evidence_b} | repo:`{repo_b["repo_id"]}` | `README.md:1-1` | commit: not available | kind:`readme`

## Unsupported Claims

- None.
"""


class SoftWarnComparisonRunner:
    async def generate(self, *, request: ReportGenerationRequest, evidence_bundle: dict, tools: list) -> str:
        del tools
        repo_a = evidence_bundle["repos"][0]
        repo_b = evidence_bundle["repos"][1]
        evidence_a = repo_a["evidence"][0]["evidence_id"]
        evidence_b = repo_b["evidence"][0]["evidence_id"]
        return f"""# {request.title or "Comparison"}

## Architecture Comparison

- **shared_different**: The architectural divergence suggests a trade-off between built-in orchestration ownership and extensibility via plugin-marketplace integration. Implication (trade_off): Trade-offs between internal orchestration control and external extensibility. (evidence:{evidence_a}, evidence:{evidence_b})

## Workflow Comparison

- **shared_different**: Both repositories expose workflow surfaces, but one centralizes planning while the other distributes plugin execution. Implication (design_intent): Differences in how workflows are discovered and executed by agents. (evidence:{evidence_a}, evidence:{evidence_b})

## Skill/Command Comparison

- **shared_different**: Both repositories expose skill surfaces, but one centralizes Team Mode while the other distributes plugin integration. Implication (design_intent): Differences in how skills are discovered and executed by agents. (evidence:{evidence_a}, evidence:{evidence_b})

## Evolution Comparison

- **shared_different**: Both repositories expose release documentation, but one uses repository release notes while the other anchors versioned plugin docs. Implication (design_intent): Different release documentation practices reflect alternative maintenance workflows. (evidence:{evidence_a}, evidence:{evidence_b})

## Evidence Appendix

- evidence:{evidence_a}
- evidence:{evidence_b}

## Source Appendix

- evidence:{evidence_a} | repo:`{repo_a["repo_id"]}` | `README.md:1-1` | commit: not available | kind:`readme`
- evidence:{evidence_b} | repo:`{repo_b["repo_id"]}` | `README.md:1-1` | commit: not available | kind:`readme`

## Unsupported Claims

- None.
"""


def sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'reports.db'}"


async def seed_repo_with_evidence(database_url: str, repo_id: str, repo_path: Path) -> str:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    evidence_id = f"evidence-{repo_id}"
    async with sessionmaker() as session:
        session.add(
            Repo(
                repo_id=repo_id,
                display_name=repo_id,
                local_path=str(repo_path),
                upstream_url=None,
                read_only=True,
            )
        )
        session.add(
            Evidence(
                evidence_id=evidence_id,
                repo_id=repo_id,
                source_path="README.md",
                start_line=1,
                end_line=1,
                evidence_kind="readme",
                metadata_json={"name": "README"},
            )
        )
        await session.commit()
    await engine.dispose()
    return evidence_id


def make_repo(tmp_path: Path, repo_id: str) -> Path:
    repo_path = tmp_path / repo_id
    repo_path.mkdir()
    (repo_path / "README.md").write_text(f"# {repo_id}\n\nFixture repo.\n", encoding="utf-8")
    return repo_path


def test_collect_evidence_bundle_records_sampling_summary(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_path = make_repo(tmp_path, "fixture-oh-my-codex")
    asyncio.run(seed_repo_with_many_evidence(database_url, "fixture-oh-my-codex", repo_path, count=12))

    async def exercise() -> dict:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            context = ReportAgentContext(
                sessionmaker=sessionmaker,
                artifact_store=ArtifactStore(tmp_path / "artifacts"),
                max_evidence_per_repo=5,
            )
            return await collect_evidence_bundle(context, ["fixture-oh-my-codex"])
        finally:
            await engine.dispose()

    bundle = asyncio.run(exercise())
    repo = bundle["repos"][0]

    assert len(repo["evidence"]) == 5
    assert repo["evidence_sampling"]["total_evidence_count"] == 12
    assert repo["evidence_sampling"]["selected_evidence_count"] == 5
    assert repo["evidence_sampling"]["max_evidence_per_repo"] == 5
    prompt = _render_agent_prompt(
        ReportGenerationRequest(report_type="repo_teardown", repo_ids=["fixture-oh-my-codex"]),
        bundle,
    )
    assert "Evidence sampling: 5 of 12 records selected" in prompt


def test_comparison_evidence_bundle_uses_family_quota_and_snippets(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-claudecode")
    repo_b = make_repo(tmp_path, "fixture-superpowers")

    async def seed() -> None:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            async with sessionmaker() as session:
                session.add_all(
                    [
                        Repo(repo_id="fixture-oh-my-claudecode", display_name="A", local_path=str(repo_a), read_only=True),
                        Repo(repo_id="fixture-superpowers", display_name="B", local_path=str(repo_b), read_only=True),
                    ]
                )
                families = {
                    "agent_role": "agents",
                    "skill": "skills",
                    "command": "commands",
                    "workflow": "workflows",
                    "hook": "hooks",
                }
                for repo_id, repo_path in (("fixture-oh-my-claudecode", repo_a), ("fixture-superpowers", repo_b)):
                    for kind, directory in families.items():
                        count = 24 if kind == "agent_role" else 8
                        for index in range(count):
                            relative = f"{directory}/{index:02d}.md"
                            path = repo_path / relative
                            path.parent.mkdir(parents=True, exist_ok=True)
                            path.write_text(
                                f"# {kind} {index}\n\nThis {kind} line is specific source context for comparison.\n",
                                encoding="utf-8",
                            )
                            session.add(
                                Evidence(
                                    evidence_id=f"{repo_id}-{kind}-{index}",
                                    repo_id=repo_id,
                                    source_path=relative,
                                    start_line=1,
                                    end_line=3,
                                    evidence_kind=kind,
                                    metadata_json={"name": f"{kind} {index}", "confidence": 0.9},
                                )
                            )
                await session.commit()
        finally:
            await engine.dispose()

    asyncio.run(seed())

    async def exercise() -> dict:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            context = ReportAgentContext(
                sessionmaker=sessionmaker,
                artifact_store=ArtifactStore(tmp_path / "artifacts"),
                max_evidence_per_repo=24,
            )
            return await collect_evidence_bundle(
                context,
                ["fixture-oh-my-claudecode", "fixture-superpowers"],
            )
        finally:
            await engine.dispose()

    bundle = asyncio.run(exercise())
    for repo in bundle["repos"]:
        diagnostics = repo["evidence_sampling"]["comparison_selection_diagnostics"]
        family_counts = diagnostics["selected_counts_by_family"]
        assert len([family for family, count in family_counts.items() if count > 0]) >= 4
        assert family_counts["agent_role"] <= 12
        assert diagnostics["dominant_family_ratio"] <= 0.5

    prompt = _render_agent_prompt(
        ReportGenerationRequest(
            report_type="comparison",
            repo_ids=["fixture-oh-my-claudecode", "fixture-superpowers"],
        ),
        bundle,
    )

    assert "snippet:" in prompt
    assert "specific source context for comparison" in prompt


def test_comparison_salvage_keeps_good_sections_and_scaffolds_bad_sections() -> None:
    draft = """# Comparison

## Executive Summary

- **shared_different**: Repo A and repo B expose hooks in different files. Implication (design_intent): design_intent. (evidence:a-hook, evidence:b-hook)

## Architecture Comparison

- **shared_different**: Repo A places hook evidence in .github automation while repo B places hook evidence in root agent instructions. Implication (audience_diff): The placement separates host-scoped automation from repo-root agent guidance, so the projects optimize discovery for different operator entry points. (evidence:a-hook, evidence:b-hook)
"""
    scaffold = """# Comparison

## Executive Summary

- **shared_same**: Both repositories have enough source evidence for a bounded comparison. Implication (discoverability): This gives analysts a source-backed starting point before deeper behavior claims. (evidence:a-hook, evidence:b-hook)

## Architecture Comparison

- No comparative claim was available for this section in the current evidence bundle. (evidence:a-hook)

## Workflow Comparison

- No comparative claim was available for this section in the current evidence bundle. (evidence:a-hook)

## Skill/Command Comparison

- No comparative claim was available for this section in the current evidence bundle. (evidence:a-hook)

## Evolution Comparison

- No comparative claim was available for this section in the current evidence bundle. (evidence:a-hook)

## Evidence Appendix

- evidence:a-hook

## Source Appendix

- evidence:a-hook | repo:`a` | `hooks/a.md:1-2` | commit: not available | kind:`hook`

## Unsupported Claims

- None.
"""

    salvaged, decisions = _salvage_comparison_sections(
        draft_markdown=draft,
        scaffold_markdown=scaffold,
        fallback_reason="weak generated comparison",
    )

    assert "Implication (design_intent): design_intent" not in salvaged
    assert "host-scoped automation from repo-root agent guidance" in salvaged
    assert any(decision["section"] == "Executive Summary" and decision["action"] == "scaffolded" for decision in decisions)
    assert any(decision["section"] == "Architecture Comparison" and decision["action"] == "kept" for decision in decisions)


def test_comparison_subagents_are_schema_bound() -> None:
    subagents = build_report_subagents(tools=[], model="openai:gpt-5-nano", report_type="comparison")
    names = {str(subagent["name"]) for subagent in subagents}

    assert "surface_diff_analyst" in names
    assert "repo_architecture_analyst" not in names
    assert all(subagent.get("model") == "openai:gpt-5-nano" for subagent in subagents)
    schema_bound = [subagent for subagent in subagents if subagent["name"] != "comparison_report_writer"]
    assert all("response_format" in subagent for subagent in schema_bound)


def test_comparison_subagents_accept_role_specific_models() -> None:
    subagents = build_report_subagents(
        tools=[],
        model="openai:gpt-5-nano",
        models={
            "behavioral_diff_analyst": "openai:gpt-5-mini",
            "design_implication_analyst": "openai:gpt-5-mini",
            "comparison_report_writer": "openai:gpt-5-mini",
        },
        report_type="comparison",
    )
    by_name = {str(subagent["name"]): subagent for subagent in subagents}

    assert by_name["surface_diff_analyst"]["model"] == "openai:gpt-5-nano"
    assert by_name["behavioral_diff_analyst"]["model"] == "openai:gpt-5-mini"
    assert by_name["design_implication_analyst"]["model"] == "openai:gpt-5-mini"
    assert by_name["comparison_report_writer"]["model"] == "openai:gpt-5-mini"


def test_comparison_quality_detects_degenerate_implications() -> None:
    markdown = """# Comparison

## Executive Summary

- **shared_different**: Repo A and repo B expose the same workflow at different paths. Implication (design_intent): design_intent. (evidence:evidence-a, evidence:evidence-b)
"""

    issues = _comparison_claim_quality_issues(markdown)
    payload = _comparison_quality_payload(markdown, {"repos": []})

    assert issues
    assert "implication repeats the enum label" in issues[0]["issues"]
    assert payload["degenerate_implication_count"] == 1
    assert payload["quality_score"] < 80


def test_comparison_quality_drops_degenerate_claim_lines() -> None:
    markdown = """# Comparison

## Executive Summary

- **shared_different**: Repo A and repo B expose the same workflow at different paths. Implication (design_intent): design_intent. (evidence:evidence-a, evidence:evidence-b)
- **shared_same**: Both repositories keep top-level instructions in root documentation. Implication (discoverability): This shared placement reduces orientation cost because analysts can begin from root guidance before following operation-specific evidence. (evidence:evidence-a, evidence:evidence-b)
"""

    cleaned, dropped = _drop_degenerate_comparison_claim_lines(markdown)

    assert dropped == 1
    assert "Implication (design_intent): design_intent" not in cleaned
    assert "**shared_same**" in cleaned


def test_comparison_quality_keeps_structural_soft_warnings() -> None:
    markdown = """# Comparison

## Skill/Command Comparison

- **shared_different**: Both repositories expose agent role evidence, but repo-a anchors it at AGENTS.md:1-36 through the repo-root AGENTS.md instruction surface while repo-b anchors it at CLAUDE.md:1-2 through the repo-root CLAUDE.md instruction surface. Implication (audience_diff): Agent-role evidence on different source surfaces changes who the harness is optimized for first: reusable role libraries versus repository-level instructions. (evidence:evidence-a, evidence:evidence-b)
- **shared_different**: Repo A has workflow at path/a.md while Repo B has workflow at path/b.md. Implication (discoverability): Analysts should inspect path/a.md and path/b.md. (evidence:evidence-a)
"""

    issues = _comparison_claim_quality_issues(markdown)
    cleaned, dropped = _drop_degenerate_comparison_claim_lines(markdown)
    payload = _comparison_quality_payload(markdown, {"repos": []})

    assert not any(issue["statement"].startswith("Both repositories expose agent role") for issue in issues)
    assert any(issue["severity"] == "soft_warn" for issue in issues)
    assert dropped == 0
    assert "optimized for first" in cleaned
    assert payload["quality_issue_counts"]["hard_fail"] == 0
    assert payload["quality_issue_counts"]["soft_warn"] >= 1


def test_comparison_quality_flags_compressed_restatement_implications() -> None:
    lines = [
        "- **shared_different**: The architectural divergence suggests a trade-off between built-in orchestration ownership (OMC Team Mode) and extensibility via plugin-marketplace integration. Implication (trade_off): Trade-offs between internal orchestration control and external extensibility. (evidence:evidence-a, evidence:evidence-b)",
        "- **shared_different**: Both repositories expose skill surfaces, but one centralizes Team Mode while the other distributes plugin integration. Implication (design_intent): Differences in how skills are discovered and executed by agents. (evidence:evidence-a, evidence:evidence-b)",
        "- **shared_different**: Both repositories expose release documentation, but one uses repository release notes while the other anchors versioned plugin docs. Implication (design_intent): Different release documentation practices reflect alternative maintenance workflows. (evidence:evidence-a, evidence:evidence-b)",
    ]

    for line in lines:
        claim = _parse_comparative_claim_line(line)
        assert claim is not None
        issues = _claim_quality_issues_for_claim(claim)
        assert any(issue["severity"] == "soft_warn" for issue in issues)
        assert any("compresses the statement" in issue["reason"] for issue in issues)


def test_diversity_repair_diagnostics_target_overused_implication_kind() -> None:
    markdown = """# Comparison

## Architecture Comparison

- **shared_different**: Repo A centralizes orchestration while Repo B distributes plugin surfaces. Implication (design_intent): This reflects different design priorities for orchestration. (evidence:evidence-a, evidence:evidence-b)

## Workflow Comparison

- **shared_different**: Repo A uses a central workflow while Repo B delegates through plugin paths. Implication (design_intent): This reflects different design priorities for workflow routing. (evidence:evidence-a, evidence:evidence-b)

## Skill/Command Comparison

- **shared_different**: Repo A exposes CLI skills while Repo B exposes plugin skills. Implication (design_intent): This reflects different design priorities for skill discovery. (evidence:evidence-a, evidence:evidence-b)

## Evolution Comparison

- **shared_different**: Repo A evolves central instructions while Repo B evolves plugin documentation. Implication (design_intent): This reflects different design priorities for release governance. (evidence:evidence-a, evidence:evidence-b)
"""

    diagnostics = _diversity_repair_claim_diagnostics(markdown)

    assert diagnostics
    assert len(diagnostics) <= 4
    assert all(diagnostic["severity"] == "soft_warn" for diagnostic in diagnostics)
    assert all("behavioral_diff" in diagnostic["suggested_target_kinds"] for diagnostic in diagnostics)


def test_comparison_quality_rank_prefers_section_coverage() -> None:
    one_section = """# Comparison

## Executive Summary

- **shared_same**: Both repositories expose top-level instructions. Implication (discoverability): This shared placement reduces first-pass orientation cost for analysts comparing the repositories. (evidence:evidence-a)
"""
    full_coverage = """# Comparison

## Executive Summary

- **shared_same**: Both repositories expose top-level instructions. Implication (discoverability): This shared placement reduces first-pass orientation cost for analysts comparing the repositories. (evidence:evidence-a)

## Architecture Comparison

- **shared_different**: Repo A has workflow at path/a.md while Repo B has workflow at path/b.md. Implication (discoverability): Analysts should inspect path/a.md and path/b.md. (evidence:evidence-a)

## Workflow Comparison

- **shared_same**: Both repositories expose workflow evidence. Implication (discoverability): This keeps the workflow area available for source-backed follow-up comparison. (evidence:evidence-a)

## Skill/Command Comparison

- **shared_same**: Both repositories expose command evidence. Implication (discoverability): This keeps command surfaces available for source-backed follow-up comparison. (evidence:evidence-a)

## Evolution Comparison

- **shared_same**: Both repositories expose evolution evidence. Implication (discoverability): This keeps change history available for source-backed follow-up comparison. (evidence:evidence-a)
"""

    evidence_check = {"supported_claims": ["claim"], "missing_sections": []}

    assert _report_quality_rank(evidence_check, full_coverage) > _report_quality_rank(
        evidence_check,
        one_section,
    )


def test_comparison_section_coverage_excludes_executive_summary() -> None:
    markdown = """# Comparison

## Executive Summary

- **shared_same**: Both repositories expose top-level instructions. Implication (discoverability): This shared placement reduces first-pass orientation cost for analysts comparing the repositories. (evidence:evidence-a)

## Architecture Comparison

- **shared_different**: Repo A has workflow at path/a.md while Repo B has workflow at path/b.md. Implication (discoverability): Analysts should inspect path/a.md and path/b.md. (evidence:evidence-a)
"""

    coverage = _comparison_section_coverage(markdown)

    assert coverage["required"] == 4
    assert coverage["covered"] == 1
    assert "Executive Summary" not in coverage["claims_by_section"]
    assert coverage["total_claim_target"] == 8
    assert coverage["sections_below_target"] == [
        "Architecture Comparison",
        "Workflow Comparison",
        "Skill/Command Comparison",
        "Evolution Comparison",
    ]


def test_comparison_quality_payload_penalizes_low_claim_count() -> None:
    markdown = """# Comparison

## Architecture Comparison

- **shared_different**: Repo A has workflow at path/a.md while Repo B has workflow at path/b.md. Implication (trade_off): The split exposes a navigation trade-off because analysts need to inspect separate surfaces before comparing runtime behavior. (evidence:evidence-a)

## Workflow Comparison

- **shared_same**: Both repositories expose workflow evidence. Implication (discoverability): This keeps the workflow area available for source-backed follow-up comparison. (evidence:evidence-b)

## Skill/Command Comparison

- **shared_same**: Both repositories expose command evidence. Implication (design_intent): The shared command surface suggests both projects treat command invocation as a stable entry boundary. (evidence:evidence-c)

## Evolution Comparison

- **quantitative_diff**: Repo A and Repo B expose different release evidence. Implication (audience_diff): Different release surfaces change which maintainers can see evolution context first during review. (evidence:evidence-d)
"""

    payload = _comparison_quality_payload(markdown, {"repos": []})

    assert payload["narrative_claim_count"] == 4
    assert payload["section_coverage"]["covered"] == 4
    assert payload["section_coverage"]["total_claims"] == 4
    assert payload["section_coverage"]["total_claim_target"] == 8
    assert payload["quality_score"] < 90
    assert any("target comparative claims" in warning for warning in payload["quality_warnings"])


def test_comparison_template_does_not_emit_executive_count_highlights(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-codex")
    repo_b = make_repo(tmp_path, "fixture-superpowers")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_a))
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-superpowers", repo_b))

    async def exercise() -> str:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            context = ReportAgentContext(
                sessionmaker=sessionmaker,
                artifact_store=ArtifactStore(tmp_path / "artifacts"),
            )
            bundle = await collect_evidence_bundle(
                context,
                ["fixture-oh-my-codex", "fixture-superpowers"],
            )
            return _render_comparison_template(
                "Fixture Comparison",
                ReportGenerationRequest(
                    report_type="comparison",
                    repo_ids=["fixture-oh-my-codex", "fixture-superpowers"],
                ),
                bundle,
            )
        finally:
            await engine.dispose()

    markdown = asyncio.run(exercise())

    assert "claim-level comparison point" not in markdown


def test_comparison_quality_detects_report_level_implication_diversity() -> None:
    markdown = """# Comparison

## Executive Summary

- **shared_different**: Both repositories expose orchestration evidence. Implication (design_intent): This points to different design priorities for repository-level orchestration. (evidence:evidence-a)

## Architecture Comparison

- **shared_different**: Both repositories expose plugin evidence. Implication (design_intent): This points to different design priorities for plugin packaging. (evidence:evidence-a)

## Workflow Comparison

- **shared_different**: Both repositories expose workflow evidence. Implication (design_intent): This points to different design priorities for workflow activation. (evidence:evidence-a)

## Skill/Command Comparison

- **shared_different**: Both repositories expose skill evidence. Implication (design_intent): This points to different design priorities for skill invocation. (evidence:evidence-a)

## Evolution Comparison

- **shared_same**: Both repositories expose evolution evidence. Implication (design_intent): This points to shared design priorities for extensibility. (evidence:evidence-a)
"""

    diversity = _comparison_implication_diversity(markdown)
    payload = _comparison_quality_payload(markdown, {"repos": []})

    assert diversity["passed"] is False
    assert diversity["distinct_kind_count"] == 1
    assert diversity["required_distinct_kind_count"] == 3
    assert payload["implication_kind_distribution"]["design_intent"] == 5
    assert any("behavioral, audience, or trade-off" in warning for warning in payload["quality_warnings"])


def test_comparison_tools_surface_unique_and_paired_entities(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))

    async def exercise() -> tuple[dict, dict, dict]:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            async with sessionmaker() as session:
                session.add_all(
                    [
                        Repo(repo_id="repo-a", display_name="Repo A", local_path=str(tmp_path), read_only=True),
                        Repo(repo_id="repo-b", display_name="Repo B", local_path=str(tmp_path), read_only=True),
                        CanonicalEntity(
                            entity_uid="a-team",
                            repo_id="repo-a",
                            run_id="run-a",
                            entity_type="skill",
                            display_name="Team",
                            primary_path="skills/team/SKILL.md",
                            evidence_id=None,
                        ),
                        CanonicalEntity(
                            entity_uid="a-review",
                            repo_id="repo-a",
                            run_id="run-a",
                            entity_type="skill",
                            display_name="Review",
                            primary_path=".github/skills/review/SKILL.md",
                            evidence_id=None,
                        ),
                        CanonicalEntity(
                            entity_uid="b-team",
                            repo_id="repo-b",
                            run_id="run-b",
                            entity_type="skill",
                            display_name="Team",
                            primary_path="AGENTS.md",
                            evidence_id=None,
                        ),
                    ]
                )
                await session.commit()
            toolbox = ReportToolbox(ReportToolContext(sessionmaker=sessionmaker, artifact_store=ArtifactStore(tmp_path / "artifacts")))
            unique = await toolbox.find_unique_entities("repo-a", "repo-b", "skill")
            pairs = await toolbox.find_similar_entity_pairs("repo-a", "repo-b", "skill")
            distribution = await toolbox.count_distribution("repo-a", "skill", "surface_dir")
            return unique, pairs, distribution
        finally:
            await engine.dispose()

    unique, pairs, distribution = asyncio.run(exercise())

    assert unique["entities"][0]["display_name"] == "Review"
    assert pairs["pairs"][0]["repo_a_entity"]["display_name"] == "Team"
    assert pairs["pairs"][0]["surface_changed"] is True
    assert {item["key"]: item["count"] for item in distribution["distribution"]} == {"skills": 1, ".github/skills": 1}


async def seed_repo_with_many_evidence(database_url: str, repo_id: str, repo_path: Path, *, count: int) -> None:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            session.add(
                Repo(
                    repo_id=repo_id,
                    display_name=repo_id,
                    local_path=str(repo_path),
                    upstream_url=None,
                    read_only=True,
                )
            )
            for index in range(count):
                session.add(
                    Evidence(
                        evidence_id=f"evidence-{index}",
                        repo_id=repo_id,
                        source_path=f"skills/{index:02d}/SKILL.md",
                        start_line=1,
                        end_line=2,
                        evidence_kind="skill" if index % 2 else "workflow",
                        metadata_json={"name": f"evidence {index}"},
                    )
                )
            await session.commit()
    finally:
        await engine.dispose()


async def run_report_workflow_for_test(
    *,
    database_url: str,
    artifact_root: Path,
    reports_root: Path,
    run_id: str,
    request: ReportGenerationRequest,
    runner,
    timeout_seconds: float = 30,
) -> None:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    try:
        artifact_store = ArtifactStore(artifact_root)
        report_context = ReportAgentContext(
            sessionmaker=sessionmaker,
            artifact_store=artifact_store,
            qdrant_client=None,
            embedding_provider=None,
            neo4j_client=None,
            agent_mode="deepagents",
            model_name="test-model",
        )
        runtime_context = make_runtime_context(
            db_session_factory=sessionmaker,
            artifact_store=artifact_store,
            repo_cache_root=artifact_root.parent / "repos",
            reports_root=reports_root,
            model_settings={
                "report_request": request,
                "report_context": report_context,
                "report_runner": runner,
                "report_node_timeout_seconds": timeout_seconds,
            },
        )
        await run_report_workflow(run_id=run_id, context=runtime_context, database_url=database_url)
    finally:
        await engine.dispose()


def test_evidence_checker_moves_unsupported_claims() -> None:
    result = check_report_evidence(
        """# Report

## Executive Summary

- Supported claim. (evidence:abc123)
- Unsupported claim without citation.

## Architecture Map

- Another supported claim. (source:README.md)
"""
    )

    assert "- Unsupported claim without citation." in result.unsupported_claims
    assert "## Unsupported Claims" in result.checked_markdown
    assert "Unsupported claim without citation." in result.checked_markdown
    assert "Supported claim. (evidence:abc123)" in result.checked_markdown


def test_report_shape_does_not_append_placeholder_sections() -> None:
    shaped = ensure_report_shape(
        "# Report\n\n## Executive Summary\n\n- Supported. (evidence:abc123)\n",
        ReportGenerationRequest(report_type="repo_teardown", repo_ids=["fixture"]),
        {"repos": []},
    )

    assert "_No evidence-backed content generated._" not in shaped
    assert "## Architecture Map" not in shaped
    assert "## Unsupported Claims" in shaped


def test_comparison_agent_prompt_keeps_each_repo_evidence_visible() -> None:
    bundle = {
        "schema_version": 1,
        "repo_ids": ["fixture-oh-my-codex", "fixture-superpowers"],
        "repos": [
            {
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Oh My Codex",
                "read_only": True,
                "evidence": [
                    {
                        "evidence_id": f"omx-{index}",
                        "repo_id": "fixture-oh-my-codex",
                        "source_path": f"skills/{index}/SKILL.md",
                        "line_start": 1,
                        "line_end": 5,
                        "evidence_kind": "skill",
                        "metadata": {"name": f"Skill {index}", "large_note": "x" * 500},
                    }
                    for index in range(40)
                ],
                "artifacts": [],
            },
            {
                "repo_id": "fixture-superpowers",
                "display_name": "Superpowers",
                "read_only": True,
                "evidence": [
                    {
                        "evidence_id": "superpowers-1",
                        "repo_id": "fixture-superpowers",
                        "source_path": "CLAUDE.md",
                        "line_start": 10,
                        "line_end": 16,
                        "evidence_kind": "plugin_surface",
                        "metadata": {"name": "Superpowers instructions"},
                    }
                ],
                "artifacts": [],
            },
        ],
    }

    prompt = _render_agent_prompt(ReportGenerationRequest(report_type="comparison", repo_ids=bundle["repo_ids"]), bundle)

    assert "Return comparative claims only" in prompt
    assert "claim_type" in prompt
    assert "implication_kind" in prompt
    assert "primary_section" in prompt
    assert "Architecture Comparison" in prompt
    assert "REPO fixture-oh-my-codex" in prompt
    assert "REPO fixture-superpowers" in prompt
    assert "evidence:superpowers-1" in prompt
    assert "[truncated]" not in prompt


def test_comparison_coverage_removes_false_no_evidence_claims() -> None:
    bundle = {
        "schema_version": 1,
        "repo_ids": ["fixture-oh-my-codex", "fixture-superpowers"],
        "repos": [
            {
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Oh My Codex",
                "read_only": True,
                "evidence": [
                    {
                        "evidence_id": "omx-1",
                        "repo_id": "fixture-oh-my-codex",
                        "source_path": "README.md",
                        "line_start": 1,
                        "line_end": 3,
                        "evidence_kind": "readme",
                        "metadata": {"name": "README"},
                    }
                ],
                "artifacts": [],
            },
            {
                "repo_id": "fixture-superpowers",
                "display_name": "Superpowers",
                "read_only": True,
                "evidence": [
                    {
                        "evidence_id": "superpowers-1",
                        "repo_id": "fixture-superpowers",
                        "source_path": "CLAUDE.md",
                        "line_start": 10,
                        "line_end": 16,
                        "evidence_kind": "plugin_surface",
                        "metadata": {"name": "Superpowers instructions"},
                    }
                ],
                "artifacts": [],
            },
        ],
    }
    markdown = """# Comparison

## Executive Summary

- Oh My Codex is represented. (evidence:omx-1)

## Unsupported Claims

- Superpowers: claims about architecture could not be validated; no corresponding evidence_ids are present.
"""

    fixed = ensure_comparison_repo_coverage(
        markdown,
        ReportGenerationRequest(report_type="comparison", repo_ids=bundle["repo_ids"]),
        bundle,
    )
    checked = check_report_evidence(fixed, valid_markers=evidence_markers(bundle))

    assert "no corresponding evidence_ids" not in fixed
    assert "## Comparison Coverage" not in fixed
    assert "## Evolution Comparison" in fixed
    assert checked.unsupported_claims == []


def test_comparison_template_prefers_source_surface_differences() -> None:
    bundle = {
        "schema_version": 1,
        "repo_ids": ["fixture-oh-my-codex", "fixture-superpowers"],
        "repos": [
            {
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Oh My Codex",
                "read_only": True,
                "evidence": [
                    {
                        "evidence_id": "omx-agent-role",
                        "repo_id": "fixture-oh-my-codex",
                        "source_path": ".github/CLAUDE.md",
                        "line_start": 1,
                        "line_end": 10,
                        "evidence_kind": "agent_role",
                        "metadata": {"name": "GitHub instruction role"},
                    }
                ],
                "artifacts": [],
            },
            {
                "repo_id": "fixture-superpowers",
                "display_name": "Superpowers",
                "read_only": True,
                "evidence": [
                    {
                        "evidence_id": "superpowers-agent-role",
                        "repo_id": "fixture-superpowers",
                        "source_path": "AGENTS.md",
                        "line_start": 1,
                        "line_end": 12,
                        "evidence_kind": "agent_role",
                        "metadata": {"name": "Agent instruction role"},
                    }
                ],
                "artifacts": [],
            },
        ],
    }

    markdown = _render_comparison_template(
        "Fixture Comparison",
        ReportGenerationRequest(report_type="comparison", repo_ids=bundle["repo_ids"]),
        bundle,
    )

    assert "**shared_different**" in markdown
    assert "GitHub-scoped automation and instruction surface" in markdown
    assert "repo-root AGENTS.md instruction surface" in markdown
    assert "Implication (audience_diff)" in markdown
    assert markdown.count("Both repositories expose agent role evidence") == 1
    assert "surface surface" not in markdown
    assert "matching evidence records for this comparison area" not in markdown


def test_structured_report_accepts_artifact_backed_evolution_claims() -> None:
    bundle = {
        "schema_version": 1,
        "repo_ids": ["fixture"],
        "repos": [
            {
                "repo_id": "fixture",
                "display_name": "Fixture",
                "read_only": True,
                "evidence": [],
                "artifacts": [
                    {
                        "artifact_id": "artifact-1",
                        "kind": "evolution-index",
                        "sha256": "abc",
                        "run_id": "run-1",
                    }
                ],
            }
        ],
    }
    report = StructuredHarnessReport(
        title="Fixture Evolution",
        sections=[
            StructuredReportSection(
                heading="Evolution Analysis",
                claims=[
                    StructuredReportClaim(
                        text="Fixture evolution is bounded by the stored evolution index.",
                        artifact_ids=["artifact-1"],
                    )
                ],
            )
        ],
    )

    markdown = render_structured_report(report, ReportGenerationRequest(report_type="evolution_timeline", repo_ids=["fixture"]), bundle)
    checked = check_report_evidence(markdown, valid_markers=evidence_markers(bundle))

    assert "artifact:artifact-1" in markdown
    assert checked.unsupported_claims == []


def test_evidence_checker_allows_supported_claim_with_valid_marker() -> None:
    result = check_report_evidence(
        """# Report

## Executive Summary

- Supported architecture claim. (evidence:abc123)

## Architecture Map

- Supported map claim. (source:README.md)

## Workflow Map

- Supported workflow claim. (evidence:abc123)

## Skill/Command Map

- Supported command claim. (evidence:abc123)

## Evolution Analysis

- Supported evolution claim. (evidence:abc123)

## Evidence Appendix

- evidence:abc123

## Source Appendix

- evidence:abc123 | repo:`fixture` | `README.md:1-1` | commit: not available | kind:`readme`

## Unsupported Claims

- None.
""",
        valid_markers={"evidence:abc123", "source:README.md"},
    )

    assert result.status == "ready"
    assert result.unsupported_claims == []
    assert len(result.supported_claims) == 7


def test_repo_teardown_report_generation_api_with_mocked_deepagents(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_path = make_repo(tmp_path, "fixture-oh-my-codex")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_path))

    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )
    app.state.report_agent_runner = MockDeepAgentsRunner()

    with TestClient(app) as client:
        generated = client.post(
            "/api/reports/generate",
            json={"report_type": "repo_teardown", "repo_ids": ["fixture-oh-my-codex"], "title": "Fixture Teardown"},
        )
        assert generated.status_code == 202
        queued = generated.json()
        assert queued["status"] == "queued"

    asyncio.run(
        run_report_workflow_for_test(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            reports_root=tmp_path / "reports",
            run_id=queued["run_id"],
            request=ReportGenerationRequest(
                report_type="repo_teardown",
                repo_ids=["fixture-oh-my-codex"],
                title="Fixture Teardown",
            ),
            runner=MockDeepAgentsRunner(),
        )
    )

    with TestClient(app) as client:
        runs = client.get("/api/runs")
        report_runs = [run for run in runs.json() if run["kind"] == "report"]
        report_id = report_runs[0]["metadata_json"]["report_id"]
        fetched = client.get(f"/api/reports/{report_id}")
        listed = client.get(f"/api/reports?run_id={queued['run_id']}")

    body = fetched.json()
    assert body["report_type"] == "repo_teardown"
    assert body["artifact_id"]
    assert body["evidence_check_artifact_id"]
    assert body["evidence_check"]["unsupported_claims"]
    assert "## Unsupported Claims" in body["markdown"]
    assert "This unsupported architecture claim has no citation." in body["markdown"]
    assert "## Source Appendix" in body["markdown"]
    assert "README.md:1-1" in body["markdown"]
    assert fetched.status_code == 200
    assert fetched.json()["report_id"] == body["report_id"]
    assert listed.status_code == 200
    assert listed.json()[0]["report_id"] == body["report_id"]
    assert report_runs
    assert report_runs[0]["status"] == "succeeded"
    assert report_runs[0]["metadata_json"]["report_id"] == body["report_id"]
    workflow_state = report_runs[0]["metadata_json"]["workflow_state"]
    assert workflow_state["task_type"] == "report"
    assert "report_markdown" in workflow_state["artifact_refs"]
    assert "markdown" not in workflow_state


def test_comparison_report_generation_api_with_mocked_deepagents(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-codex")
    repo_b = make_repo(tmp_path, "fixture-superpowers")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_a))
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-superpowers", repo_b))

    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )
    app.state.report_agent_runner = MockDeepAgentsRunner()

    with TestClient(app) as client:
        response = client.post(
            "/api/compare",
            json={
                "repo_ids": ["fixture-oh-my-codex", "fixture-superpowers"],
                "title": "OMX vs Superpowers",
            },
        )
        assert response.status_code == 202
        queued = response.json()

    asyncio.run(
        run_report_workflow_for_test(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            reports_root=tmp_path / "reports",
            run_id=queued["run_id"],
            request=ReportGenerationRequest(
                report_type="comparison",
                repo_ids=["fixture-oh-my-codex", "fixture-superpowers"],
                title="OMX vs Superpowers",
            ),
            runner=MockDeepAgentsRunner(),
        )
    )

    with TestClient(app) as client:
        runs = client.get("/api/runs")
        comparison_runs = [run for run in runs.json() if run["kind"] == "comparison_report"]
        report_id = comparison_runs[0]["metadata_json"]["report_id"]
        response = client.get(f"/api/reports/{report_id}")
        events = client.get(f"/api/runs/{queued['run_id']}/events")

    assert response.status_code == 200
    body = response.json()
    assert body["report_type"] == "comparison"
    assert "OMX vs Superpowers" in body["markdown"]
    assert "**shared_" in body["markdown"] or "**quantitative_diff**" in body["markdown"] or "**unique_to_" in body["markdown"]
    assert "matching evidence records for this comparison area" not in body["markdown"]
    assert body["evidence_check"]["comparative_claims"]
    assert "## Source Appendix" in body["markdown"]
    assert "repo:`fixture-oh-my-codex`" in body["markdown"]
    assert "repo:`fixture-superpowers`" in body["markdown"]
    assert "evidence:evidence-fixture-superpowers" in body["markdown"]
    assert "generator_fallback" not in body["evidence_check"]
    assert body["evidence_check"]["deepagents"]["model"] == "test-model"
    assert body["evidence_check"]["deepagents"]["model_routing"]["orchestrator"] == "test-model"
    assert "estimated_model_cost_usd" in body["evidence_check"]["deepagents"]
    assert body["evidence_check"]["claim_flow"]["final_narrative_claims"] == body["evidence_check"]["narrative_claim_count"]
    assert events.status_code == 200
    event_types = {event["event_type"] for event in events.json()}
    assert "report_claim_flow" in event_types
    assert "report_generation_timing" in event_types
    assert any(
        event["event_type"] == "report_generation_timing"
        and event["payload_json"].get("result") == "deepagents_success"
        for event in events.json()
    )
    assert comparison_runs
    assert comparison_runs[0]["status"] == "succeeded"
    assert comparison_runs[0]["metadata_json"]["workflow_state"]["task_type"] == "comparison_report"


def test_comparison_report_timeout_records_timing_and_caps_fallback_quality(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-codex")
    repo_b = make_repo(tmp_path, "fixture-superpowers")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_a))
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-superpowers", repo_b))

    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/compare",
            json={
                "repo_ids": ["fixture-oh-my-codex", "fixture-superpowers"],
                "title": "Timeout Comparison",
            },
        )
        assert response.status_code == 202
        queued = response.json()

    asyncio.run(
        run_report_workflow_for_test(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            reports_root=tmp_path / "reports",
            run_id=queued["run_id"],
            request=ReportGenerationRequest(
                report_type="comparison",
                repo_ids=["fixture-oh-my-codex", "fixture-superpowers"],
                title="Timeout Comparison",
            ),
            runner=SlowComparisonRunner(),
            timeout_seconds=0.01,
        )
    )

    with TestClient(app) as client:
        runs = client.get("/api/runs")
        comparison_runs = [run for run in runs.json() if run["kind"] == "comparison_report"]
        report_id = comparison_runs[0]["metadata_json"]["report_id"]
        response = client.get(f"/api/reports/{report_id}")
        events = client.get(f"/api/runs/{queued['run_id']}/events")

    assert response.status_code == 200
    body = response.json()
    fallback = body["evidence_check"]["generator_fallback"]
    assert fallback["to"] == "deterministic"
    assert "timeout" in fallback["reason"].lower()
    assert body["evidence_check"]["quality_score"] <= 60
    assert body["evidence_check"]["score_breakdown"]["fallback_cap_applied"] is True
    assert body["evidence_check"]["score_breakdown"]["fallback_quality_cap"] == 60
    assert events.status_code == 200
    timing_results = [
        event["payload_json"].get("result")
        for event in events.json()
        if event["event_type"] == "report_generation_timing"
    ]
    assert "started" in timing_results
    assert "deepagents_timeout" in timing_results
    assert "fallback_success" in timing_results
    assert comparison_runs[0]["status"] == "succeeded"


def test_report_generation_falls_back_when_agent_output_has_no_supported_sections(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-codex")
    repo_b = make_repo(tmp_path, "fixture-superpowers")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_a))
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-superpowers", repo_b))

    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )
    app.state.report_agent_runner = UnsupportedOnlyRunner()

    with TestClient(app) as client:
        response = client.post(
            "/api/compare",
            json={
                "repo_ids": ["fixture-oh-my-codex", "fixture-superpowers"],
                "title": "Fallback Comparison",
            },
        )
        assert response.status_code == 202
        queued = response.json()

    asyncio.run(
        run_report_workflow_for_test(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            reports_root=tmp_path / "reports",
            run_id=queued["run_id"],
            request=ReportGenerationRequest(
                report_type="comparison",
                repo_ids=["fixture-oh-my-codex", "fixture-superpowers"],
                title="Fallback Comparison",
            ),
            runner=UnsupportedOnlyRunner(),
        )
    )

    with TestClient(app) as client:
        runs = client.get("/api/runs")
        comparison_runs = [run for run in runs.json() if run["kind"] == "comparison_report"]
        report_id = comparison_runs[0]["metadata_json"]["report_id"]
        response = client.get(f"/api/reports/{report_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready_with_quality_warnings"
    assert "generator_fallback" not in body["evidence_check"]
    assert body["evidence_check"]["deepagents"]["comparison_claim_scaffold"] is True
    assert body["evidence_check"]["comparative_claims"]
    assert "**shared_" in body["markdown"] or "**unique_to_" in body["markdown"] or "**quantitative_diff**" in body["markdown"]


def test_comparison_report_refines_degenerate_implication(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-codex")
    repo_b = make_repo(tmp_path, "fixture-superpowers")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_a))
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-superpowers", repo_b))

    async def exercise() -> ReportGenerationResult:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            context = ReportAgentContext(
                sessionmaker=sessionmaker,
                artifact_store=ArtifactStore(tmp_path / "artifacts"),
                model_name="gpt-5-nano",
                critic_model_name="gpt-4.1-nano",
                agent_mode="deepagents",
                max_refinement_rounds=2,
            )
            return await generate_report(
                context=context,
                request=ReportGenerationRequest(
                    report_type="comparison",
                    repo_ids=["fixture-oh-my-codex", "fixture-superpowers"],
                    title="Refined Comparison",
                ),
                runner=DegenerateThenFixedComparisonRunner(),
            )
        finally:
            await engine.dispose()

    result = asyncio.run(exercise())

    assert "Implication (design_intent): design_intent" not in result.markdown
    assert result.evidence_check["deepagents"]["refinement_rounds"] == 1
    assert result.evidence_check["deepagents"]["critic_model"] == "gpt-4.1-nano"
    assert result.evidence_check["degenerate_implication_count"] == 0
    assert result.evidence_check["claim_flow"]["final_narrative_claims"] == result.evidence_check["narrative_claim_count"]
    assert "section_claims_after_salvage" in result.evidence_check["claim_flow"]


def test_comparison_report_refines_low_implication_diversity(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-codex")
    repo_b = make_repo(tmp_path, "fixture-superpowers")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_a))
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-superpowers", repo_b))

    async def exercise() -> ReportGenerationResult:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            context = ReportAgentContext(
                sessionmaker=sessionmaker,
                artifact_store=ArtifactStore(tmp_path / "artifacts"),
                model_name="gpt-5-nano",
                critic_model_name="gpt-4.1-nano",
                agent_mode="deepagents",
                max_refinement_rounds=2,
            )
            return await generate_report(
                context=context,
                request=ReportGenerationRequest(
                    report_type="comparison",
                    repo_ids=["fixture-oh-my-codex", "fixture-superpowers"],
                    title="Diverse Comparison",
                ),
                runner=LowDiversityThenFixedComparisonRunner(),
            )
        finally:
            await engine.dispose()

    result = asyncio.run(exercise())

    diversity = result.evidence_check["implication_diversity"]
    assert result.evidence_check["deepagents"]["refinement_rounds"] == 1
    assert diversity["passed"] is True
    assert diversity["distinct_kind_count"] >= 3
    assert not any("leans on" in warning for warning in result.evidence_check["quality_warnings"])


def test_comparison_report_preserves_draft_when_refinement_fails(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-codex")
    repo_b = make_repo(tmp_path, "fixture-superpowers")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_a))
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-superpowers", repo_b))

    async def exercise() -> ReportGenerationResult:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            context = ReportAgentContext(
                sessionmaker=sessionmaker,
                artifact_store=ArtifactStore(tmp_path / "artifacts"),
                model_name="gpt-5-nano",
                critic_model_name="gpt-4.1-nano",
                agent_mode="deepagents",
                max_refinement_rounds=2,
            )
            return await generate_report(
                context=context,
                request=ReportGenerationRequest(
                    report_type="comparison",
                    repo_ids=["fixture-oh-my-codex", "fixture-superpowers"],
                    title="Preserved Comparison",
                ),
                runner=LowDiversityThenFailingRefinementRunner(),
            )
        finally:
            await engine.dispose()

    result = asyncio.run(exercise())

    assert "Both fixture repositories expose comparable README evidence" in result.markdown
    assert result.evidence_check["status"] == "ready_with_quality_warnings"
    assert result.evidence_check["deepagents"]["refinement_rounds"] == 1
    assert "structured refinement output omitted required fields" in result.evidence_check["deepagents"]["refinement_failure"]
    assert any("refinement failed" in warning for warning in result.evidence_check["quality_warnings"])


def test_comparison_report_repairs_hard_failed_claims_before_scaffold(tmp_path: Path, monkeypatch) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-codex")
    repo_b = make_repo(tmp_path, "fixture-superpowers")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_a))
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-superpowers", repo_b))

    async def fake_repair(*, markdown: str, diagnostics: list[dict], evidence_bundle: dict, model_name: str | None):
        del evidence_bundle, model_name
        repaired = markdown.replace(
            "Workflow Comparison\n\n- **shared_different**: Both repositories expose workflow evidence through README records. Implication (design_intent): design_intent.",
            "Workflow Comparison\n\n- **shared_different**: Both repositories expose workflow evidence through README records. Implication (behavioral_diff): This changes contributor behavior because one path starts from central guidance while the other depends on task-specific delegation.",
        ).replace(
            "Skill/Command Comparison\n\n- **shared_same**: Both repositories expose skill evidence through README records. Implication (design_intent): design_intent.",
            "Skill/Command Comparison\n\n- **shared_same**: Both repositories expose skill evidence through README records. Implication (audience_diff): This targets different operators because one flow favors maintainers scanning central policy while the other supports specialized agent users.",
        ).replace(
            "Evolution Comparison\n\n- **quantitative_diff**: Both repositories expose evolution evidence through README records. Implication (design_intent): design_intent.",
            "Evolution Comparison\n\n- **quantitative_diff**: Both repositories expose evolution evidence through README records. Implication (trade_off): This creates a trade-off because centralized evidence simplifies audit trails while distributed evidence better matches plugin evolution across tools.",
        )
        return repaired, [
            {
                "claim_index": diagnostic["claim_index"],
                "section": diagnostic["section"],
                "status": "accepted",
            }
            for diagnostic in diagnostics
        ]

    monkeypatch.setattr(report_agent_module, "_repair_hard_failed_comparison_claims", fake_repair)

    async def exercise() -> ReportGenerationResult:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            context = ReportAgentContext(
                sessionmaker=sessionmaker,
                artifact_store=ArtifactStore(tmp_path / "artifacts"),
                model_name="gpt-5-nano",
                critic_model_name="gpt-5-mini",
                agent_mode="deepagents",
                max_refinement_rounds=0,
            )
            return await generate_report(
                context=context,
                request=ReportGenerationRequest(
                    report_type="comparison",
                    repo_ids=["fixture-oh-my-codex", "fixture-superpowers"],
                    title="Repaired Comparison",
                ),
                runner=HardFailComparisonRunner(),
            )
        finally:
            await engine.dispose()

    result = asyncio.run(exercise())

    assert result.evidence_check["claim_flow"]["hard_fail_dropped"] == 0
    assert result.evidence_check["claim_flow"]["claim_repairs_accepted"] == 3
    assert len(result.evidence_check["claim_repair_attempts"]) == 3
    statuses = result.evidence_check["section_generation_status"]
    assert statuses["Workflow Comparison"]["status"] == "repaired"
    assert statuses["Skill/Command Comparison"]["status"] == "repaired"
    assert statuses["Evolution Comparison"]["status"] == "repaired"
    assert not any(status["status"] == "scaffolded" for status in statuses.values())
    assert "Implication (design_intent): design_intent" not in result.markdown
    assert not any("repaired 3 hard-failed claim" in warning for warning in result.evidence_check["quality_warnings"])
    assert any("repaired 3 hard-failed claim" in note for note in result.evidence_check["quality_notes"])


def test_comparison_report_repairs_soft_warning_claims_with_knockout(tmp_path: Path, monkeypatch) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-codex")
    repo_b = make_repo(tmp_path, "fixture-superpowers")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_a))
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-superpowers", repo_b))

    async def fake_repair(*, markdown: str, diagnostics: list[dict], evidence_bundle: dict, model_name: str | None):
        del evidence_bundle, model_name
        repaired = (
            markdown.replace(
                "Implication (trade_off): Trade-offs between internal orchestration control and external extensibility.",
                "Implication (trade_off): This creates a concrete operating trade-off because internal orchestration keeps team coordination predictable while plugin extensibility lets external integrators add capabilities without changing the core.",
            )
            .replace(
                "Implication (design_intent): Differences in how workflows are discovered and executed by agents.",
                "Implication (behavioral_diff): This changes contributor behavior because centralized planning gives one workflow entry point while distributed plugin execution requires agents to choose the appropriate plugin path for each task.",
            )
            .replace(
                "Implication (design_intent): Differences in how skills are discovered and executed by agents.",
                "Implication (audience_diff): This serves different operators because central Team Mode favors maintainers who want one command surface, while distributed plugins support integrators composing skills across tools.",
            )
            .replace(
                "Implication (design_intent): Different release documentation practices reflect alternative maintenance workflows.",
                "Implication (trade_off): This affects maintenance because repository release notes simplify local audit trails, while versioned plugin documentation better supports external users tracking compatibility across integrations.",
            )
        )
        return repaired, [
            {
                "claim_index": diagnostic["claim_index"],
                "section": diagnostic["section"],
                "status": "accepted",
                "repair_severity": diagnostic["severity"],
                "original_issues": diagnostic["issues"],
            }
            for diagnostic in diagnostics
        ]

    monkeypatch.setattr(report_agent_module, "_repair_hard_failed_comparison_claims", fake_repair)

    async def exercise() -> ReportGenerationResult:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            context = ReportAgentContext(
                sessionmaker=sessionmaker,
                artifact_store=ArtifactStore(tmp_path / "artifacts"),
                model_name="gpt-5-nano",
                critic_model_name="gpt-5-mini",
                agent_mode="deepagents",
                max_refinement_rounds=0,
            )
            return await generate_report(
                context=context,
                request=ReportGenerationRequest(
                    report_type="comparison",
                    repo_ids=["fixture-oh-my-codex", "fixture-superpowers"],
                    title="Soft-Repaired Comparison",
                ),
                runner=SoftWarnComparisonRunner(),
            )
        finally:
            await engine.dispose()

    result = asyncio.run(exercise())

    claim_flow = result.evidence_check["claim_flow"]
    assert claim_flow["hard_fail_dropped"] == 0
    assert len(claim_flow["soft_warning_diagnostics_before_repair"]) == 4
    assert claim_flow["soft_warning_repairs_accepted"] == 4
    assert result.evidence_check["quality_issue_counts"]["soft_warn"] == 0
    assert len(result.evidence_check["claim_repair_attempts"]) == 4
    assert all(attempt["repair_severity"] == "soft_warn" for attempt in result.evidence_check["claim_repair_attempts"])
    assert not any("claim(s) needing review" in warning for warning in result.evidence_check["quality_warnings"])
    assert any("claim(s) needing review" in note for note in result.evidence_check["quality_notes"])
    assert "Trade-offs between internal orchestration control and external extensibility" not in result.markdown


def test_successful_claim_repairs_are_quality_notes_not_warnings() -> None:
    adjusted = _apply_section_generation_quality_adjustments(
        {
            "status": "ready",
            "quality_score": 90,
            "quality_warnings": [],
            "quality_notes": [],
            "score_breakdown": {},
        },
        quality_decisions=[
            {
                "section": "Architecture Comparison",
                "action": "kept",
                "claim_count_before": 2,
                "claim_count_after": 2,
            }
        ],
        dropped_hard_fail_count=0,
        repair_attempts=[
            {
                "status": "accepted",
                "section": "Architecture Comparison",
                "repair_severity": "hard_fail",
            }
        ],
    )

    assert adjusted["status"] == "ready"
    assert adjusted["quality_warnings"] == []
    assert adjusted["quality_notes"] == [
        "comparison report repaired 1 hard-failed claim(s) before final rendering"
    ]


def test_structured_comparison_report_accepts_missing_implication_for_quality_gates() -> None:
    report = StructuredComparisonReport.model_validate(
        {
            "title": "Fixture Comparison",
            "sections": [
                {
                    "heading": "Executive Summary",
                    "claims": [
                        {
                            "claim_type": "shared_different",
                            "statement": "Repo A and repo B expose comparable surfaces in different files.",
                            "repo_a_evidence_ids": ["ev-a"],
                            "repo_b_evidence_ids": ["ev-b"],
                        }
                    ],
                }
            ],
        }
    )

    assert report.sections[0].claims[0].implication == ""
    assert report.sections[0].claims[0].implication_kind == "discoverability"


def test_structured_comparison_claim_flow_splits_rendered_and_non_rendered_claims() -> None:
    def claim(statement: str, *, primary_section: str = "architecture") -> dict[str, object]:
        return {
            "claim_type": "shared_different",
            "statement": statement,
            "implication": "This implication explains why the comparison point changes analyst behavior.",
            "implication_kind": "behavioral_diff",
            "primary_section": primary_section,
            "repo_a_evidence_ids": ["ev-a"],
            "repo_b_evidence_ids": ["ev-b"],
        }

    report = StructuredComparisonReport.model_validate(
        {
            "title": "Fixture Comparison",
            "sections": [
                {
                    "heading": "Architecture Comparison",
                    "claims": [
                        claim("Architecture claim one."),
                        claim("Architecture claim two."),
                    ],
                },
                {
                    "heading": "Workflow Comparison",
                    "claims": [
                        claim("Workflow claim one.", primary_section="workflow"),
                        claim("Workflow claim two.", primary_section="workflow"),
                    ],
                },
                {
                    "heading": "Skill/Command Comparison",
                    "claims": [
                        claim("Skill claim one.", primary_section="skill_command"),
                        claim("Skill claim two.", primary_section="skill_command"),
                    ],
                },
                {
                    "heading": "Evolution Comparison",
                    "claims": [
                        claim("Evolution claim one.", primary_section="evolution"),
                        claim("Evolution claim two.", primary_section="evolution"),
                    ],
                },
                {
                    "heading": "Evidence Appendix",
                    "claims": [
                        claim("Appendix claim one."),
                        claim("Appendix claim two."),
                    ],
                },
                {
                    "heading": "Unsupported Claims",
                    "claims": [
                        claim("Unsupported claim one."),
                        claim("Unsupported claim two."),
                    ],
                },
            ],
        }
    )

    flow = _structured_comparison_claim_flow(report)

    assert flow["deepagents_structured_claims"] == 12
    assert flow["deepagents_structured_claims_total"] == 12
    assert flow["deepagents_structured_core_claims"] == 8
    assert flow["deepagents_structured_render_eligible_claims"] == 8
    assert flow["deepagents_structured_non_rendered_claims"] == 4
    assert flow["deepagents_structured_non_rendered_claims_by_section"] == {
        "Evidence Appendix": 2,
        "Unsupported Claims": 2,
    }
    assert len(flow["deepagents_structured_non_rendered_claim_details"]) == 4


def test_deepagents_unavailable_falls_back_to_deterministic_report(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_path = make_repo(tmp_path, "fixture-oh-my-codex")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_path))

    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
            report_agent_mode="deepagents",
            report_model=None,
        )
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/reports/generate",
            json={"report_type": "repo_teardown", "repo_ids": ["fixture-oh-my-codex"], "title": "Unavailable LLM"},
        )
        assert response.status_code == 202
        queued = response.json()

    asyncio.run(
        run_report_workflow_for_test(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            reports_root=tmp_path / "reports",
            run_id=queued["run_id"],
            request=ReportGenerationRequest(
                report_type="repo_teardown",
                repo_ids=["fixture-oh-my-codex"],
                title="Unavailable LLM",
            ),
            runner=None,
        )
    )

    with TestClient(app) as client:
        runs = client.get("/api/runs")
        report_runs = [run for run in runs.json() if run["kind"] == "report"]
        report_id = report_runs[0]["metadata_json"]["report_id"]
        response = client.get(f"/api/reports/{report_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["evidence_check"]["generator_fallback"]["to"] == "deterministic"
    assert "OPENAI_API_KEY" in body["evidence_check"]["generator_fallback"]["reason"]
    assert "## Source Appendix" in body["markdown"]
    assert report_runs
    assert report_runs[0]["status"] == "succeeded"


def test_worker_processes_queued_comparison_report_run(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-codex")
    repo_b = make_repo(tmp_path, "fixture-superpowers")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_a))
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-superpowers", repo_b))

    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            reports_root=tmp_path / "reports",
            qdrant_url=":memory:",
        )
    )

    with TestClient(app) as client:
        queued = client.post(
            "/api/compare",
            json={
                "repo_ids": ["fixture-oh-my-codex", "fixture-superpowers"],
                "title": "Worker Comparison",
            },
        )
        assert queued.status_code == 202
        run_id = queued.json()["run_id"]

    processed = asyncio.run(
        run_once(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            reports_root=tmp_path / "reports",
        )
    )
    assert processed == run_id

    with TestClient(app) as client:
        run = client.get(f"/api/runs/{run_id}")
        reports = client.get(f"/api/reports?run_id={run_id}")

    assert run.status_code == 200
    assert run.json()["status"] == "succeeded"
    assert reports.status_code == 200
    assert reports.json()[0]["report_type"] == "comparison"


def test_reports_list_does_not_treat_analysis_reports_as_comparisons(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_a = make_repo(tmp_path, "fixture-oh-my-codex")
    repo_b = make_repo(tmp_path, "fixture-superpowers")
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-oh-my-codex", repo_a))
    asyncio.run(seed_repo_with_evidence(database_url, "fixture-superpowers", repo_b))
    asyncio.run(seed_legacy_report_rows(database_url))

    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )

    with TestClient(app) as client:
        comparison_reports = client.get("/api/reports?kind=comparison")
        all_reports = client.get("/api/reports")

    assert comparison_reports.status_code == 200
    assert [report["report_id"] for report in comparison_reports.json()] == ["legacy-comparison-report"]
    assert comparison_reports.json()[0]["report_type"] == "comparison"
    assert comparison_reports.json()[0]["repo_ids"] == ["fixture-oh-my-codex", "fixture-superpowers"]
    report_types = {report["report_id"]: report["report_type"] for report in all_reports.json()}
    assert report_types["legacy-file-map-report"] == "file_map"


async def seed_legacy_report_rows(database_url: str) -> None:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    now = utc_now()
    try:
        async with sessionmaker() as session:
            session.add_all(
                [
                    AnalysisRun(
                        run_id="analysis-run",
                        repo_id="fixture-oh-my-codex",
                        kind="analysis",
                        status="succeeded",
                        metadata_json={},
                        created_at=now,
                        updated_at=now,
                    ),
                    Artifact(
                        artifact_id="file-map-artifact",
                        kind="file-map",
                        media_type="text/markdown",
                        relative_path="reports/file-map.md",
                        sha256="file-map-sha",
                        size_bytes=10,
                        repo_id="fixture-oh-my-codex",
                        run_id="analysis-run",
                    ),
                    Report(
                        report_id="legacy-file-map-report",
                        title="File Map: fixture-oh-my-codex",
                        status="ready",
                        artifact_id="file-map-artifact",
                        run_id="analysis-run",
                    ),
                    AnalysisRun(
                        run_id="comparison-run",
                        repo_id=None,
                        kind="comparison_report",
                        status="succeeded",
                        metadata_json={"repo_ids": ["fixture-oh-my-codex", "fixture-superpowers"]},
                        created_at=now,
                        updated_at=now,
                    ),
                    Artifact(
                        artifact_id="comparison-artifact",
                        kind="deepagents-comparison",
                        media_type="text/markdown",
                        relative_path="reports/comparison.md",
                        sha256="comparison-sha",
                        size_bytes=10,
                        repo_id="fixture-oh-my-codex",
                        run_id="comparison-run",
                    ),
                    Report(
                        report_id="legacy-comparison-report",
                        title="Legacy Comparison",
                        status="ready",
                        artifact_id="comparison-artifact",
                        run_id="comparison-run",
                    ),
                ]
            )
            await session.commit()
    finally:
        await engine.dispose()


def test_reaper_fails_stale_running_report_runs(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))

    async def seed_and_reap() -> AnalysisRun | None:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            old = utc_now() - timedelta(minutes=10)
            async with sessionmaker() as session:
                session.add(
                    AnalysisRun(
                        run_id="stale-report-run",
                        repo_id=None,
                        kind="comparison_report",
                        status="running",
                        metadata_json={"report_type": "comparison", "repo_ids": ["a", "b"]},
                        created_at=old,
                        updated_at=old,
                    )
                )
                session.add(
                    AnalysisEvent(
                        event_id="stale-event",
                        run_id="stale-report-run",
                        sequence=1,
                        event_type="started",
                        message="write_report started.",
                        payload_json={"node": "write_report"},
                        created_at=old,
                    )
                )
                await session.commit()
            assert await reap_stale_report_runs(sessionmaker, stale_after_seconds=300) == 1
            async with sessionmaker() as session:
                return await session.get(AnalysisRun, "stale-report-run")
        finally:
            await engine.dispose()

    run = asyncio.run(seed_and_reap())
    assert run is not None
    assert run.status == "failed"
    assert "exceeded execution timeout" in run.metadata_json["error"]
