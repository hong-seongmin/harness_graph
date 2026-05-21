import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api";
import { ReportViewer } from "@/components/domain/ReportViewer";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams()
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    apiClient: {
      ...actual.apiClient,
      getEvidence: vi.fn()
    }
  };
});

describe("ReportViewer", () => {
  beforeEach(() => {
    vi.mocked(apiClient.getEvidence).mockReset();
    vi.mocked(apiClient.getEvidence).mockResolvedValue({
      evidence_id: "evidence-1",
      repo_id: "fixture",
      artifact_id: null,
      source_path: "README.md",
      path: "README.md",
      start_line: 1,
      end_line: 3,
      line_start: 1,
      line_end: 3,
      commit_hash: "abc123",
      evidence_kind: "readme",
      metadata_json: {},
      created_at: "2026-05-15T00:00:00Z",
      snippet: "Fixture evidence snippet\nwith source context"
    });
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: vi.fn().mockResolvedValue(undefined) }
    });
  });

  it("renders markdown, evidence side panel, and evidence links", () => {
    render(
      <ReportViewer
        report={{
          report_id: "report-1",
          report_type: "repo_teardown",
          status: "succeeded",
          artifact_id: "artifact-1",
          evidence_check_artifact_id: "artifact-2",
          markdown:
            "# Architecture Map\n\nEvidence-backed content. (evidence:evidence-1)\n\n## Source Appendix\n\n- evidence:evidence-1 | repo:`fixture` | `README.md:1-3` | commit:abc123 | kind:`readme`",
          evidence_check: { unsupported_claims: [] }
        }}
      />
    );

    expect(screen.getByRole("heading", { name: "Architecture Map" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Evidence Side Panel" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "Click any evidence marker or source row to inspect its repo, path, line range, and commit details here."
      )
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Source Appendix" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Unsupported Claims" })).not.toBeInTheDocument();
    expect(screen.getByText(/Evidence verified/i)).toBeInTheDocument();
    expect(screen.getByText("Evidence Check")).toBeInTheDocument();
    expect(screen.queryByText(/unsupported_claims/)).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "(1)" })[0]).toBeInTheDocument();
  });

  it("copies evidence links from the side panel", async () => {
    render(
      <ReportViewer
        report={{
          report_id: "report-1",
          report_type: "repo_teardown",
          status: "succeeded",
          artifact_id: "artifact-1",
          evidence_check_artifact_id: "artifact-2",
          markdown:
            "# Architecture Map\n\nEvidence-backed content. (evidence:evidence-1)\n\n## Source Appendix\n\n- evidence:evidence-1 | repo:`fixture` | `README.md:1-3` | commit: not available | kind:`readme`",
          evidence_check: { unsupported_claims: [] }
        }}
      />
    );

    fireEvent.click(screen.getAllByRole("button", { name: "(1)" })[0]);
    fireEvent.click(screen.getByRole("button", { name: "Copy link" }));

    await waitFor(() => {
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        "http://localhost:3000/evidence/evidence-1"
      );
    });
  });

  it("surfaces unsupported claims before the report body", () => {
    render(
      <ReportViewer
        report={{
          report_id: "report-1",
          report_type: "comparison",
          status: "ready_with_unsupported_claims",
          artifact_id: "artifact-1",
          evidence_check_artifact_id: "artifact-2",
          markdown:
            "# Comparison\n\n## Executive Summary\n\nSupported content. (evidence:evidence-1)\n\n## Source Appendix\n\n- evidence:evidence-1 | repo:`fixture` | `README.md:1-3` | commit:abc123 | kind:`readme`\n\n## Unsupported Claims\n\n- Unsupported generated claim.",
          evidence_check: { unsupported_claims: ["Unsupported generated claim."] }
        }}
      />
    );

    expect(screen.getByText(/Evidence check found 1 unsupported claim/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Executive Summary" })).toHaveAttribute(
      "href",
      "#executive-summary"
    );
  });

  it("collapses repeated evidence markers and long side-panel lists", () => {
    const sourceRows = Array.from(
      { length: 12 },
      (_, index) =>
        `- evidence:evidence-${index + 1} | repo:\`fixture\` | \`README.md:${index + 1}-${index + 1}\` | commit:abc123 | kind:\`readme\``
    ).join("\n");

    render(
      <ReportViewer
        report={{
          report_id: "report-1",
          report_type: "comparison",
          status: "ready",
          artifact_id: "artifact-1",
          evidence_check_artifact_id: "artifact-2",
          markdown: `# Comparison\n\n## Executive Summary\n\nClaim. (evidence:evidence-1, evidence:evidence-2, evidence:evidence-3)\n\n## Source Appendix\n\n${sourceRows}`,
          evidence_check: {
            supported_claims: ["Claim."],
            unsupported_claims: [],
            missing_sections: []
          }
        }}
      />
    );

    expect(screen.getByRole("button", { name: "(1-3)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show all 12 evidence refs" })).toBeInTheDocument();
  });

  it("collapses mixed evidence and artifact markers and previews snippets", async () => {
    render(
      <ReportViewer
        report={{
          report_id: "report-1",
          report_type: "comparison",
          status: "ready",
          artifact_id: "artifact-1",
          evidence_check_artifact_id: "artifact-2",
          markdown:
            "# Comparison\n\n## Executive Summary\n\nClaim. (evidence:evidence-1, evidence:evidence-2, artifact:artifact-1)\n\n## Source Appendix\n\n- evidence:evidence-1 | repo:`fixture` | `README.md:1-3` | commit:abc123 | kind:`readme`\n- evidence:evidence-2 | repo:`fixture` | `README.md:4-5` | commit:abc123 | kind:`readme`",
          evidence_check: {
            supported_claims: ["Claim."],
            unsupported_claims: [],
            missing_sections: []
          }
        }}
      />
    );

    expect(screen.queryByText(/evidence:evidence-1, evidence:evidence-2/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "(1-2)" }));

    await waitFor(() => {
      expect(screen.getByText(/Fixture evidence snippet/)).toBeInTheDocument();
    });
    expect(screen.getByText(/Evidence group · 2 refs/)).toBeInTheDocument();
  });

  it("shows narrative claim counts and expandable quality decisions", () => {
    render(
      <ReportViewer
        report={{
          report_id: "report-1",
          report_type: "comparison",
          status: "ready_with_quality_warnings",
          artifact_id: "artifact-1",
          evidence_check_artifact_id: "artifact-2",
          markdown:
            "# Comparison\n\n## Executive Summary\n\nClaim. (evidence:evidence-1)\n\n## Source Appendix\n\n- evidence:evidence-1 | repo:`fixture` | `README.md:1-3` | commit:abc123 | kind:`readme`",
          evidence_check: {
            supported_claims: ["appendix row", "claim"],
            narrative_claim_count: 1,
            appendix_supported_count: 8,
            unsupported_claims: [],
            missing_sections: [],
            quality_score: 72,
            generator_fallback: {
              from: "deepagents",
              to: "deterministic",
              reason:
                "DeepAgents exceeded 600s timeout; generated deterministic evidence-backed comparison scaffold."
            },
            quality_warnings: [
              "Report leans on design_intent only; behavioral, audience, or trade-off implications are missing."
            ],
            quality_notes: ["comparison report repaired 2 hard-failed claim(s) before final rendering"],
            quality_issue_counts: { hard_fail: 0, soft_warn: 2, info: 0 },
            implication_diversity: {
              kind_distribution: {
                design_intent: 5,
                behavioral_diff: 0,
                audience_diff: 0,
                trade_off: 0,
                discoverability: 0
              },
              distinct_kind_count: 1,
              required_distinct_kind_count: 3,
              passed: false
            },
            section_coverage: {
              covered: 1,
              required: 4,
              missing_sections: ["Workflow Comparison", "Evolution Comparison"],
              claims_by_section: {
                "Architecture Comparison": 1,
                "Workflow Comparison": 0,
                "Skill/Command Comparison": 0,
                "Evolution Comparison": 0
              },
              sections_below_target: [
                "Architecture Comparison",
                "Workflow Comparison",
                "Skill/Command Comparison",
                "Evolution Comparison"
              ],
              min_claims_per_section: 2,
              total_claims: 1,
              total_claim_target: 8
            },
            quality_decisions: [
              {
                section: "Workflow Comparison",
                action: "scaffolded",
                reason: "no surviving comparative claim after quality checks",
                claim_count_before: 0,
                claim_count_after: 0
              }
            ],
            section_generation_status: {
              "Architecture Comparison": {
                status: "analyzed",
                action: "kept",
                reason: "section retained from generated draft",
                claim_count_before: 1,
                claim_count_after: 1
              },
              "Workflow Comparison": {
                status: "scaffolded",
                action: "scaffolded",
                reason: "no surviving comparative claim after quality checks",
                claim_count_before: 0,
                claim_count_after: 0,
                dropped_hard_failed_claims: 2
              }
            },
            claim_repair_attempts: [
              {
                claim_index: 3,
                section: "Workflow Comparison",
                status: "rejected",
                reason: "repair still has hard-fail quality issues"
              }
            ],
            claim_flow: {
              deepagents_structured_claims_total: 5,
              deepagents_structured_core_claims: 1,
              deepagents_structured_render_eligible_claims: 1,
              deepagents_structured_non_rendered_claims: 4,
              deepagents_structured_non_rendered_claims_by_section: {
                "Evidence Appendix": 2,
                "Unsupported Claims": 2
              },
              final_narrative_claims: 1
            },
            hard_fail_claim_diagnostics: [
              {
                claim_index: 3,
                section: "Workflow Comparison",
                issues: ["implication repeats the enum label"]
              }
            ]
          }
        }}
      />
    );

    expect(screen.getByText(/1 comparative claim/)).toBeInTheDocument();
    expect(screen.getByText(/DeepAgents analysis fell back/)).toBeInTheDocument();
    expect(screen.getByText(/DeepAgents exceeded 600s timeout/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Quality details/i }));
    expect(screen.getByText(/Report leans on design_intent only/)).toBeInTheDocument();
    expect(screen.getByText(/comparison report repaired 2 hard-failed claim/)).toBeInTheDocument();
    expect(screen.getByText(/Claim checks: 0 hard fail · 2 needs review/)).toBeInTheDocument();
    expect(screen.getByText(/Implication diversity: 1\/3/)).toBeInTheDocument();
    expect(screen.getByText("behavioral_diff")).toBeInTheDocument();
    expect(screen.getByText(/Sections with claims: 1\/4/)).toBeInTheDocument();
    expect(screen.getByText(/Claim target: 1\/8/)).toBeInTheDocument();
    expect(screen.getByText(/Claim flow: 1 narrative \/ 5 structured total/)).toBeInTheDocument();
    expect(screen.getByText(/4 non-rendered/)).toBeInTheDocument();
    expect(screen.getByText(/Evidence Appendix 2, Unsupported Claims 2/)).toBeInTheDocument();
    expect(screen.getByText(/Section generation: 1\/2 analyzed/)).toBeInTheDocument();
    expect(screen.getByText(/Hard-fail diagnostics: 1/)).toBeInTheDocument();
    expect(screen.getByText(/Claim repair attempts: 1/)).toBeInTheDocument();
    expect(screen.getByText(/Workflow Comparison: scaffolded/)).toBeInTheDocument();
    expect(screen.getByText(/no surviving comparative claim/)).toBeInTheDocument();
  });

  it("shows successful repair notes without warning styling", () => {
    render(
      <ReportViewer
        report={{
          report_id: "report-2",
          report_type: "comparison",
          status: "ready",
          artifact_id: "artifact-3",
          evidence_check_artifact_id: "artifact-4",
          markdown:
            "# Comparison\n\n## Architecture Comparison\n\n- **shared_different**: A differs from B. Implication (trade_off): This creates an operating trade-off for maintainers. (evidence:evidence-1)\n\n## Source Appendix\n\n- evidence:evidence-1 | repo:`fixture` | `README.md:1-3` | commit:abc123 | kind:`readme`",
          evidence_check: {
            supported_claims: ["claim"],
            narrative_claim_count: 1,
            unsupported_claims: [],
            missing_sections: [],
            status: "ready",
            quality_score: 88,
            quality_warnings: [],
            quality_notes: ["comparison report repaired 1 hard-failed claim(s) before final rendering"],
            quality_decisions: [],
            implication_diversity: {
              kind_distribution: {
                design_intent: 0,
                behavioral_diff: 0,
                audience_diff: 0,
                trade_off: 1,
                discoverability: 0
              },
              distinct_kind_count: 1,
              required_distinct_kind_count: 0,
              passed: true
            }
          }
        }}
      />
    );

    expect(screen.getByText(/quality 88\/100 · 1 note/)).toBeInTheDocument();
    expect(screen.queryByText(/quality 88\/100 · 0 warnings/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Quality details/i }));
    expect(screen.getByText(/comparison report repaired 1 hard-failed claim/)).toBeInTheDocument();
  });
});
