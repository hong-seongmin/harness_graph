from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from typing import Any

CATEGORIES = (
    "readme",
    "docs",
    "skills",
    "agents",
    "hooks",
    "plugin_metadata",
    "commands",
    "config",
    "tests",
    "changelog_or_release_notes",
    "source",
    "other",
)

MARKDOWN_EXTENSIONS = {".md", ".mdx", ".markdown"}
SOURCE_EXTENSIONS = {
    ".bash",
    ".c",
    ".cc",
    ".cmd",
    ".cpp",
    ".cs",
    ".cts",
    ".go",
    ".h",
    ".hpp",
    ".java",
    ".js",
    ".jsx",
    ".kts",
    ".mjs",
    ".mts",
    ".py",
    ".rb",
    ".rs",
    ".sh",
    ".ts",
    ".tsx",
    ".zsh",
}
CONFIG_EXTENSIONS = {
    ".cfg",
    ".conf",
    ".ini",
    ".json",
    ".jsonc",
    ".lock",
    ".npmrc",
    ".properties",
    ".toml",
    ".yaml",
    ".yml",
}
CONFIG_FILENAMES = {
    ".env",
    ".env.example",
    ".gitattributes",
    ".gitignore",
    "cargo.lock",
    "cargo.toml",
    "dockerfile",
    "gemfile",
    "gemini-extension.json",
    "package-lock.json",
    "package.json",
    "plugin.json",
    "pyproject.toml",
    "requirements.txt",
    "tsconfig.json",
}

REPO_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")


def validate_repo_id(repo_id: str) -> str:
    if not repo_id or repo_id in {".", ".."} or not REPO_ID_PATTERN.fullmatch(repo_id):
        raise ValueError(f"Invalid repo id: {repo_id!r}")
    return repo_id


def index_path(project_root: Path, repo_id: str) -> Path:
    return project_root / "data" / "index" / validate_repo_id(repo_id) / "file_index.json"


def file_map_path(project_root: Path, repo_id: str) -> Path:
    return project_root / "reports" / validate_repo_id(repo_id) / "file-map.md"


def build_file_index(repo_id: str, repo_path: Path) -> dict[str, Any]:
    validate_repo_id(repo_id)
    root = repo_path.expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Repository path is not a directory: {repo_path}")

    files = []
    category_counts = {category: 0 for category in CATEGORIES}
    for relative_path, size_bytes in iter_repo_files(root):
        extension = PurePosixPath(relative_path).suffix.lower()
        category = classify_path(relative_path)
        category_counts[category] += 1
        files.append(
            {
                "path": relative_path,
                "size_bytes": size_bytes,
                "extension": extension,
                "category": category,
                "is_markdown": is_markdown_file(relative_path),
                "is_source": is_source_file(relative_path),
                "is_config": is_config_file(relative_path),
            }
        )

    return {
        "schema_version": 1,
        "repo_id": repo_id,
        "file_count": len(files),
        "category_counts": category_counts,
        "files": files,
    }


def iter_repo_files(root: Path) -> Iterable[tuple[str, int]]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(dirname for dirname in dirnames if dirname != ".git")
        for filename in sorted(filenames):
            absolute_path = Path(dirpath) / filename
            file_stat = absolute_path.lstat()
            if not (stat.S_ISREG(file_stat.st_mode) or stat.S_ISLNK(file_stat.st_mode)):
                continue
            relative_path = absolute_path.relative_to(root).as_posix()
            yield relative_path, file_stat.st_size


def write_file_index(index: dict[str, Any], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    return output_path


def load_file_index(project_root: Path, repo_id: str) -> dict[str, Any]:
    path = index_path(project_root, repo_id)
    with path.open(encoding="utf-8") as handle:
        index = json.load(handle)
    if not isinstance(index, dict):
        raise ValueError(f"File index must be a JSON object: {path}")
    return index


def classify_path(relative_path: str) -> str:
    path = PurePosixPath(relative_path)
    parts = tuple(part.lower() for part in path.parts)
    name = path.name.lower()

    if _is_changelog_or_release_notes(name):
        return "changelog_or_release_notes"
    if _is_skill_path(parts, name):
        return "skills"
    if _is_plugin_metadata(parts, name):
        return "plugin_metadata"
    if _is_agent_path(parts, name):
        return "agents"
    if _is_test_path(parts, name):
        return "tests"
    if _is_hook_path(parts, name):
        return "hooks"
    if _is_command_path(parts):
        return "commands"
    if _is_readme(name):
        return "readme"
    if _is_docs_path(parts, name):
        return "docs"
    if is_config_file(relative_path):
        return "config"
    if is_source_file(relative_path):
        return "source"
    return "other"


def is_markdown_file(relative_path: str) -> bool:
    return PurePosixPath(relative_path).suffix.lower() in MARKDOWN_EXTENSIONS


def is_source_file(relative_path: str) -> bool:
    return PurePosixPath(relative_path).suffix.lower() in SOURCE_EXTENSIONS


def is_config_file(relative_path: str) -> bool:
    path = PurePosixPath(relative_path)
    name = path.name.lower()
    extension = path.suffix.lower()
    return (
        extension in CONFIG_EXTENSIONS
        or name in CONFIG_FILENAMES
        or name.endswith("config")
        or ".config." in name
        or name.startswith("tsconfig.")
    )


def render_file_inspection(index: dict[str, Any]) -> str:
    lines = [
        f"File index for {index.get('repo_id', 'unknown')}",
        f"files: {index.get('file_count', 0)}",
        "categories:",
    ]
    counts = index.get("category_counts", {})
    for category in CATEGORIES:
        lines.append(f"  {category}: {counts.get(category, 0)}")
    return "\n".join(lines) + "\n"


def render_file_map(index: dict[str, Any]) -> str:
    repo_id = index.get("repo_id", "unknown")
    lines = [
        f"# File Map: {repo_id}",
        "",
        "Generated from `file_index.json`. This report lists file metadata only; it does not parse entities or summarize file contents.",
        "",
        "## Summary",
        "",
        f"- files: {index.get('file_count', 0)}",
        "",
        "## Categories",
        "",
    ]

    counts = index.get("category_counts", {})
    for category in CATEGORIES:
        lines.append(f"- {category}: {counts.get(category, 0)}")

    files = index.get("files", [])
    for category in CATEGORIES:
        selected = [file_record for file_record in files if file_record.get("category") == category]
        if not selected:
            continue
        lines.extend(["", f"## {category}", "", "| Path | Size | Ext | Flags |", "| --- | ---: | --- | --- |"])
        for file_record in selected:
            lines.append(_render_file_row(file_record))

    return "\n".join(lines).rstrip() + "\n"


def write_file_map(index: dict[str, Any], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_file_map(index), encoding="utf-8")
    return output_path


def _render_file_row(file_record: dict[str, Any]) -> str:
    path = str(file_record.get("path", ""))
    size_bytes = int(file_record.get("size_bytes", 0))
    extension = str(file_record.get("extension") or "-")
    flags = _flags(file_record)
    return f"| `{path}` | {size_bytes} | `{extension}` | {flags} |"


def _flags(file_record: dict[str, Any]) -> str:
    flags = []
    if file_record.get("is_markdown"):
        flags.append("markdown")
    if file_record.get("is_source"):
        flags.append("source")
    if file_record.get("is_config"):
        flags.append("config")
    return ", ".join(flags) if flags else "-"


def _is_readme(name: str) -> bool:
    return name == "readme" or name.startswith("readme.")


def _is_changelog_or_release_notes(name: str) -> bool:
    normalized = name.replace("_", "-")
    return (
        "changelog" in normalized
        or "release-note" in normalized
        or "release-notes" in normalized
        or "release-body" in normalized
    )


def _is_skill_path(parts: tuple[str, ...], name: str) -> bool:
    return "skills" in parts or name == "skill.md"


def _is_plugin_metadata(parts: tuple[str, ...], name: str) -> bool:
    plugin_dirs = {".claude-plugin", ".codex-plugin", ".cursor-plugin"}
    return (
        bool(plugin_dirs.intersection(parts))
        or (".agents" in parts and "plugins" in parts)
        or name in {"plugin.json", "marketplace.json", "gemini-extension.json"}
    )


def _is_agent_path(parts: tuple[str, ...], name: str) -> bool:
    return (
        "agents" in parts
        or ".agents" in parts
        or "subagents" in parts
        or name in {"agents.md", "claude.md", "gemini.md"}
    )


def _is_hook_path(parts: tuple[str, ...], name: str) -> bool:
    return "hooks" in parts or name.startswith("hook-") or name.endswith("-hook")


def _is_command_path(parts: tuple[str, ...]) -> bool:
    return bool({"commands", "command", "slash-commands", "prompts"}.intersection(parts))


def _is_docs_path(parts: tuple[str, ...], name: str) -> bool:
    return (
        bool({"doc", "docs", "documentation", "guide", "guides"}.intersection(parts))
        or name in {"contributing.md", "code_of_conduct.md", "license"}
    )


def _is_test_path(parts: tuple[str, ...], name: str) -> bool:
    return (
        bool({"test", "tests", "__tests__"}.intersection(parts))
        or name.startswith("test_")
        or name.endswith("_test.py")
        or ".test." in name
    )
