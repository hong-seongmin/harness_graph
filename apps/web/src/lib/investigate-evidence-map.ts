import type { InvestigateSearchResponse } from "@/lib/api";
import { responseCitedEvidenceIds, sourceLabel } from "@/lib/investigate-diagnostics";
import type { SearchResultItem, SearchResultSource } from "@/lib/search-results";

export type EvidenceMapRegionId = "cited" | SearchResultSource | "other";

export type EvidenceMapPoint = {
  id: string;
  label: string;
  source: SearchResultSource;
  path: string | null;
  evidenceIds: string[];
  primaryEvidenceId: string | null;
  cited: boolean;
  relevancePercent: number;
  count: number;
};

export type EvidenceMapRegion = {
  id: EvidenceMapRegionId;
  title: string;
  description: string;
  points: EvidenceMapPoint[];
};

const REGION_COPY: Record<EvidenceMapRegionId, { title: string; description: string }> = {
  cited: {
    title: "Answer citations",
    description: "Evidence already used by answer claims."
  },
  semantic: {
    title: "Semantic neighborhood",
    description: "Meaning-near retrieval leads; proximity, not factual graph edges."
  },
  exact: {
    title: "Exact matches",
    description: "Direct lexical or identifier matches."
  },
  graph: {
    title: "Overview graph",
    description: "Matches from the precomputed operation overview projection."
  },
  graphrag: {
    title: "GraphRAG paths",
    description: "Relationship paths expanded from graph evidence."
  },
  other: {
    title: "Other retrieval leads",
    description: "Additional evidence kept for inspection."
  }
};

const REGION_ORDER: EvidenceMapRegionId[] = ["cited", "semantic", "exact", "graph", "graphrag", "other"];

export function buildEvidenceMapRegions(input: {
  items: SearchResultItem[];
  response: InvestigateSearchResponse;
}): EvidenceMapRegion[] {
  const citedIds = new Set(responseCitedEvidenceIds(input.response));
  const regionPoints = new Map<EvidenceMapRegionId, EvidenceMapPoint[]>(
    REGION_ORDER.map((regionId) => [regionId, []])
  );

  for (const item of input.items) {
    const cited = item.evidenceIds.some((evidenceId) => citedIds.has(evidenceId));
    const regionId = cited ? "cited" : sourceRegion(item.source);
    regionPoints.get(regionId)?.push({
      id: item.id,
      label: item.label,
      source: item.source,
      path: item.sourcePath,
      evidenceIds: item.evidenceIds,
      primaryEvidenceId: item.evidenceIds[0] ?? null,
      cited,
      relevancePercent: evidenceMapRelevancePercent(item.score, item.source),
      count: Math.max(1, item.matchCount, item.evidenceIds.length)
    });
  }

  return REGION_ORDER.map((regionId) => {
    const copy = REGION_COPY[regionId];
    return {
      id: regionId,
      title: copy.title,
      description: copy.description,
      points: sortPoints(regionPoints.get(regionId) ?? [])
    };
  }).filter((region) => region.points.length > 0);
}

export function evidenceMapRegionSourceLabel(regionId: EvidenceMapRegionId) {
  return regionId === "cited" || regionId === "other" ? null : sourceLabel(regionId);
}

function sourceRegion(source: SearchResultSource): EvidenceMapRegionId {
  if (source === "semantic" || source === "exact" || source === "graph" || source === "graphrag") {
    return source;
  }
  return "other";
}

function sortPoints(points: EvidenceMapPoint[]) {
  return [...points].sort(
    (left, right) =>
      Number(right.cited) - Number(left.cited) ||
      right.relevancePercent - left.relevancePercent ||
      left.label.localeCompare(right.label)
  );
}

function evidenceMapRelevancePercent(score: number | null | undefined, source: string) {
  if (typeof score !== "number" || !Number.isFinite(score)) {
    if (source === "graphrag") return 72;
    if (source === "graph") return 46;
    return 50;
  }
  if (source === "semantic") return clamp(score * 22, 12, 100);
  if (source === "exact") return clamp(score * 18, 10, 100);
  if (source === "graphrag") return clamp(score * 72, 38, 100);
  if (source === "graph") return clamp(score * 16, 12, 88);
  return clamp(score * 20, 10, 100);
}

function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(max, value));
}
