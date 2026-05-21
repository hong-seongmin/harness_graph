from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

REQUIRED_REPORT_SECTIONS = (
    "Executive Summary",
    "Architecture Map",
    "Workflow Map",
    "Skill/Command Map",
    "Evolution Analysis",
    "Evidence Appendix",
    "Source Appendix",
    "Unsupported Claims",
)

EVIDENCE_MARKER_PATTERN = re.compile(r"(?:evidence|artifact|source|commit):[A-Za-z0-9._:/#-]+", re.IGNORECASE)


@dataclass(frozen=True)
class EvidenceCheckResult:
    checked_markdown: str
    supported_claims: list[str]
    unsupported_claims: list[str]
    missing_sections: list[str]

    @property
    def status(self) -> str:
        return "ready_with_unsupported_claims" if self.unsupported_claims else "ready"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "status": self.status,
            "supported_claims": self.supported_claims,
            "unsupported_claims": self.unsupported_claims,
            "missing_sections": self.missing_sections,
        }


def check_report_evidence(
    markdown: str,
    valid_markers: set[str] | None = None,
    required_sections: tuple[str, ...] | None = None,
) -> EvidenceCheckResult:
    normalized = ensure_required_sections(markdown)
    main_text, existing_unsupported = split_unsupported_section(normalized)
    supported: list[str] = []
    unsupported: list[str] = []
    kept_lines: list[str] = []

    for line in main_text.splitlines():
        stripped = line.strip()
        if not _is_claim_line(stripped):
            kept_lines.append(line)
            continue
        markers = {match.group(0) for match in EVIDENCE_MARKER_PATTERN.finditer(stripped)}
        if markers and (valid_markers is None or bool(markers & valid_markers)):
            supported.append(stripped)
            kept_lines.append(line)
        else:
            unsupported.append(stripped)

    unsupported.extend(existing_unsupported)
    checked = "\n".join(kept_lines).rstrip()
    checked = checked + "\n\n## Unsupported Claims\n\n"
    if unsupported:
        for claim in unsupported:
            checked += f"- {claim.removeprefix('- ').strip()}\n"
    else:
        checked += "- None.\n"

    required = required_sections or REQUIRED_REPORT_SECTIONS
    missing_sections = [section for section in required if f"## {section}" not in checked]
    return EvidenceCheckResult(
        checked_markdown=checked.rstrip() + "\n",
        supported_claims=supported,
        unsupported_claims=unsupported,
        missing_sections=missing_sections,
    )


def ensure_required_sections(markdown: str) -> str:
    text = markdown.strip()
    if not text:
        text = "# harnessGraph Report"
    if "## Unsupported Claims" not in text:
        text += "\n\n## Unsupported Claims\n\n- None."
    return text.rstrip() + "\n"


def split_unsupported_section(markdown: str) -> tuple[str, list[str]]:
    marker = "\n## Unsupported Claims"
    if marker not in markdown:
        return markdown, []
    before, after = markdown.split(marker, 1)
    unsupported: list[str] = []
    for line in after.splitlines()[1:]:
        stripped = line.strip()
        if _is_claim_line(stripped) and stripped.lower() not in {"- none.", "none."}:
            unsupported.append(stripped)
    return before.rstrip(), unsupported


def _is_claim_line(stripped: str) -> bool:
    if not stripped:
        return False
    if stripped.startswith("#"):
        return False
    if stripped.startswith("|") or set(stripped) <= {"-", ":", " "}:
        return False
    if stripped.startswith("_") and stripped.endswith("_"):
        return False
    if stripped.lower() in {"- none.", "none.", "_no evidence-backed content generated._"}:
        return False
    return stripped.startswith("- ") or stripped.endswith(".")
