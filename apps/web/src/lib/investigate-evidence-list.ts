import type { InvestigateSearchResponse } from "@/lib/api";
import { citationCoverage } from "@/lib/investigate-diagnostics";
import type { SearchResultItem } from "@/lib/search-results";

export type EvidenceListGroupId =
  | "coverage_gap"
  | "cited"
  | "high_relevance_uncited"
  | "duplicates"
  | "other";

export type EvidenceListGroup = {
  id: EvidenceListGroupId;
  title: string;
  description: string;
  defaultOpen: boolean;
  items: SearchResultItem[];
};

export type EvidenceListScope =
  | "all"
  | "cited"
  | "uncited"
  | "coverage_gap"
  | "high_relevance"
  | "duplicates"
  | "pinned";

export type EvidenceListSort = "cited" | "relevance" | "source" | "path";

export function groupEvidenceListItems(input: {
  items: SearchResultItem[];
  response: InvestigateSearchResponse;
  citedIds: Set<string>;
  pinnedItemIds: Set<string>;
  scope: EvidenceListScope;
  textFilter: string;
  sortMode: EvidenceListSort;
}): EvidenceListGroup[] {
  const missingRequiredIds = new Set(citationCoverage(input.response)?.missingRequiredEvidenceIds ?? []);
  const normalizedFilter = input.textFilter.trim().toLowerCase();
  const visibleItems = sortEvidenceListItems(
    input.items.filter((item) => {
      if (normalizedFilter && !evidenceItemSearchText(item).includes(normalizedFilter)) return false;
      if (input.scope === "pinned") return input.pinnedItemIds.has(item.id);
      if (input.scope === "cited") return isResultItemCited(item, input.citedIds);
      if (input.scope === "uncited") return !isResultItemCited(item, input.citedIds);
      if (input.scope === "coverage_gap") return isCoverageGapItem(item, missingRequiredIds);
      if (input.scope === "high_relevance") return isHighRelevanceUncited(item, input.citedIds);
      if (input.scope === "duplicates") return isDuplicateItem(item);
      return true;
    }),
    input.sortMode,
    input.citedIds
  );

  const buckets: Record<EvidenceListGroupId, SearchResultItem[]> = {
    coverage_gap: [],
    cited: [],
    high_relevance_uncited: [],
    duplicates: [],
    other: []
  };

  for (const item of visibleItems) {
    if (isCoverageGapItem(item, missingRequiredIds)) {
      buckets.coverage_gap.push(item);
    } else if (isResultItemCited(item, input.citedIds)) {
      buckets.cited.push(item);
    } else if (isHighRelevanceUncited(item, input.citedIds)) {
      buckets.high_relevance_uncited.push(item);
    } else if (isDuplicateItem(item)) {
      buckets.duplicates.push(item);
    } else {
      buckets.other.push(item);
    }
  }

  const groups: EvidenceListGroup[] = [
    {
      id: "coverage_gap",
      title: "Coverage gaps",
      description: "Required evidence that the answer has not cited yet.",
      defaultOpen: true,
      items: buckets.coverage_gap
    },
    {
      id: "cited",
      title: "Cited evidence",
      description: "Evidence used directly by answer claims.",
      defaultOpen: true,
      items: buckets.cited
    },
    {
      id: "high_relevance_uncited",
      title: "High relevance, not cited",
      description: "Strong retrieval hits that synthesis did not use.",
      defaultOpen: true,
      items: buckets.high_relevance_uncited
    },
    {
      id: "duplicates",
      title: "Duplicates and repeated patterns",
      description: "Collapsed rows with related matches or repeated snippets.",
      defaultOpen: false,
      items: buckets.duplicates
    },
    {
      id: "other",
      title: "Other retrieved evidence",
      description: "Lower-priority retrieval leads kept for inspection.",
      defaultOpen: false,
      items: buckets.other
    }
  ];
  return groups.filter((group) => group.items.length > 0);
}

export function sortEvidenceListItems(
  items: SearchResultItem[],
  sortMode: EvidenceListSort,
  citedIds: Set<string>
) {
  return [...items].sort((left, right) => {
    if (sortMode === "cited") {
      const citedDelta = Number(isResultItemCited(right, citedIds)) - Number(isResultItemCited(left, citedIds));
      if (citedDelta) return citedDelta;
      return scoreForSort(right) - scoreForSort(left);
    }
    if (sortMode === "relevance") {
      return scoreForSort(right) - scoreForSort(left);
    }
    if (sortMode === "source") {
      return left.source.localeCompare(right.source) || pathForSort(left).localeCompare(pathForSort(right));
    }
    return pathForSort(left).localeCompare(pathForSort(right));
  });
}

export function isResultItemCited(item: SearchResultItem, citedIds: Set<string>) {
  return item.evidenceIds.some((evidenceId) => citedIds.has(evidenceId));
}

export function isDuplicateItem(item: SearchResultItem) {
  return item.matchCount > 1 || item.relatedMatches.length > 0;
}

export function evidenceListReason(item: SearchResultItem, citedIds: Set<string>, response: InvestigateSearchResponse) {
  const coverage = citationCoverage(response);
  const missingIds = new Set(coverage?.missingRequiredEvidenceIds ?? []);
  if (isCoverageGapItem(item, missingIds)) return "Required by citation coverage but missing from the answer.";
  if (isResultItemCited(item, citedIds)) return "Used by one or more answer claims.";
  if (isHighRelevanceUncited(item, citedIds)) return "High-ranked retrieval lead that was not selected by synthesis.";
  if (isDuplicateItem(item)) return `Collapsed with ${Math.max(item.matchCount, item.relatedMatches.length + 1)} related match(es).`;
  return "Retrieved as supporting context but not selected for the answer.";
}

export function evidenceItemSearchText(item: SearchResultItem) {
  return [
    item.label,
    item.source,
    item.sourcePath,
    item.displaySnippet,
    item.rankReason,
    item.entityType,
    item.chunkType,
    item.headingPath.join(" ")
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function isCoverageGapItem(item: SearchResultItem, missingRequiredIds: Set<string>) {
  return item.evidenceIds.some((evidenceId) => missingRequiredIds.has(evidenceId));
}

function isHighRelevanceUncited(item: SearchResultItem, citedIds: Set<string>) {
  if (isResultItemCited(item, citedIds)) return false;
  const rank = sourceRank(item.scoreLabel);
  return rank !== null ? rank <= 3 : scoreForSort(item) >= 0.75;
}

function sourceRank(value: string) {
  const match = value.match(/^#(\d+)$/);
  return match ? Number(match[1]) : null;
}

function scoreForSort(item: SearchResultItem) {
  return typeof item.score === "number" && Number.isFinite(item.score) ? item.score : -1;
}

function pathForSort(item: SearchResultItem) {
  return item.sourcePath ?? item.label;
}
