from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NOTE_RELATIVE_PATH = Path("research/notes/research-index.md")

Source = dict[str, Any]
Predicate = Callable[[Source], bool]


@dataclass(frozen=True)
class Section:
    title: str
    source_keys: tuple[str, ...]
    predicate: Predicate


HARNESS_ARCHITECTURE_PAPER_IDS = {
    "inside-the-scaffold",
    "building-ai-coding-agents-terminal",
    "architectural-design-decisions-agent-harnesses",
}

REPO_GRAPH_PAPER_IDS = {
    "kg-repo-level-code-generation",
    "repohyper",
    "llm-agents-improve-semantic-code-search",
    "blended-rag",
}

CODEBASE_UNDERSTANDING_REPO_ROLES = {
    "harness-reference",
    "teardown-reference",
    "repo-understanding-reference",
    "code-graph-reference",
    "evolution-reference",
    "code-rag-reference",
    "mcp-reference",
    "temporal-graph-reference",
    "repo-graph-paper-implementation",
    "graphrag-reference-list",
}


SECTIONS = (
    Section(
        title="Primary target repos",
        source_keys=("repos",),
        predicate=lambda source: source.get("role") == "primary-target",
    ),
    Section(
        title="Harness architecture papers",
        source_keys=("papers",),
        predicate=lambda source: source.get("id") in HARNESS_ARCHITECTURE_PAPER_IDS,
    ),
    Section(
        title="Repo graph / CodeRAG / GraphRAG papers",
        source_keys=("papers",),
        predicate=lambda source: source.get("id") in REPO_GRAPH_PAPER_IDS,
    ),
    Section(
        title="Codebase understanding repos",
        source_keys=("repos",),
        predicate=lambda source: source.get("role") in CODEBASE_UNDERSTANDING_REPO_ROLES,
    ),
    Section(
        title="LangGraph state references",
        source_keys=("docs",),
        predicate=lambda source: "langgraph" in set(source.get("tags", [])),
    ),
    Section(
        title="Qdrant references",
        source_keys=("docs", "repos"),
        predicate=lambda source: "qdrant" in set(source.get("tags", []))
        or source.get("role") == "qdrant-code-search-reference",
    ),
    Section(
        title="Codex references",
        source_keys=("docs", "repos"),
        predicate=lambda source: "codex" in set(source.get("tags", []))
        or source.get("role") == "codex-reference",
    ),
)


def default_note_path(project_root: Path) -> Path:
    return project_root / NOTE_RELATIVE_PATH


def project_root_for_manifest(manifest_path: Path) -> Path:
    resolved = manifest_path.expanduser().resolve()
    if resolved.parent.name == "research":
        return resolved.parent.parent
    return Path.cwd().resolve()


def render_research_index(manifest: dict[str, Any]) -> str:
    lines = [
        "# Research Index",
        "",
        "This deterministic index is generated from `research/sources.json`.",
        "It lists source metadata only and does not inspect downloaded PDFs or fetched repositories.",
        "",
    ]

    for section in SECTIONS:
        sources = []
        for source_key in section.source_keys:
            sources.extend(manifest.get(source_key, []))
        lines.extend(_render_section(section, sources))

    return "\n".join(lines).rstrip() + "\n"


def write_research_index(manifest: dict[str, Any], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_research_index(manifest), encoding="utf-8")
    return output_path


def _render_section(section: Section, sources: Iterable[Source]) -> list[str]:
    selected = sorted(
        (source for source in sources if section.predicate(source)),
        key=lambda source: str(source.get("id", "")),
    )

    lines = [f"## {section.title}", ""]
    if not selected:
        lines.extend(["_No sources matched this section._", ""])
        return lines

    for source in selected:
        lines.extend(_render_source(source))
    lines.append("")
    return lines


def _render_source(source: Source) -> list[str]:
    source_id = str(source.get("id", "unknown"))
    title = str(source.get("title") or source_id)
    url = str(source.get("url", ""))
    tags = source.get("tags", [])
    tag_text = ", ".join(str(tag) for tag in tags) if tags else "none"

    return [
        f"- **{title}**",
        f"  - id: `{source_id}`",
        f"  - tags: {tag_text}",
        f"  - url: {url}",
    ]
