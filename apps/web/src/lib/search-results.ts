import type {
  ExactSearchHit,
  GraphRagPath,
  GraphSearchHit,
  SearchInvestigationResultRef,
  SemanticSearchHit
} from "@/lib/api";

export type SearchResultKind = "semantic_chunk" | "exact_match" | "graph_entity" | "graphrag_path";
export type SearchResultSource = "semantic" | "exact" | "graph" | "graphrag";
export type SearchSort = "relevance" | "confidence" | "date";

export type SearchResultItem = {
  id: string;
  kind: SearchResultKind;
  source: SearchResultSource;
  repoId: string;
  label: string;
  sourcePath: string | null;
  lineStart: number | null;
  lineEnd: number | null;
  snippet: string | null;
  displaySnippet: string | null;
  score: number | null;
  scorePercentile: number | null;
  scoreLabel: string;
  rankReason: string;
  sortDate: string | null;
  evidenceIds: string[];
  entityRefs: string[];
  entityType: string | null;
  chunkType: string | null;
  headingPath: string[];
  groupKey: string;
  matchCount: number;
  relatedMatches: SearchRelatedMatch[];
  graphPath: GraphRagPath | null;
  raw: unknown;
};

export type SearchRelatedMatch = {
  id: string;
  source: SearchResultSource;
  label: string;
  sourcePath: string | null;
  lineStart: number | null;
  lineEnd: number | null;
  displaySnippet: string | null;
  evidenceIds: string[];
  scoreLabel: string;
};

export type SearchFilters = {
  sources: SearchResultSource[];
  entityTypes: string[];
  chunkTypes: string[];
  repoIds: string[];
  minScore: number;
};

export type FacetOption = {
  value: string;
  count: number;
};

export type SearchFacets = {
  source: FacetOption[];
  entityType: FacetOption[];
  chunkType: FacetOption[];
  repo: FacetOption[];
};

export function semanticToResult(hit: SemanticSearchHit): SearchResultItem {
  const evidenceIds = evidenceIdsFrom(hit.evidence_ids, hit.evidence_id);
  const rankReason = hit.rank_reason || scoreReason(hit.payload) || "Semantic vector/hybrid score.";
  return {
    id: `semantic:${hit.chunk_hash}:${hit.score}`,
    kind: "semantic_chunk",
    source: "semantic",
    repoId: hit.repo_id,
    label: hit.entity_name || hit.path,
    sourcePath: hit.source_path || hit.path,
    lineStart: hit.line_start,
    lineEnd: hit.line_end,
    snippet: hit.text_preview,
    displaySnippet: hit.text_preview,
    score: hit.score,
    scorePercentile: null,
    scoreLabel: rawScoreLabel(hit.score),
    rankReason: humanizeRankReason(rankReason),
    sortDate: hit.sort_date || hit.commit_sha || null,
    evidenceIds,
    entityRefs: [hit.entity_id].filter(Boolean),
    entityType: hit.entity_type || null,
    chunkType: hit.chunk_type || null,
    headingPath: hit.heading_path ?? [],
    groupKey: "",
    matchCount: 1,
    relatedMatches: [],
    graphPath: null,
    raw: hit
  };
}

export function exactToResult(hit: ExactSearchHit): SearchResultItem {
  const evidenceIds = evidenceIdsFrom(hit.evidence_ids, hit.evidence_id);
  return {
    id: `exact:${hit.path}:${hit.line_start}:${hit.line_end}:${hit.score}`,
    kind: "exact_match",
    source: "exact",
    repoId: hit.repo_id,
    label: hit.path,
    sourcePath: hit.source_path || hit.path,
    lineStart: hit.line_start,
    lineEnd: hit.line_end,
    snippet: hit.text,
    displaySnippet: hit.text,
    score: hit.score,
    scorePercentile: null,
    scoreLabel: rawScoreLabel(hit.score),
    rankReason: humanizeRankReason(hit.rank_reason || "Exact lexical match score."),
    sortDate: hit.sort_date || null,
    evidenceIds,
    entityRefs: [],
    entityType: null,
    chunkType: null,
    headingPath: [],
    groupKey: "",
    matchCount: 1,
    relatedMatches: [],
    graphPath: null,
    raw: hit
  };
}

export function graphToResult(hit: GraphSearchHit): SearchResultItem {
  const dataEntityId = typeof hit.data.entity_id === "string" ? hit.data.entity_id : null;
  const dataEntityType = typeof hit.data.entity_type === "string" ? hit.data.entity_type : null;
  const evidenceIds = evidenceIdsFrom(hit.evidence_ids, hit.evidence_id);
  const entityRefs = [hit.node_id, dataEntityId].filter(isString);
  return {
    id: `graph:${hit.node_id}:${hit.score}`,
    kind: "graph_entity",
    source: "graph",
    repoId: hit.repo_id,
    label: hit.label,
    sourcePath: hit.source_path || hit.path,
    lineStart: hit.line_start,
    lineEnd: hit.line_end,
    snippet: `${hit.node_type}: ${hit.label}`,
    displaySnippet: `${hit.node_type}: ${hit.label}`,
    score: hit.score,
    scorePercentile: null,
    scoreLabel: rawScoreLabel(hit.score),
    rankReason: humanizeRankReason(hit.rank_reason || "Graph node matched query terms."),
    sortDate: hit.sort_date || stringOrNull(hit.data.commit_sha),
    evidenceIds,
    entityRefs,
    entityType: dataEntityType || hit.node_type,
    chunkType: null,
    headingPath: headingPathFrom(hit.data),
    groupKey: "",
    matchCount: 1,
    relatedMatches: [],
    graphPath: null,
    raw: hit
  };
}

export function graphPathToResult(
  path: GraphRagPath,
  repoId: string,
  seedScore: number | null
): SearchResultItem {
  const firstNode = path.nodes.find((node) => node.path) ?? path.nodes[0] ?? null;
  const evidenceIds = [...new Set(path.evidence_ids.filter(Boolean))];
  return {
    id: `graphrag:${path.id}`,
    kind: "graphrag_path",
    source: "graphrag",
    repoId,
    label: graphPathLabel(path),
    sourcePath: firstNode?.path ?? null,
    lineStart: firstNode?.line_start ?? null,
    lineEnd: firstNode?.line_end ?? null,
    snippet: path.explanation,
    displaySnippet: path.explanation,
    score: seedScore,
    scorePercentile: null,
    scoreLabel: seedScore === null ? "Graph path" : rawScoreLabel(seedScore),
    rankReason: humanizeRankReason(
      seedScore === null
        ? "GraphRAG path expanded from graph evidence."
        : "GraphRAG path expanded from semantic seed score."
    ),
    sortDate: graphPathDate(path),
    evidenceIds,
    entityRefs: path.nodes.map((node) => node.id),
    entityType: "graph_path",
    chunkType: null,
    headingPath: [],
    groupKey: "",
    matchCount: 1,
    relatedMatches: [],
    graphPath: path,
    raw: path
  };
}

export function normalizeSearchResults(input: {
  exactHits?: ExactSearchHit[];
  semanticHits?: SemanticSearchHit[];
  graphHits?: GraphSearchHit[];
  graphPaths?: GraphRagPath[];
  repoId: string;
}): SearchResultItem[] {
  const semantic = (input.semanticHits ?? []).map(semanticToResult);
  const exact = (input.exactHits ?? []).map(exactToResult);
  const graph = (input.graphHits ?? []).map(graphToResult);
  const seedScores = new Map(semantic.map((item) => [firstEvidenceId(item), item.score]));
  const graphPaths = (input.graphPaths ?? []).map((path) =>
    graphPathToResult(
      path,
      input.repoId,
      seedScores.get(path.seed_id) ?? seedScores.get(path.evidence_ids[0] ?? "") ?? null
    )
  );
  return dedupeVisibleEvidence([...semantic, ...graphPaths, ...graph, ...exact]);
}

export function prepareSearchResults(items: SearchResultItem[], query: string): SearchResultItem[] {
  const tokens = highlightTokens(query);
  const prepared = items.map((item) => ({
    ...item,
    displaySnippet: queryCenteredSnippet(item.snippet || item.label, tokens),
    groupKey: groupKeyFor(item)
  }));
  return assignSourceRanks(groupRepeatedExactPatterns(groupFileSectionMatches(prepared)));
}

export function filterSearchResults(
  items: SearchResultItem[],
  filters: SearchFilters
): SearchResultItem[] {
  return items.filter((item) => {
    if (filters.sources.length && !filters.sources.includes(item.source)) return false;
    if (
      filters.entityTypes.length &&
      (!item.entityType || !filters.entityTypes.includes(item.entityType))
    )
      return false;
    if (
      filters.chunkTypes.length &&
      (!item.chunkType || !filters.chunkTypes.includes(item.chunkType))
    )
      return false;
    if (filters.repoIds.length && !filters.repoIds.includes(item.repoId)) return false;
    if (item.score !== null && item.score < filters.minScore) return false;
    return true;
  });
}

export function sortSearchResults(items: SearchResultItem[], sort: SearchSort): SearchResultItem[] {
  return [...items].sort((left, right) => {
    if (sort === "confidence")
      return scoreValue(right) - scoreValue(left) || left.label.localeCompare(right.label);
    if (sort === "date")
      return dateValue(right) - dateValue(left) || scoreValue(right) - scoreValue(left);
    return relevanceValue(right) - relevanceValue(left) || left.label.localeCompare(right.label);
  });
}

export function buildFacets(items: SearchResultItem[]): SearchFacets {
  return {
    source: facet(items.map((item) => item.source)),
    entityType: facet(items.map((item) => item.entityType).filter(isString)),
    chunkType: facet(items.map((item) => item.chunkType).filter(isString)),
    repo: facet(items.map((item) => item.repoId))
  };
}

export function resultRef(item: SearchResultItem): SearchInvestigationResultRef {
  return {
    source: item.source,
    result_type: item.kind,
    evidence_id: item.evidenceIds[0] ?? null,
    evidence_ids: item.evidenceIds,
    repo_id: item.repoId,
    path: item.sourcePath,
    line_start: item.lineStart,
    line_end: item.lineEnd,
    label: item.label,
    score: item.score,
    entity_id: item.entityRefs[0] ?? null
  };
}

export function highlightTokens(query: string): string[] {
  return [...new Set(query.toLowerCase().match(/[a-z0-9_.:/#-]+/g) ?? [])].filter(
    (token) => token.length > 1
  );
}

export function queryCenteredSnippet(text: string, tokens: string[], windowChars = 24): string {
  const normalized = text.replace(/\s+/g, " ").trim();
  if (!normalized) return "";
  const match = firstTokenMatch(normalized, tokens);
  if (!match) return truncateText(normalized, 220);
  const start = Math.max(0, match.index - windowChars);
  const end = Math.min(normalized.length, match.index + match.length + windowChars);
  const left = start > 0 ? "..." : "";
  const right = end < normalized.length ? "..." : "";
  return `${left}${normalized.slice(start, end).trim()}${right}`;
}

function dedupeVisibleEvidence(items: SearchResultItem[]) {
  const seenEvidence = new Set<string>();
  const seenIds = new Set<string>();
  const result: SearchResultItem[] = [];
  for (const item of items) {
    const evidenceKey = item.evidenceIds[0] ?? "";
    if (evidenceKey && seenEvidence.has(evidenceKey)) continue;
    if (seenIds.has(item.id)) continue;
    if (evidenceKey) seenEvidence.add(evidenceKey);
    seenIds.add(item.id);
    result.push(item);
  }
  return result;
}

function groupFileSectionMatches(items: SearchResultItem[]): SearchResultItem[] {
  const groups = new Map<string, SearchResultItem[]>();
  for (const item of items) {
    const group = groups.get(item.groupKey) ?? [];
    group.push(item);
    groups.set(item.groupKey, group);
  }
  const merged: SearchResultItem[] = [];
  for (const group of groups.values()) {
    const [representative, ...related] = [...group].sort(
      (left, right) =>
        relevanceValue(right) - relevanceValue(left) || left.label.localeCompare(right.label)
    );
    merged.push({
      ...representative,
      evidenceIds: uniqueStrings(group.flatMap((item) => item.evidenceIds)),
      entityRefs: uniqueStrings(group.flatMap((item) => item.entityRefs)),
      matchCount: group.length,
      relatedMatches: related.map(relatedMatchFromItem)
    });
  }
  return merged;
}

function groupRepeatedExactPatterns(items: SearchResultItem[]): SearchResultItem[] {
  const groups = new Map<string, SearchResultItem[]>();
  for (const item of items) {
    if (item.source !== "exact") continue;
    const key = repeatedSnippetKey(item.displaySnippet || item.snippet || "");
    if (!key) continue;
    groups.set(key, [...(groups.get(key) ?? []), item]);
  }

  const groupedIds = new Set<string>();
  const patternGroups = new Map<string, SearchResultItem>();
  for (const [key, group] of groups.entries()) {
    if (group.length < 3) continue;
    const sorted = [...group].sort(
      (left, right) =>
        scoreValue(right) - scoreValue(left) || locationKey(left).localeCompare(locationKey(right))
    );
    const [representative, ...related] = sorted;
    const commonPath = commonDirectory(group);
    const matchCount = group.reduce((total, item) => total + Math.max(1, item.matchCount), 0);
    const allMatches = [
      ...related.map(relatedMatchFromItem),
      ...sorted.flatMap((item) => item.relatedMatches)
    ];
    for (const item of group) groupedIds.add(item.id);
    patternGroups.set(key, {
      ...representative,
      id: `exact-pattern:${hashString(key)}`,
      label: `Repeated exact pattern in ${commonPath || "multiple files"}`,
      matchCount,
      evidenceIds: uniqueStrings(group.flatMap((item) => item.evidenceIds)),
      entityRefs: uniqueStrings(group.flatMap((item) => item.entityRefs)),
      rankReason: `Repeated exact boilerplate pattern across ${matchCount} files. Collapsed to reduce noise.`,
      relatedMatches: allMatches.slice(0, 30)
    });
  }

  if (patternGroups.size === 0) return items;
  return [...items.filter((item) => !groupedIds.has(item.id)), ...[...patternGroups.values()]];
}

function assignSourceRanks(items: SearchResultItem[]): SearchResultItem[] {
  const rankById = new Map<string, { scorePercentile: number | null; scoreLabel: string }>();
  const sources = uniqueStrings(items.map((item) => item.source)) as SearchResultSource[];
  for (const source of sources) {
    const ranked = items
      .filter((item) => item.source === source)
      .sort((left, right) => relevanceValue(right) - relevanceValue(left));
    ranked.forEach((item, index) => {
      rankById.set(item.id, {
        scorePercentile: null,
        scoreLabel: `#${index + 1}`
      });
    });
  }
  return items.map((item) => ({
    ...item,
    ...(rankById.get(item.id) ?? {
      scorePercentile: null,
      scoreLabel: item.source === "graphrag" ? "Graph path" : "Unscored"
    }),
    relatedMatches: item.relatedMatches.map((related) => ({
      ...related,
      scoreLabel: rankById.get(related.id)?.scoreLabel ?? related.scoreLabel
    }))
  }));
}

function relatedMatchFromItem(item: SearchResultItem): SearchRelatedMatch {
  return {
    id: item.id,
    source: item.source,
    label: item.label,
    sourcePath: item.sourcePath,
    lineStart: item.lineStart,
    lineEnd: item.lineEnd,
    displaySnippet: item.displaySnippet,
    evidenceIds: item.evidenceIds,
    scoreLabel: item.scoreLabel
  };
}

function repeatedSnippetKey(snippet: string) {
  const normalized = snippet
    .toLowerCase()
    .replace(/\buse\s+\\?task\s*\(/g, "use task(")
    .replace(/subagent_type\s*=\s*["'][^"']+["']/g, 'subagent_type="<subagent>"')
    .replace(/oh-my-[a-z0-9_-]+:[a-z0-9_-]+/g, "oh-my-<harness>:<role>")
    .replace(/[a-f0-9]{8,}/g, "<hash>")
    .replace(/\s+/g, " ")
    .trim();
  if (normalized.length < 24) return null;
  return normalized;
}

function groupKeyFor(item: SearchResultItem): string {
  const path = item.sourcePath || item.label;
  const heading = item.headingPath.join(" / ").trim();
  const lineBucket =
    item.lineStart === null ? "unknown" : String(Math.floor(Math.max(0, item.lineStart) / 10));
  const section = heading || `${item.entityType || item.kind}:${lineBucket}`;
  return [item.source, item.repoId, path, section].join("\0");
}

function evidenceIdsFrom(values: string[] | undefined, fallback: string | null | undefined) {
  return [...new Set([...(values ?? []), fallback].filter(isString))];
}

function scoreReason(payload: Record<string, unknown>) {
  const reason = payload.score_reason;
  if (!reason || typeof reason !== "object" || Array.isArray(reason)) return null;
  return Object.entries(reason)
    .map(([key, value]) => `${key.replaceAll("_", " ")}=${String(value)}`)
    .join(", ");
}

function humanizeRankReason(value: string): string {
  const normalized = value.trim();
  if (!normalized) return "Ranked by retrieval relevance.";
  const parts = normalized
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);
  const humanParts = parts.map(humanizeRankReasonPart).filter(Boolean);
  if (humanParts.length > 0) return `Matched on: ${humanParts.join(" + ")}.`;
  return normalized;
}

function humanizeRankReasonPart(part: string): string | null {
  const [rawKey, rawValue] = part.split("=").map((value) => value?.trim());
  if (!rawKey || rawValue === undefined) return null;
  const key = rawKey.toLowerCase().replaceAll("_", " ");
  const numberValue = Number(rawValue);
  if (key === "dense score" && Number.isFinite(numberValue)) {
    return `semantic similarity ${numberValue.toFixed(2)}`;
  }
  if (key === "lexical hits" && Number.isFinite(numberValue)) {
    return `${Math.round(numberValue)} exact term ${Math.round(numberValue) === 1 ? "hit" : "hits"}`;
  }
  if (key === "phrase bonus" && Number.isFinite(numberValue) && numberValue > 0) {
    return "phrase match";
  }
  if (key === "harness signal bonus" && Number.isFinite(numberValue) && numberValue > 0) {
    return "harness-specific signal";
  }
  if (Number.isFinite(numberValue)) return `${key} ${numberValue.toFixed(2)}`;
  return `${key} ${rawValue}`;
}

function rawScoreLabel(score: number | null): string {
  return score === null ? "Unscored" : score.toFixed(2);
}

function headingPathFrom(data: Record<string, unknown>) {
  const metadata = data.metadata;
  if (!metadata || typeof metadata !== "object" || Array.isArray(metadata)) return [];
  const headingPath = (metadata as Record<string, unknown>).heading_path;
  return Array.isArray(headingPath) ? headingPath.map(String) : [];
}

function graphPathLabel(path: GraphRagPath) {
  const labels = path.nodes.slice(0, 3).map((node) => node.label);
  return labels.length ? labels.join(" -> ") : "Evidence graph path";
}

function graphPathDate(path: GraphRagPath) {
  for (const node of path.nodes) {
    const commit = stringOrNull(node.data.commit_sha);
    if (commit) return commit;
  }
  return null;
}

function facet(values: string[]): FacetOption[] {
  const counts = new Map<string, number>();
  for (const value of values) counts.set(value, (counts.get(value) ?? 0) + 1);
  return [...counts.entries()]
    .map(([value, count]) => ({ value, count }))
    .sort((left, right) => right.count - left.count || left.value.localeCompare(right.value));
}

function firstEvidenceId(item: SearchResultItem) {
  return item.evidenceIds[0] ?? "";
}

function scoreValue(item: SearchResultItem) {
  return item.score ?? Number.NEGATIVE_INFINITY;
}

function relevanceValue(item: SearchResultItem) {
  const sourceBoost =
    item.source === "semantic"
      ? 1.1
      : item.source === "graphrag"
        ? 0.9
        : item.source === "graph"
          ? 0.5
          : 0;
  const repeatedExactPenalty =
    item.source === "exact" && item.matchCount >= 3
      ? Math.min(2, Math.log10(item.matchCount + 1))
      : 0;
  return scoreValue(item) + sourceBoost - repeatedExactPenalty;
}

function dateValue(item: SearchResultItem) {
  if (!item.sortDate) return Number.NEGATIVE_INFINITY;
  const parsed = Date.parse(item.sortDate);
  return Number.isNaN(parsed) ? Number.NEGATIVE_INFINITY : parsed;
}

function stringOrNull(value: unknown) {
  return typeof value === "string" && value ? value : null;
}

function isString(value: unknown): value is string {
  return typeof value === "string" && value.length > 0;
}

function firstTokenMatch(text: string, tokens: string[]) {
  const lower = text.toLowerCase();
  let best: { index: number; length: number } | null = null;
  for (const token of tokens) {
    const escaped = escapeRegExp(token.toLowerCase());
    const matcher = new RegExp(`${escaped}s?`, "i");
    const match = matcher.exec(lower);
    if (!match || match.index < 0) continue;
    if (!best || match.index < best.index) best = { index: match.index, length: match[0].length };
  }
  return best;
}

function truncateText(text: string, maxLength: number) {
  if (text.length <= maxLength) return text;
  return `${text.slice(0, maxLength).trimEnd()}...`;
}

function uniqueStrings(values: string[]) {
  return [...new Set(values.filter(isString))];
}

function commonDirectory(items: SearchResultItem[]) {
  const directories = items
    .map((item) => dirname(item.sourcePath || item.label))
    .filter((value) => value !== ".");
  if (!directories.length) return "";
  const split = directories.map((directory) => directory.split("/").filter(Boolean));
  const common: string[] = [];
  for (let index = 0; index < split[0].length; index += 1) {
    const candidate = split[0][index];
    if (split.every((parts) => parts[index] === candidate)) common.push(candidate);
    else break;
  }
  return common.length ? `${common.join("/")}/` : "multiple files";
}

function dirname(path: string) {
  const index = path.lastIndexOf("/");
  return index <= 0 ? "." : path.slice(0, index);
}

function locationKey(item: SearchResultItem) {
  return `${item.sourcePath || item.label}:${item.lineStart ?? ""}:${item.lineEnd ?? ""}`;
}

function hashString(value: string) {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0).toString(16);
}

function escapeRegExp(value: string) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
