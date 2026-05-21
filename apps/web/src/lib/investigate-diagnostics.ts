import type { InvestigateSearchResponse } from "@/lib/api";

export type DiagnosticsStatus = "success" | "warning" | "danger" | "muted";

export type DiagnosticsTimelineStep = {
  id: string;
  title: string;
  detail: string;
  status: DiagnosticsStatus;
  meta?: string;
};

export type RetrieverMatrixRow = {
  retriever: string;
  planned: boolean;
  executed: boolean;
  skippedReason: string | null;
  hits: number;
  uniqueEvidence: number;
  cited: number;
  error: string | null;
};

export type AnswerAudit = {
  status: DiagnosticsStatus;
  llmUsed: boolean;
  structuredOutput: boolean;
  fallbackReason: string | null;
  citationRepairUsed: boolean;
  citationOrderNormalized: boolean;
  invalidEvidenceRefs: string[];
  coverageBefore: CitationCoverage | null;
  coverageAfter: CitationCoverage | null;
};

export type CitationCoverage = {
  available: number;
  cited: number;
  required: number;
  requiredReason: string;
  requiredEvidenceIds: string[];
  missingRequiredEvidenceIds: string[];
  citedEvidenceIds: string[];
  needsRepair: boolean;
};

export type GraphPathQuality = {
  status: DiagnosticsStatus;
  totalPaths: number;
  meaningfulPaths: number;
  structuralOnlyPaths: number;
  emptyPaths: number;
  edgeTypeCounts: Array<{ type: string; count: number }>;
};

const RETRIEVERS = ["exact", "semantic", "graph", "graphrag"] as const;

export function buildDiagnosticsTimeline(response: InvestigateSearchResponse): DiagnosticsTimelineStep[] {
  const observability = recordValue(response.observability);
  const planned = arrayValue(observability.planned_retrievers);
  const executed = arrayValue(observability.executed_retrievers);
  const errors = arrayValue(observability.errors);
  const dedup = recordValue(observability.dedup);
  const audit = answerAudit(response);
  const coverage = citationCoverage(response);

  return [
    {
      id: "classify",
      title: "Classify query",
      detail: `${response.query_type.replaceAll("_", " ")} query`,
      status: response.query_type ? "success" : "muted",
      meta: response.retrieval_plan.classifier
    },
    {
      id: "plan",
      title: "Plan retrieval",
      detail: planned.length ? `Planned ${planned.map(sourceLabel).join(" + ")}` : "No planned retrievers",
      status: planned.length ? "success" : "warning"
    },
    {
      id: "execute",
      title: "Execute retrievers",
      detail: executed.length ? `Executed ${executed.map(sourceLabel).join(" + ")}` : "No retrievers executed",
      status: errors.length ? "danger" : executed.length ? "success" : "warning",
      meta: errors.length ? `${errors.length} retrieval error(s)` : undefined
    },
    {
      id: "dedup",
      title: "Merge and deduplicate",
      detail: `${numberValue(dedup.before)} raw hits -> ${numberValue(dedup.after)} unique evidence refs`,
      status: numberValue(dedup.after) > 0 ? "success" : "warning"
    },
    {
      id: "synthesize",
      title: "Synthesize answer",
      detail: audit.llmUsed ? "LLM synthesis used" : "Deterministic evidence output",
      status: audit.fallbackReason ? "warning" : response.answer ? "success" : "muted",
      meta: audit.fallbackReason ? `fallback: ${audit.fallbackReason}` : undefined
    },
    {
      id: "citations",
      title: "Verify citations",
      detail: coverage
        ? `${coverage.cited}/${Math.max(coverage.required, coverage.cited)} cited evidence refs verified`
        : "No citation coverage payload",
      status: audit.status,
      meta: audit.citationRepairUsed ? "citation repair applied" : undefined
    }
  ];
}

export function buildRetrieverMatrix(response: InvestigateSearchResponse): RetrieverMatrixRow[] {
  const observability = recordValue(response.observability);
  const planned = new Set(arrayValue(observability.planned_retrievers));
  const executed = new Set(arrayValue(observability.executed_retrievers));
  const skipped = skippedReasonByRetriever(response);
  const hitCounts = recordValue(observability.hit_counts);
  const citedIds = new Set(responseCitedEvidenceIds(response));
  const errors = arrayValue(observability.errors);

  return RETRIEVERS.map((retriever) => {
    const evidence = response.evidence.filter((item) => normalizedRetriever(item.source) === retriever);
    return {
      retriever,
      planned: planned.has(retriever),
      executed: executed.has(retriever),
      skippedReason: skipped.get(retriever) ?? null,
      hits: numberValue(hitCounts[retriever === "graphrag" ? "graphrag_path" : retriever]),
      uniqueEvidence: uniqueEvidenceIds(evidence).length,
      cited: evidence.filter((item) => item.evidence_id && citedIds.has(item.evidence_id)).length,
      error: errors.find((error) => error.startsWith(`${retriever}:`)) ?? null
    };
  });
}

export function answerAudit(response: InvestigateSearchResponse): AnswerAudit {
  const observability = recordValue(response.observability);
  const synthesis = recordValue(observability.answer_synthesis);
  const coverageBefore = citationCoverageFromValue(synthesis.citation_coverage_before);
  const coverageAfter = citationCoverage(response);
  const invalidEvidenceRefs = arrayValue(observability.invalid_evidence_refs);
  const fallbackReason = stringValue(synthesis.fallback_reason);
  const citationRepairUsed = booleanValue(synthesis.citation_repair_used);
  const status: DiagnosticsStatus =
    invalidEvidenceRefs.length || coverageAfter?.needsRepair
      ? "danger"
      : fallbackReason || citationRepairUsed
        ? "warning"
        : response.answer
          ? "success"
          : "muted";

  return {
    status,
    llmUsed: booleanValue(synthesis.llm_used),
    structuredOutput: booleanValue(synthesis.structured_output),
    fallbackReason,
    citationRepairUsed,
    citationOrderNormalized: booleanValue(synthesis.citation_order_normalized),
    invalidEvidenceRefs,
    coverageBefore,
    coverageAfter
  };
}

export function citationCoverage(response: InvestigateSearchResponse): CitationCoverage | null {
  return citationCoverageFromValue(recordValue(response.observability).citation_coverage);
}

export function graphPathQuality(response: InvestigateSearchResponse): GraphPathQuality {
  const diagnostics = recordValue(recordValue(response.observability).graphrag_path_diagnostics);
  const totalPaths = numberValue(diagnostics.total_paths);
  const meaningfulPaths = numberValue(diagnostics.meaningful_paths);
  const structuralOnlyPaths = numberValue(diagnostics.structural_only_paths);
  const emptyPaths = numberValue(diagnostics.empty_paths);
  const edgeCounts = recordValue(diagnostics.edge_type_counts);
  return {
    status: totalPaths === 0 ? "muted" : meaningfulPaths > 0 ? "success" : "warning",
    totalPaths,
    meaningfulPaths,
    structuralOnlyPaths,
    emptyPaths,
    edgeTypeCounts: Object.entries(edgeCounts)
      .map(([type, value]) => ({ type, count: numberValue(value) }))
      .sort((left, right) => right.count - left.count || left.type.localeCompare(right.type))
  };
}

export function responseCitedEvidenceIds(response: InvestigateSearchResponse): string[] {
  const ids: string[] = [];
  for (const collection of [response.answer_segments, response.claims]) {
    for (const item of collection) {
      for (const evidenceId of item.evidence_ids ?? []) {
        if (evidenceId && !ids.includes(evidenceId)) ids.push(evidenceId);
      }
    }
  }
  return ids;
}

export function sourceLabel(source: string) {
  if (source === "graph") return "overview graph";
  if (source === "graphrag") return "GraphRAG";
  return source;
}

export function recordValue(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

export function numberValue(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

export function arrayValue(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)).filter(Boolean) : [];
}

function citationCoverageFromValue(value: unknown): CitationCoverage | null {
  const record = recordValue(value);
  if (Object.keys(record).length === 0) return null;
  return {
    available: numberValue(record.available),
    cited: numberValue(record.cited),
    required: numberValue(record.required),
    requiredReason: stringValue(record.required_reason) ?? "unknown",
    requiredEvidenceIds: arrayValue(record.required_evidence_ids),
    missingRequiredEvidenceIds: arrayValue(record.missing_required_evidence_ids),
    citedEvidenceIds: arrayValue(record.cited_evidence_ids),
    needsRepair: booleanValue(record.needs_repair)
  };
}

function skippedReasonByRetriever(response: InvestigateSearchResponse) {
  const map = new Map<string, string>();
  for (const item of response.retrieval_plan.skipped ?? []) {
    if (item.retriever) map.set(item.retriever, item.reason);
  }
  return map;
}

function uniqueEvidenceIds(items: InvestigateSearchResponse["evidence"]) {
  return [
    ...new Set(
      items
        .map((item) => item.evidence_id)
        .filter((value): value is string => Boolean(value))
    )
  ];
}

function normalizedRetriever(source: string) {
  return source === "operation" ? "graph" : source;
}

function booleanValue(value: unknown): boolean {
  return value === true;
}

function stringValue(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null;
}
