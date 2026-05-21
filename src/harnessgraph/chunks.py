from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from harnessgraph.analysis_policy import policy_dict, policy_int, policy_str_set, policy_version
from harnessgraph.canonical import is_noisy_command_name

MAX_CHUNK_CHARS = policy_int("display_limits.chunk_chars", 12_000)
MAX_SOURCE_FILE_LINES = policy_int("display_limits.source_file_lines", 250)
SOURCE_CHUNK_CATEGORIES = policy_str_set("file_surfaces.source_chunk_categories")
AGENT_FILENAMES = policy_str_set("file_surfaces.agent_filenames")
PLUGIN_METADATA_FILENAMES = policy_str_set("file_surfaces.plugin_metadata_filenames")
PLUGIN_DIRS = policy_str_set("file_surfaces.plugin_dirs")
WORKFLOW_PATH_TERMS = policy_str_set("terms.workflow_path")
WORKFLOW_TEXT_TERMS = policy_str_set("terms.workflow_text")
HARNESS_SIGNAL_TERMS = policy_str_set("terms.harness_signal")
HARNESS_SIGNAL_SCORE_POLICY = policy_dict("retrieval.harness_signal_score")
HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
COMMAND_PATTERN = re.compile(r"(?<![:\w])(/[A-Za-z][A-Za-z0-9:_-]*(?:/[A-Za-z0-9:_-]+)*|[$][A-Za-z][A-Za-z0-9:_-]*)")


@dataclass(frozen=True)
class SourceChunk:
    text: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class MarkdownSection:
    title: str
    level: int
    line_start: int
    line_end: int
    heading_path: tuple[str, ...]


def build_chunks(repo_id: str, repo_path: Path, file_index: dict[str, Any], *, run_id: str | None = None) -> list[SourceChunk]:
    root = repo_path.expanduser().resolve()
    commit_sha = current_commit_sha(root)
    chunks: list[SourceChunk] = []

    for file_record in file_index.get("files", []):
        relative_path = str(file_record.get("path", ""))
        category = str(file_record.get("category", ""))
        if not relative_path:
            continue
        path = root / relative_path
        if not path.is_file():
            continue

        if _is_readme(relative_path):
            chunks.extend(
                _markdown_section_chunks(
                    repo_id,
                    run_id,
                    commit_sha,
                    path,
                    relative_path,
                    default_chunk_type="readme_section",
                    default_entity_type="concept",
                )
            )
        elif _is_skill(relative_path):
            chunks.extend(
                _markdown_section_chunks(
                    repo_id,
                    run_id,
                    commit_sha,
                    path,
                    relative_path,
                    default_chunk_type="skill_section",
                    default_entity_type="skill",
                )
            )
        elif _is_agents(relative_path):
            chunks.extend(
                _markdown_section_chunks(
                    repo_id,
                    run_id,
                    commit_sha,
                    path,
                    relative_path,
                    default_chunk_type="agent_instruction_section",
                    default_entity_type="agent_role",
                )
            )
        elif category == "docs" and _looks_like_workflow_doc(relative_path, path):
            chunks.extend(
                _markdown_section_chunks(
                    repo_id,
                    run_id,
                    commit_sha,
                    path,
                    relative_path,
                    default_chunk_type="workflow_doc_section",
                    default_entity_type="workflow",
                )
            )
        elif category == "commands" and _is_markdown(relative_path):
            chunks.extend(
                _markdown_section_chunks(
                    repo_id,
                    run_id,
                    commit_sha,
                    path,
                    relative_path,
                    default_chunk_type="command_doc_section",
                    default_entity_type="command",
                )
            )
        elif category == "hooks" and not _is_test_like(relative_path):
            chunks.append(
                _whole_file_chunk(
                    repo_id,
                    run_id,
                    commit_sha,
                    path,
                    relative_path,
                    "hook_script",
                    "hook",
                    heading_path=(PurePosixPath(relative_path).name,),
                )
            )
        elif category == "plugin_metadata":
            chunks.extend(_plugin_metadata_chunks(repo_id, run_id, commit_sha, path, relative_path))
        elif category in SOURCE_CHUNK_CATEGORIES and _source_file_is_searchable(path):
            chunks.append(
                _whole_file_chunk(
                    repo_id,
                    run_id,
                    commit_sha,
                    path,
                    relative_path,
                    "source_file",
                    "source_file",
                    heading_path=(PurePosixPath(relative_path).name,),
                )
            )

    return _dedupe_chunks(chunks)


def current_commit_sha(repo_path: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
            check=True,
            text=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip() or None


def _markdown_section_chunks(
    repo_id: str,
    run_id: str | None,
    commit_sha: str | None,
    path: Path,
    relative_path: str,
    *,
    default_chunk_type: str,
    default_entity_type: str,
) -> list[SourceChunk]:
    lines = _read_lines(path)
    if not lines:
        return []

    sections = _markdown_sections(lines, path.name)
    if not sections:
        sections = [
            MarkdownSection(
                title=path.name,
                level=1,
                line_start=1,
                line_end=len(lines),
                heading_path=(path.name,),
            )
        ]

    chunks: list[SourceChunk] = []
    for section in sections:
        section_lines = lines[section.line_start - 1 : section.line_end]
        section_text = "\n".join(section_lines)
        chunk_type, entity_type = _classify_markdown_section(
            relative_path,
            section,
            section_text,
            default_chunk_type=default_chunk_type,
            default_entity_type=default_entity_type,
        )
        entity_name = section.heading_path[-1] if section.heading_path else section.title
        chunks.append(
            _chunk_from_lines(
                repo_id,
                run_id,
                commit_sha,
                relative_path,
                chunk_type,
                entity_type,
                entity_name,
                lines,
                section.line_start,
                section.line_end,
                heading_path=section.heading_path,
            )
        )
        if default_entity_type != "command":
            chunks.extend(
                _command_chunks_from_section(
                    repo_id,
                    run_id,
                    commit_sha,
                    relative_path,
                    lines,
                    section,
                    section_text,
                )
            )
    return chunks


def _plugin_metadata_chunks(
    repo_id: str,
    run_id: str | None,
    commit_sha: str | None,
    path: Path,
    relative_path: str,
) -> list[SourceChunk]:
    lines = _read_lines(path)
    if not lines:
        return []

    chunks = [
        _chunk_from_lines(
            repo_id,
            run_id,
            commit_sha,
            relative_path,
            "plugin_metadata_file",
            "plugin_surface",
            PurePosixPath(relative_path).name,
            lines,
            1,
            len(lines),
            heading_path=(_plugin_surface_name(relative_path), PurePosixPath(relative_path).name),
        )
    ]
    if path.suffix.lower() == ".json":
        try:
            parsed = json.loads("\n".join(lines))
        except json.JSONDecodeError:
            return chunks
        if isinstance(parsed, dict):
            for key, value in sorted(parsed.items(), key=lambda item: str(item[0])):
                text = json.dumps({key: value}, indent=2, sort_keys=True)
                chunks.append(
                    _make_chunk(
                        repo_id=repo_id,
                        run_id=run_id,
                        commit_sha=commit_sha,
                        path=relative_path,
                        line_start=1,
                        line_end=len(lines),
                        chunk_type=_plugin_object_chunk_type(str(key)),
                        entity_type=_plugin_object_entity_type(str(key)),
                        entity_id=f"{relative_path}:/{key}",
                        entity_name=str(key),
                        heading_path=(_plugin_surface_name(relative_path), str(key)),
                        text=text,
                    )
                )
    return chunks


def _whole_file_chunk(
    repo_id: str,
    run_id: str | None,
    commit_sha: str | None,
    path: Path,
    relative_path: str,
    chunk_type: str,
    entity_type: str,
    *,
    heading_path: tuple[str, ...],
) -> SourceChunk:
    lines = _read_lines(path)
    return _chunk_from_lines(
        repo_id,
        run_id,
        commit_sha,
        relative_path,
        chunk_type,
        entity_type,
        PurePosixPath(relative_path).name,
        lines,
        1,
        len(lines),
        heading_path=heading_path,
    )


def _chunk_from_lines(
    repo_id: str,
    run_id: str | None,
    commit_sha: str | None,
    relative_path: str,
    chunk_type: str,
    entity_type: str,
    entity_name: str,
    lines: list[str],
    start_line: int,
    end_line: int,
    *,
    heading_path: tuple[str, ...],
) -> SourceChunk:
    text = "\n".join(lines[start_line - 1 : end_line]).strip()
    if len(text) > MAX_CHUNK_CHARS:
        text = text[:MAX_CHUNK_CHARS]
    return _make_chunk(
        repo_id=repo_id,
        run_id=run_id,
        commit_sha=commit_sha,
        path=relative_path,
        line_start=start_line,
        line_end=end_line,
        chunk_type=chunk_type,
        entity_type=entity_type,
        entity_id=f"{relative_path}:{start_line}",
        entity_name=entity_name,
        heading_path=heading_path,
        text=f"{entity_name}\n\n{text}" if entity_name and entity_name not in text[: len(entity_name) + 4] else text,
    )


def _make_chunk(
    *,
    repo_id: str,
    run_id: str | None,
    commit_sha: str | None,
    path: str,
    line_start: int,
    line_end: int,
    entity_type: str,
    entity_id: str,
    entity_name: str,
    chunk_type: str,
    heading_path: tuple[str, ...],
    text: str,
) -> SourceChunk:
    normalized_heading_path = tuple(part.strip() for part in heading_path if part.strip())
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    snippet_hash = hashlib.sha256(_snippet_material(text).encode("utf-8")).hexdigest()
    chunk_material = f"{repo_id}\0{run_id or ''}\0{commit_sha or ''}\0{path}\0{line_start}\0{line_end}\0{chunk_type}\0{text_hash}"
    chunk_hash = hashlib.sha256(chunk_material.encode("utf-8")).hexdigest()
    evidence_id = _evidence_id(repo_id, path, line_start, line_end, snippet_hash, commit_sha, entity_type, chunk_type)
    harness_signal_score = _harness_signal_score(path, normalized_heading_path, entity_type, chunk_type, text)
    return SourceChunk(
        text=text,
        payload={
            "schema_version": 1,
            "policy_version": policy_version(),
            "repo_id": repo_id,
            "run_id": run_id,
            "commit_sha": commit_sha,
            "path": path,
            "line_start": line_start,
            "line_end": line_end,
            "heading_path": list(normalized_heading_path),
            "entity_type": entity_type,
            "entity_id": entity_id,
            "entity_name": entity_name,
            "chunk_type": chunk_type,
            "chunk_hash": chunk_hash,
            "text_hash": text_hash,
            "snippet_hash": snippet_hash,
            "evidence_id": evidence_id,
            "harness_signal_score": harness_signal_score,
            "text_preview": text[:700],
        },
    )


def _markdown_sections(lines: list[str], fallback_name: str) -> list[MarkdownSection]:
    headings: list[tuple[int, int, str]] = []
    for line_number, line in enumerate(lines, start=1):
        match = HEADING_PATTERN.match(line.strip())
        if match:
            title = match.group(2).strip().strip("#").strip()
            if title:
                headings.append((line_number, len(match.group(1)), title))

    if not headings:
        return []

    sections: list[MarkdownSection] = []
    stack: list[tuple[int, str]] = []
    if headings[0][0] > 1:
        sections.append(
            MarkdownSection(
                title=f"{fallback_name} preamble",
                level=1,
                line_start=1,
                line_end=headings[0][0] - 1,
                heading_path=(fallback_name, "preamble"),
            )
        )

    for index, (start_line, level, title) in enumerate(headings):
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        end_line = headings[index + 1][0] - 1 if index + 1 < len(headings) else len(lines)
        sections.append(
            MarkdownSection(
                title=title,
                level=level,
                line_start=start_line,
                line_end=end_line,
                heading_path=tuple(item[1] for item in stack),
            )
        )
    return sections


def _classify_markdown_section(
    relative_path: str,
    section: MarkdownSection,
    section_text: str,
    *,
    default_chunk_type: str,
    default_entity_type: str,
) -> tuple[str, str]:
    haystack = f"{relative_path}\n{' > '.join(section.heading_path)}\n{section_text}".lower()
    if _is_agents(relative_path):
        return "agent_instruction_section", "agent_role"
    if _is_skill(relative_path):
        if _contains_any(haystack, WORKFLOW_TEXT_TERMS):
            return "skill_workflow_section", "workflow"
        return "skill_section", "skill"
    if _contains_any(haystack, {"/", "$"}) and COMMAND_PATTERN.search(section_text):
        return "command_doc_section", "command"
    if _contains_any(haystack, WORKFLOW_TEXT_TERMS):
        return "workflow_doc_section", "workflow"
    return default_chunk_type, default_entity_type


def _command_chunks_from_section(
    repo_id: str,
    run_id: str | None,
    commit_sha: str | None,
    relative_path: str,
    lines: list[str],
    section: MarkdownSection,
    section_text: str,
) -> list[SourceChunk]:
    command_names = sorted(
        {
            match.group(1)
            for match in COMMAND_PATTERN.finditer(section_text)
            if not is_noisy_command_name(match.group(1))
        }
    )
    chunks: list[SourceChunk] = []
    section_body = section_text or "\n".join(lines[section.line_start - 1 : section.line_end])
    for command_name in command_names:
        chunks.append(
            _make_chunk(
                repo_id=repo_id,
                run_id=run_id,
                commit_sha=commit_sha,
                path=relative_path,
                line_start=section.line_start,
                line_end=section.line_end,
                chunk_type="command_mention",
                entity_type="command",
                entity_id=f"{relative_path}:{section.line_start}:{command_name}",
                entity_name=command_name,
                heading_path=(*section.heading_path, command_name),
                text=_bounded_text(f"{command_name}\n\n{section_body}"),
            )
        )
    return chunks


def _looks_like_workflow_doc(relative_path: str, path: Path) -> bool:
    parts = {part.lower() for part in PurePosixPath(relative_path).parts}
    name = PurePosixPath(relative_path).name.lower()
    if parts & WORKFLOW_PATH_TERMS or any(term in name for term in WORKFLOW_PATH_TERMS):
        return True
    if not _is_markdown(relative_path):
        return False
    text = "\n".join(_read_lines(path)[:240]).lower()
    return _contains_any(text, WORKFLOW_TEXT_TERMS)


def _source_file_is_searchable(path: Path) -> bool:
    lines = _read_lines(path)
    if not lines:
        return False
    return len(lines) <= MAX_SOURCE_FILE_LINES


def _plugin_object_chunk_type(key: str) -> str:
    lowered = key.lower()
    if lowered in {"commands", "slashcommands", "slash_commands", "prompts"}:
        return "plugin_command_metadata"
    if lowered in {"hooks", "hook"}:
        return "plugin_hook_metadata"
    return "plugin_metadata_object"


def _plugin_object_entity_type(key: str) -> str:
    lowered = key.lower()
    if lowered in {"commands", "slashcommands", "slash_commands", "prompts"}:
        return "command"
    if lowered in {"hooks", "hook"}:
        return "hook"
    return "plugin_surface"


def _plugin_surface_name(relative_path: str) -> str:
    parts = tuple(PurePosixPath(relative_path).parts)
    for part in parts:
        lowered = part.lower()
        if lowered in PLUGIN_DIRS:
            return lowered
    name = PurePosixPath(relative_path).name.lower()
    if name in PLUGIN_METADATA_FILENAMES:
        return name
    return "plugin_metadata"


def _dedupe_chunks(chunks: list[SourceChunk]) -> list[SourceChunk]:
    deduped: list[SourceChunk] = []
    seen: set[str] = set()
    for chunk in chunks:
        chunk_hash = str(chunk.payload.get("chunk_hash", ""))
        if chunk_hash in seen:
            continue
        seen.add(chunk_hash)
        deduped.append(chunk)
    return deduped


def _read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _is_readme(relative_path: str) -> bool:
    name = PurePosixPath(relative_path).name.lower()
    return name == "readme" or name.startswith("readme.")


def _is_skill(relative_path: str) -> bool:
    path = PurePosixPath(relative_path)
    return path.name.lower() == "skill.md" or "skills" in tuple(part.lower() for part in path.parts)


def _is_agents(relative_path: str) -> bool:
    return PurePosixPath(relative_path).name.lower() in AGENT_FILENAMES


def _is_markdown(relative_path: str) -> bool:
    return PurePosixPath(relative_path).suffix.lower() in {".md", ".mdx", ".markdown"}


def _is_test_like(relative_path: str) -> bool:
    path = PurePosixPath(relative_path)
    parts = {part.lower() for part in path.parts}
    name = path.name.lower()
    return "tests" in parts or "__tests__" in parts or ".test." in name or name.startswith("test_")


def _contains_any(text: str, terms: set[str]) -> bool:
    return any(term in text for term in terms)


def _bounded_text(text: str) -> str:
    return text[:MAX_CHUNK_CHARS] if len(text) > MAX_CHUNK_CHARS else text


def _snippet_material(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.splitlines()).strip()


def _harness_signal_score(path: str, heading_path: tuple[str, ...], entity_type: str, chunk_type: str, text: str) -> int:
    material = f"{path} {' '.join(heading_path)} {entity_type} {chunk_type} {text[:2000]}"
    normalized = "".join(character.lower() if character.isalnum() else " " for character in material)
    tokens = set(normalized.split())
    score = 0
    score += _score_int("entity_type_bonus", 20) if entity_type in {"skill", "command", "agent_role", "hook", "workflow", "plugin_surface"} else 0
    score += _score_int("chunk_type_bonus", 20) if chunk_type in {"skill_section", "skill_workflow_section", "command_doc_section", "hook_script", "plugin_metadata_file"} else 0
    score += min(_score_int("max_term_bonus", 50), _score_int("term_weight", 5) * len(tokens & HARNESS_SIGNAL_TERMS))
    lowered_path = path.lower()
    if any(part in lowered_path for part in ("/skills/", "/commands/", "/hooks/", ".codex-plugin", ".claude-plugin", ".cursor-plugin")):
        score += _score_int("surface_path_bonus", 20)
    if lowered_path.endswith(("agents.md", "claude.md", "gemini.md", "skill.md")):
        score += _score_int("surface_path_bonus", 20)
    if "changelog" in lowered_path or "release" in lowered_path:
        score -= _score_int("release_penalty", 15)
    return max(0, min(100, score))


def _score_int(key: str, default: int) -> int:
    value = HARNESS_SIGNAL_SCORE_POLICY.get(key)
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else default


def _evidence_id(
    repo_id: str,
    path: str,
    line_start: int,
    line_end: int,
    snippet_hash: str,
    commit_sha: str | None,
    entity_type: str,
    chunk_type: str,
) -> str:
    material = f"{repo_id}\0{path}\0{line_start}\0{line_end}\0{snippet_hash}\0{commit_sha or ''}\0{entity_type}\0{chunk_type}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]
