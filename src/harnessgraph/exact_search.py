from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from harnessgraph.file_index import CONFIG_EXTENSIONS, MARKDOWN_EXTENSIONS, SOURCE_EXTENSIONS, iter_repo_files

MAX_SEARCH_FILE_BYTES = 1_000_000
MAX_PREVIEW_CHARS = 500
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_.:/#-]+")
TEXT_EXTENSIONS = MARKDOWN_EXTENSIONS | SOURCE_EXTENSIONS | CONFIG_EXTENSIONS | {".txt", ".rst", ".csv"}
TEXT_FILENAMES = {"license", "notice", "changelog", "readme"}


@dataclass(frozen=True)
class ExactSearchHit:
    repo_id: str
    path: str
    line_start: int
    line_end: int
    text: str
    score: float


def search_repo_exact(repo_id: str, repo_path: Path, query: str, *, limit: int = 20) -> list[ExactSearchHit]:
    root = repo_path.expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Repository path is not a directory: {repo_path}")

    terms = _query_terms(query)
    phrase = query.strip().lower()
    if not terms and not phrase:
        return []

    hits: list[ExactSearchHit] = []
    for relative_path, size_bytes in iter_repo_files(root):
        if size_bytes > MAX_SEARCH_FILE_BYTES or not _is_text_candidate(relative_path):
            continue
        candidate = (root / relative_path).resolve()
        if not candidate.is_file() or not candidate.is_relative_to(root):
            continue
        try:
            lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line_number, line in enumerate(lines, start=1):
            line_lower = line.lower()
            score = _line_score(line_lower, terms, phrase)
            if score <= 0:
                continue
            preview = line.strip()
            if len(preview) > MAX_PREVIEW_CHARS:
                preview = preview[:MAX_PREVIEW_CHARS].rstrip() + "..."
            hits.append(
                ExactSearchHit(
                    repo_id=repo_id,
                    path=relative_path,
                    line_start=line_number,
                    line_end=line_number,
                    text=preview,
                    score=score,
                )
            )

    return sorted(hits, key=lambda hit: (-hit.score, hit.path, hit.line_start))[: max(1, min(limit, 100))]


def _query_terms(query: str) -> list[str]:
    seen: set[str] = set()
    terms: list[str] = []
    for match in TOKEN_PATTERN.findall(query.lower()):
        term = match.strip("-_./:#")
        if len(term) < 2 or term in seen:
            continue
        seen.add(term)
        terms.append(term)
    return terms


def _line_score(line: str, terms: list[str], phrase: str) -> float:
    score = 0.0
    if phrase and phrase in line:
        score += 2.0
    for term in terms:
        if term in line:
            score += 1.0
    return score


def _is_text_candidate(relative_path: str) -> bool:
    path = Path(relative_path)
    suffix = path.suffix.lower()
    if suffix in TEXT_EXTENSIONS:
        return True
    return path.name.lower() in TEXT_FILENAMES
