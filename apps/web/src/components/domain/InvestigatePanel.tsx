"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Bot, FileSearch, Loader2, Search, Send } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";

import { EvidenceGraphCanvas } from "@/components/domain/EvidenceGraphCanvas";
import { EmptyState, ErrorState, LoadingPanel } from "@/components/domain/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  apiClient,
  type InvestigateOutputMode,
  type InvestigateSearchResponse
} from "@/lib/api";
import {
  answerAudit,
  buildDiagnosticsTimeline,
  buildRetrieverMatrix,
  citationCoverage,
  graphPathQuality,
  sourceLabel,
  type DiagnosticsStatus
} from "@/lib/investigate-diagnostics";
import {
  buildEvidenceMapRegions,
  evidenceMapRegionSourceLabel,
  type EvidenceMapPoint,
  type EvidenceMapRegion
} from "@/lib/investigate-evidence-map";
import {
  evidenceListReason,
  groupEvidenceListItems,
  isResultItemCited,
  type EvidenceListScope,
  type EvidenceListSort
} from "@/lib/investigate-evidence-list";
import { normalizeSearchResults, prepareSearchResults, type SearchResultItem } from "@/lib/search-results";

type InvestigatePanelProps = {
  initialMode?: InvestigateOutputMode;
};

export function InvestigatePanel({ initialMode = "answer" }: InvestigatePanelProps) {
  const searchParams = useSearchParams();
  const [repoId, setRepoId] = useState(searchParams.get("repo") ?? "");
  const [query, setQuery] = useState(searchParams.get("q") ?? "");
  const mode: InvestigateOutputMode = initialMode;
  const [activeResultTab, setActiveResultTab] = useState<"answer" | "evidence" | "diagnostics">(
    initialMode === "answer" ? "answer" : "evidence"
  );
  const reposQuery = useQuery({ queryKey: ["repos"], queryFn: apiClient.listRepos });

  useEffect(() => {
    if (!repoId && (reposQuery.data ?? []).length > 0) {
      setRepoId((reposQuery.data ?? [])[0].repo_id);
    }
  }, [repoId, reposQuery.data]);

  const investigateMutation = useMutation<InvestigateSearchResponse, Error>({
    mutationFn: () =>
      apiClient.investigateSearch({
        repo_id: repoId,
        query,
        output_mode: mode,
        intent_mode: "auto",
        limit: mode === "answer" ? 8 : 20
      })
  });

  const pending = investigateMutation.isPending;
  const error = investigateMutation.error;
  const activePlan = investigateMutation.data?.retrieval_plan ?? null;
  const resultItems = useMemo(() => {
    if (!investigateMutation.data) return [];
    return prepareSearchResults(
      normalizeSearchResults({
        repoId: investigateMutation.data.repo_id,
        exactHits: investigateMutation.data.exact_hits,
        semanticHits: investigateMutation.data.semantic_hits,
        graphHits: investigateMutation.data.graph_hits,
        graphPaths: investigateMutation.data.graph_paths
      }),
      query
    );
  }, [investigateMutation.data, query]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!repoId || !query.trim() || pending) return;
    setActiveResultTab(mode === "answer" ? "answer" : "evidence");
    investigateMutation.mutate();
  };

  return (
    <div className="space-y-4">
      <Card className="hg-panel">
        <CardContent className="p-4">
          <form className="grid gap-3 xl:grid-cols-[240px_minmax(0,1fr)_auto]" onSubmit={submit}>
            <Select value={repoId} onChange={(event) => setRepoId(event.target.value)}>
              <option value="">Select repo</option>
              {(reposQuery.data ?? []).map((repo) => (
                <option key={repo.repo_id} value={repo.repo_id}>
                  {repo.display_name || repo.repo_id}
                </option>
              ))}
            </Select>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-muted-foreground" />
              <Input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search or ask, e.g. How does Team operation execute?"
                className="pl-9"
              />
            </div>
            <Button type="submit" disabled={!repoId || !query.trim() || pending}>
              {pending ? <Loader2 className="size-4 animate-spin" /> : mode === "answer" ? <Send className="size-4" /> : <Search className="size-4" />}
              {mode === "answer" ? "Ask" : "Search"}
            </Button>
          </form>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {activePlan ? <RetrievalPlanChips plan={activePlan} /> : null}
          </div>
        </CardContent>
      </Card>

      {reposQuery.isLoading ? <LoadingPanel rows={2} /> : null}
      {reposQuery.isError ? <ErrorState message={reposQuery.error.message} /> : null}
      {error ? <ErrorState message={error.message} /> : null}
      {!pending && !investigateMutation.data ? (
        <EmptyState title="Start an investigation" detail={mode === "answer" ? "Ask a question and inspect the cited evidence behind each claim." : "Search source evidence with adaptive retrieval."} />
      ) : null}
      {investigateMutation.data ? (
        <InvestigateResults
          activeTab={activeResultTab}
          items={resultItems}
          onTabChange={setActiveResultTab}
          response={investigateMutation.data}
        />
      ) : null}
    </div>
  );
}

function RetrievalPlanChips({ plan }: { plan: { question_type: string; primary: string[]; fallback: string[] } }) {
  return (
    <>
      <Badge variant="secondary">detected {plan.question_type.replaceAll("_", " ")}</Badge>
      <Badge variant="muted">primary {plan.primary.join(" + ") || "none"}</Badge>
      {plan.fallback.length ? <Badge variant="muted">secondary {plan.fallback.join(" + ")}</Badge> : null}
    </>
  );
}

function InvestigateResults({
  activeTab,
  items,
  onTabChange,
  response
}: {
  activeTab: "answer" | "evidence" | "diagnostics";
  items: SearchResultItem[];
  onTabChange: (tab: "answer" | "evidence" | "diagnostics") => void;
  response: InvestigateSearchResponse;
}) {
  const answerAvailable = Boolean(response.answer);
  const [selectedEvidenceId, setSelectedEvidenceId] = useState<string | null>(null);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {answerAvailable ? (
          <Button type="button" size="sm" variant={activeTab === "answer" ? "default" : "outline"} onClick={() => onTabChange("answer")}>
            <Bot className="size-4" />
            Answer
          </Button>
        ) : null}
        <Button type="button" size="sm" variant={activeTab === "evidence" ? "default" : "outline"} onClick={() => onTabChange("evidence")}>
          <FileSearch className="size-4" />
          Evidence
        </Button>
        <Button type="button" size="sm" variant={activeTab === "diagnostics" ? "default" : "outline"} onClick={() => onTabChange("diagnostics")}>
          Diagnostics
        </Button>
      </div>
      {activeTab === "answer" && answerAvailable ? (
        <AnswerResults
          onEvidenceSelect={setSelectedEvidenceId}
          response={response}
          selectedEvidenceId={selectedEvidenceId}
        />
      ) : null}
      {activeTab === "evidence" ? (
        <EvidenceResults
          items={items}
          onEvidenceSelect={setSelectedEvidenceId}
          response={response}
          selectedEvidenceId={selectedEvidenceId}
        />
      ) : null}
      {activeTab === "diagnostics" ? <DiagnosticsResults response={response} /> : null}
    </div>
  );
}

function EvidenceResults({
  items,
  onEvidenceSelect,
  response,
  selectedEvidenceId
}: {
  response: InvestigateSearchResponse;
  items: SearchResultItem[];
  selectedEvidenceId: string | null;
  onEvidenceSelect: (evidenceId: string) => void;
}) {
  const [sourceFilter, setSourceFilter] = useState<string>("all");
  const sources = useMemo(() => Array.from(new Set(items.map((item) => item.source))).sort(), [items]);
  const sourceFilteredItems = useMemo(
    () => (sourceFilter === "all" ? items : items.filter((item) => item.source === sourceFilter)),
    [items, sourceFilter]
  );
  const graphResponse = useMemo(
    () =>
      response.evidence.length > 0
        ? {
            ...response,
            evidence:
              sourceFilter === "all"
                ? response.evidence
                : response.evidence.filter((item) => item.source === sourceFilter)
          }
        : withEvidenceFromSearchItems(response, sourceFilteredItems),
    [response, sourceFilter, sourceFilteredItems]
  );
  const graphAvailable = graphResponse.evidence.length > 0 || graphResponse.graph_paths.length > 0;
  const defaultView = useMemo(
    () => defaultEvidenceView(response.query_type, response.graph_paths.length, graphAvailable),
    [graphAvailable, response.graph_paths.length, response.query_type]
  );
  const [viewMode, setViewMode] = useState<"graph" | "list">(() => defaultView);
  const evidenceMapRegions = useMemo(
    () => buildEvidenceMapRegions({ items: sourceFilteredItems, response }),
    [response, sourceFilteredItems]
  );
  useEffect(() => {
    setViewMode(defaultView);
  }, [defaultView, response.query, response.repo_id]);
  useEffect(() => {
    if (!graphAvailable && viewMode === "graph") {
      setViewMode("list");
    }
  }, [graphAvailable, viewMode]);
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
      <Card className="hg-panel">
        <CardHeader>
          <CardTitle>{sourceFilteredItems.length} evidence results</CardTitle>
          <p className="text-sm text-muted-foreground">
            Query type {response.query_type.replaceAll("_", " ")} · retrieval query{" "}
            <span className="font-mono">{response.retrieval_query}</span>
          </p>
        </CardHeader>
        <CardContent className="space-y-2">
          <div className="mb-3 flex flex-wrap gap-2">
            <Button type="button" size="sm" variant={sourceFilter === "all" ? "default" : "outline"} onClick={() => setSourceFilter("all")}>
              All
            </Button>
            {sources.map((source) => (
              <Button key={source} type="button" size="sm" variant={sourceFilter === source ? "default" : "outline"} onClick={() => setSourceFilter(source)}>
                {source}
              </Button>
            ))}
          </div>
          {graphAvailable ? (
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <Button type="button" size="sm" variant={viewMode === "graph" ? "default" : "outline"} onClick={() => setViewMode("graph")}>
                Graph
              </Button>
              <Button type="button" size="sm" variant={viewMode === "list" ? "default" : "outline"} onClick={() => setViewMode("list")}>
                List
              </Button>
            </div>
          ) : null}
          {viewMode === "graph" && graphAvailable ? (
            <EvidenceGraphCanvas
              onEvidenceSelect={onEvidenceSelect}
              response={graphResponse}
              selectedEvidenceId={selectedEvidenceId}
            />
          ) : null}
          {viewMode === "list" ? (
            sourceFilteredItems.length === 0 ? (
              <EmptyState title="No evidence found" />
            ) : (
              <div className="space-y-3">
                <EvidenceMapPreview
                  onEvidenceSelect={onEvidenceSelect}
                  regions={evidenceMapRegions}
                  selectedEvidenceId={selectedEvidenceId}
                />
                <EvidenceList
                  items={sourceFilteredItems}
                  onEvidenceSelect={onEvidenceSelect}
                  response={response}
                  selectedEvidenceId={selectedEvidenceId}
                />
              </div>
            )
          ) : null}
        </CardContent>
      </Card>
      <RetrievalSummaryCard response={response} />
    </div>
  );
}

function defaultEvidenceView(queryType: string, graphPathCount: number, graphAvailable: boolean): "graph" | "list" {
  if (!graphAvailable) return "list";
  if (queryType === "operation_flow" && graphPathCount > 0) return "graph";
  return "list";
}

function EvidenceMapPreview({
  onEvidenceSelect,
  regions,
  selectedEvidenceId
}: {
  regions: EvidenceMapRegion[];
  selectedEvidenceId: string | null;
  onEvidenceSelect: (evidenceId: string) => void;
}) {
  if (regions.length === 0) return null;
  const totalPoints = regions.reduce((total, region) => total + region.points.length, 0);
  const semanticRegion = regions.find((region) => region.id === "semantic");
  return (
    <div className="rounded-md border border-border bg-secondary/20 p-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-sm font-semibold">Evidence map</div>
          <p className="mt-1 text-xs leading-5 text-muted-foreground">
            {totalPoints} retrieval point{totalPoints === 1 ? "" : "s"} grouped by use and retrieval surface.
            {semanticRegion ? " Semantic dots show proximity, not a factual edge." : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <Badge variant="success">solid = cited</Badge>
          <Badge variant="muted">muted = lead</Badge>
        </div>
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
        {regions.map((region) => (
          <EvidenceMapRegionView
            key={region.id}
            onEvidenceSelect={onEvidenceSelect}
            region={region}
            selectedEvidenceId={selectedEvidenceId}
          />
        ))}
      </div>
    </div>
  );
}

function EvidenceMapRegionView({
  onEvidenceSelect,
  region,
  selectedEvidenceId
}: {
  region: EvidenceMapRegion;
  selectedEvidenceId: string | null;
  onEvidenceSelect: (evidenceId: string) => void;
}) {
  const source = evidenceMapRegionSourceLabel(region.id);
  return (
    <div className="rounded-md border border-border bg-background/35 p-3">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-sm font-semibold">{region.title}</div>
          <p className="mt-1 text-xs leading-5 text-muted-foreground">{region.description}</p>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1">
          <Badge variant={region.id === "cited" ? "success" : "secondary"}>{region.points.length}</Badge>
          {source ? <Badge variant="muted">{source}</Badge> : null}
        </div>
      </div>
      <div className="mt-3 flex min-h-12 flex-wrap items-end gap-2 rounded-md border border-border/70 bg-ink/60 p-2">
        {region.points.slice(0, 18).map((point) => (
          <EvidenceMapPointButton
            key={point.id}
            onEvidenceSelect={onEvidenceSelect}
            point={point}
            selected={Boolean(selectedEvidenceId && point.evidenceIds.includes(selectedEvidenceId))}
          />
        ))}
        {region.points.length > 18 ? (
          <span className="rounded-full border border-border bg-secondary px-2 py-1 text-[11px] text-muted-foreground">
            +{region.points.length - 18}
          </span>
        ) : null}
      </div>
    </div>
  );
}

function EvidenceMapPointButton({
  onEvidenceSelect,
  point,
  selected
}: {
  point: EvidenceMapPoint;
  selected: boolean;
  onEvidenceSelect: (evidenceId: string) => void;
}) {
  const size = Math.round(10 + (point.relevancePercent / 100) * 14);
  const primaryEvidenceId = point.primaryEvidenceId;
  return (
    <button
      aria-label={`${point.label} · ${sourceLabel(point.source)} · ${Math.round(point.relevancePercent)} percent relevance`}
      className={`rounded-full border transition ${
        selected
          ? "border-primary ring-2 ring-primary/40"
          : point.cited
            ? "border-[hsl(var(--signal)/0.75)]"
            : "border-border opacity-70 hover:opacity-100"
      } ${pointClasses(point.source, point.cited)}`}
      disabled={!primaryEvidenceId}
      onClick={() => {
        if (primaryEvidenceId) onEvidenceSelect(primaryEvidenceId);
      }}
      style={{ height: size, width: size }}
      title={`${point.label}\n${point.path ?? "unknown path"}\n${sourceLabel(point.source)} · ${Math.round(point.relevancePercent)}% relevance${point.count > 1 ? ` · ${point.count} refs` : ""}`}
      type="button"
    />
  );
}

function pointClasses(source: string, cited: boolean) {
  const opacity = cited ? "" : "bg-opacity-70";
  if (source === "semantic") return `bg-[hsl(var(--primary))] ${opacity}`;
  if (source === "exact") return `bg-[hsl(var(--signal))] ${opacity}`;
  if (source === "graph") return `bg-[hsl(var(--lane-agent))] ${opacity}`;
  if (source === "graphrag") return `bg-[hsl(var(--warning))] ${opacity}`;
  return `bg-muted-foreground ${opacity}`;
}

function withEvidenceFromSearchItems(
  response: InvestigateSearchResponse,
  items: SearchResultItem[]
): InvestigateSearchResponse {
  return {
    ...response,
    evidence: items.map((item) => ({
      source: item.source,
      repo_id: item.repoId,
      label: item.label,
      path: item.sourcePath,
      line_start: item.lineStart,
      line_end: item.lineEnd,
      preview: item.displaySnippet,
      score: item.score ?? 0,
      evidence_id: item.evidenceIds[0] ?? null,
      metadata: {}
    }))
  };
}

type EvidenceListDisplayMode = "cards" | "table";

function EvidenceList({
  items,
  onEvidenceSelect,
  response,
  selectedEvidenceId
}: {
  items: SearchResultItem[];
  response: InvestigateSearchResponse;
  selectedEvidenceId: string | null;
  onEvidenceSelect: (evidenceId: string) => void;
}) {
  const [scope, setScope] = useState<EvidenceListScope>("all");
  const [sortMode, setSortMode] = useState<EvidenceListSort>("cited");
  const [displayMode, setDisplayMode] = useState<EvidenceListDisplayMode>("cards");
  const [expandedItemId, setExpandedItemId] = useState<string | null>(null);
  const [textFilter, setTextFilter] = useState("");
  const [pinnedItemIds, setPinnedItemIds] = useState<Set<string>>(() => new Set());
  const evidenceById = useMemo(() => evidenceNumbering(response.evidence), [response.evidence]);
  const segments = useMemo(() => answerSegments(response), [response]);
  const citedIds = useMemo(
    () => new Set(segments.flatMap((segment) => segment.evidence_ids).filter((id) => evidenceById.has(id))),
    [evidenceById, segments]
  );
  const groups = useMemo(
    () =>
      groupEvidenceListItems({
        items,
        response,
        citedIds,
        pinnedItemIds,
        scope,
        sortMode,
        textFilter
      }),
    [citedIds, items, pinnedItemIds, response, scope, sortMode, textFilter]
  );
  const filteredItems = useMemo(() => groups.flatMap((group) => group.items), [groups]);
  const coverage = citationCoverage(response);
  const citedCount = items.filter((item) => isResultItemCited(item, citedIds)).length;
  const togglePinned = (itemId: string) => {
    setPinnedItemIds((current) => {
      const next = new Set(current);
      if (next.has(itemId)) next.delete(itemId);
      else next.add(itemId);
      return next;
    });
  };
  return (
    <div className="space-y-3">
      <div className="rounded-md border border-border bg-secondary/20 p-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-sm font-semibold">List controls</div>
            <p className="text-xs text-muted-foreground">
              {citedCount}/{items.length} retrieved rows support answer claims.
            </p>
            {coverage?.missingRequiredEvidenceIds.length ? (
              <p className="mt-1 text-xs text-[hsl(var(--warning))]">
                {coverage.missingRequiredEvidenceIds.length} required evidence ref(s) are still missing from answer citations.
              </p>
            ) : null}
          </div>
          <div className="flex flex-wrap gap-2">
            {[
              ["all", "All"],
              ["coverage_gap", "Coverage gaps"],
              ["cited", "Only cited"],
              ["uncited", "Not cited"],
              ["high_relevance", "High relevance"],
              ["duplicates", "Duplicates"],
              ["pinned", `Pinned (${pinnedItemIds.size})`]
            ].map(([value, label]) => (
              <Button
                key={value}
                type="button"
                size="sm"
                variant={scope === value ? "default" : "outline"}
                onClick={() => setScope(value as EvidenceListScope)}
              >
                {label}
              </Button>
            ))}
          </div>
        </div>
        <div className="mt-3 grid gap-2 lg:grid-cols-[minmax(0,1fr)_auto]">
          <Input
            value={textFilter}
            onChange={(event) => setTextFilter(event.target.value)}
            placeholder="Filter list by path, snippet, source, or reason"
          />
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">View</span>
            <Button type="button" size="sm" variant={displayMode === "cards" ? "default" : "outline"} onClick={() => setDisplayMode("cards")}>
              Cards
            </Button>
            <Button type="button" size="sm" variant={displayMode === "table" ? "default" : "outline"} onClick={() => setDisplayMode("table")}>
              Table
            </Button>
          </div>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted-foreground">Sort</span>
          {[
            ["cited", "Cited first"],
            ["relevance", "Relevance"],
            ["source", "Source"],
            ["path", "Path"]
          ].map(([value, label]) => (
            <Button
              key={value}
              type="button"
              size="sm"
              variant={sortMode === value ? "default" : "outline"}
              onClick={() => setSortMode(value as EvidenceListSort)}
            >
              {label}
            </Button>
          ))}
        </div>
      </div>
      {filteredItems.length === 0 ? (
        <EmptyState title="No evidence in this list view" />
      ) : displayMode === "table" ? (
        <EvidenceTable
          citedIds={citedIds}
          evidenceById={evidenceById}
          items={filteredItems.slice(0, 50)}
          onEvidenceSelect={onEvidenceSelect}
          onTogglePin={togglePinned}
          pinnedItemIds={pinnedItemIds}
          response={response}
          segments={segments}
        />
      ) : (
        <div className="space-y-3">
          {groups.map((group) => (
            <details
              className="rounded-md border border-border bg-background/25 p-3"
              key={group.id}
              open={group.defaultOpen}
            >
              <summary className="cursor-pointer text-sm font-semibold">
                {group.title} <span className="text-muted-foreground">({group.items.length})</span>
              </summary>
              <p className="mt-1 text-xs text-muted-foreground">{group.description}</p>
              <div className="mt-3 space-y-3">
                {group.items.slice(0, 50).map((item) => (
                  <EvidenceResultRow
                    citedIds={citedIds}
                    evidenceById={evidenceById}
                    expanded={expandedItemId === item.id || item.evidenceIds.includes(selectedEvidenceId ?? "")}
                    item={item}
                    key={item.id}
                    listReason={evidenceListReason(item, citedIds, response)}
                    onEvidenceSelect={onEvidenceSelect}
                    onToggleExpand={() => setExpandedItemId((current) => (current === item.id ? null : item.id))}
                    onTogglePin={() => togglePinned(item.id)}
                    pinned={pinnedItemIds.has(item.id)}
                    selected={item.evidenceIds.includes(selectedEvidenceId ?? "")}
                    segments={segments}
                  />
                ))}
              </div>
            </details>
          ))}
        </div>
      )}
    </div>
  );
}

function EvidenceResultRow({
  citedIds,
  evidenceById,
  expanded,
  item,
  listReason,
  onEvidenceSelect,
  onToggleExpand,
  onTogglePin,
  pinned,
  selected,
  segments
}: {
  item: SearchResultItem;
  evidenceById: Map<string, number>;
  citedIds: Set<string>;
  segments: ReturnType<typeof answerSegments>;
  listReason: string;
  pinned: boolean;
  selected: boolean;
  expanded: boolean;
  onEvidenceSelect: (evidenceId: string) => void;
  onToggleExpand: () => void;
  onTogglePin: () => void;
}) {
  const relevance = relevancePercent(item.score, item.source);
  const cited = isResultItemCited(item, citedIds);
  const evidenceNumbers = item.evidenceIds
    .map((evidenceId) => evidenceById.get(evidenceId))
    .filter((value): value is number => typeof value === "number");
  const usedByClaims = claimIndexesForEvidence(item.evidenceIds, segments);
  const primaryEvidenceId = item.evidenceIds.find((evidenceId) => evidenceById.has(evidenceId));
  const selectPrimaryEvidence = () => {
    if (primaryEvidenceId) onEvidenceSelect(primaryEvidenceId);
    onToggleExpand();
  };
  return (
    <div
      className={`rounded-md border bg-secondary/20 p-3 transition ${
        selected ? "border-[hsl(var(--signal)/0.75)] ring-1 ring-[hsl(var(--signal)/0.45)]" : "border-border"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button className="text-left font-medium hover:text-primary" onClick={selectPrimaryEvidence} type="button">
          {item.label}
        </button>
        <div className="flex flex-wrap gap-1.5">
          {evidenceNumbers.length ? (
            <Badge variant="secondary">[{evidenceNumbers.join("][")}]</Badge>
          ) : null}
          <Badge variant="secondary">{sourceLabel(item.source)}</Badge>
          <Badge variant={cited ? "success" : "muted"}>{cited ? "cited" : "retrieved, not cited"}</Badge>
        </div>
      </div>
      <div className="mt-1 font-mono text-xs text-muted-foreground">
        {item.sourcePath ?? "unknown"}
        {item.lineStart ? `:${item.lineStart}-${item.lineEnd ?? item.lineStart}` : ""}
      </div>
      {item.displaySnippet ? <p className="mt-2 text-sm leading-6 text-muted-foreground">{item.displaySnippet}</p> : null}
      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        {usedByClaims.length ? (
          <Badge variant="success">used by {usedByClaims.map((index) => `Claim ${index}`).join(", ")}</Badge>
        ) : (
          <Badge variant="muted">not used in answer</Badge>
        )}
        {pinned ? <Badge variant="secondary">pinned</Badge> : null}
        <span>{retrievalReason(item)}</span>
      </div>
      <p className="mt-2 text-xs leading-5 text-muted-foreground">{listReason}</p>
      <div className="mt-3 space-y-1">
        <div className="flex justify-between text-xs text-muted-foreground">
          <span>{item.evidenceIds.length} evidence refs</span>
          <span>{retrievalScoreLabel(item)}</span>
        </div>
        <div className="h-1.5 rounded-full bg-secondary">
          <div className="h-full rounded-full bg-[hsl(var(--signal))]" style={{ width: `${relevance}%` }} />
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button type="button" size="sm" variant="outline" onClick={onToggleExpand}>
          {expanded ? "Hide details" : "Details"}
        </Button>
        {primaryEvidenceId ? (
          <Button type="button" size="sm" variant="outline" onClick={() => onEvidenceSelect(primaryEvidenceId)}>
            Select evidence
          </Button>
        ) : null}
        <Button type="button" size="sm" variant="outline" onClick={onTogglePin}>
          {pinned ? "Unpin" : "Pin"}
        </Button>
      </div>
      {expanded ? (
        <div className="mt-3 rounded-md border border-border bg-background/35 p-3 text-xs leading-5 text-muted-foreground">
          <div>
            <span className="font-semibold text-foreground">Why retrieved:</span> {item.rankReason}
          </div>
          {item.headingPath.length ? (
            <div className="mt-1">
              <span className="font-semibold text-foreground">Heading:</span> {item.headingPath.join(" / ")}
            </div>
          ) : null}
          {item.relatedMatches.length ? (
            <div className="mt-2">
              <div className="font-semibold text-foreground">Related matches</div>
              <div className="mt-1 space-y-1">
                {item.relatedMatches.slice(0, 3).map((match) => (
                  <div key={match.id}>
                    {sourceLabel(match.source)} · {match.sourcePath ?? match.label}
                    {match.lineStart ? `:${match.lineStart}-${match.lineEnd ?? match.lineStart}` : ""}
                  </div>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function EvidenceTable({
  citedIds,
  evidenceById,
  items,
  onEvidenceSelect,
  onTogglePin,
  pinnedItemIds,
  response,
  segments
}: {
  items: SearchResultItem[];
  evidenceById: Map<string, number>;
  citedIds: Set<string>;
  segments: ReturnType<typeof answerSegments>;
  pinnedItemIds: Set<string>;
  response: InvestigateSearchResponse;
  onEvidenceSelect: (evidenceId: string) => void;
  onTogglePin: (itemId: string) => void;
}) {
  return (
    <div className="overflow-hidden rounded-md border border-border">
      <div className="max-h-[640px] overflow-auto">
        <table className="w-full min-w-[880px] border-collapse text-left text-sm">
          <thead className="sticky top-0 z-10 bg-card text-xs uppercase tracking-wide text-muted-foreground">
            <tr>
              <th className="border-b border-border px-3 py-2">Ref</th>
              <th className="border-b border-border px-3 py-2">Source</th>
              <th className="border-b border-border px-3 py-2">Use</th>
              <th className="border-b border-border px-3 py-2">Relevance</th>
              <th className="border-b border-border px-3 py-2">Path</th>
              <th className="border-b border-border px-3 py-2">Why</th>
              <th className="border-b border-border px-3 py-2">Actions</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => {
              const evidenceNumbers = item.evidenceIds
                .map((evidenceId) => evidenceById.get(evidenceId))
                .filter((value): value is number => typeof value === "number");
              const cited = isResultItemCited(item, citedIds);
              const usedByClaims = claimIndexesForEvidence(item.evidenceIds, segments);
              const primaryEvidenceId = item.evidenceIds.find((evidenceId) => evidenceById.has(evidenceId));
              const relevance = relevancePercent(item.score, item.source);
              return (
                <tr className="border-b border-border/70 align-top last:border-0" key={item.id}>
                  <td className="px-3 py-2 text-xs">{evidenceNumbers.length ? `[${evidenceNumbers.join("][")}]` : "-"}</td>
                  <td className="px-3 py-2">
                    <Badge variant="secondary">{sourceLabel(item.source)}</Badge>
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-col gap-1">
                      <Badge variant={cited ? "success" : "muted"}>{cited ? "cited" : "not cited"}</Badge>
                      {usedByClaims.length ? (
                        <span className="text-xs text-muted-foreground">
                          {usedByClaims.map((index) => `Claim ${index}`).join(", ")}
                        </span>
                      ) : null}
                    </div>
                  </td>
                  <td className="px-3 py-2">
                    <div className="min-w-24 space-y-1">
                      <div className="text-xs text-muted-foreground">{Math.round(relevance)}%</div>
                      <div className="h-1.5 rounded-full bg-secondary">
                        <div className="h-full rounded-full bg-[hsl(var(--signal))]" style={{ width: `${relevance}%` }} />
                      </div>
                    </div>
                  </td>
                  <td className="max-w-[260px] px-3 py-2 font-mono text-xs text-muted-foreground">
                    {item.sourcePath ?? item.label}
                    {item.lineStart ? `:${item.lineStart}-${item.lineEnd ?? item.lineStart}` : ""}
                  </td>
                  <td className="max-w-[280px] px-3 py-2 text-xs leading-5 text-muted-foreground">
                    {evidenceListReason(item, citedIds, response)}
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-2">
                      {primaryEvidenceId ? (
                        <Button type="button" size="sm" variant="outline" onClick={() => onEvidenceSelect(primaryEvidenceId)}>
                          Select
                        </Button>
                      ) : null}
                      <Button type="button" size="sm" variant="outline" onClick={() => onTogglePin(item.id)}>
                        {pinnedItemIds.has(item.id) ? "Unpin" : "Pin"}
                      </Button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function claimIndexesForEvidence(evidenceIds: string[], segments: ReturnType<typeof answerSegments>) {
  const evidenceSet = new Set(evidenceIds);
  return segments
    .map((segment, index) => (segment.evidence_ids.some((evidenceId) => evidenceSet.has(evidenceId)) ? index + 1 : null))
    .filter((value): value is number => value !== null);
}

function retrievalReason(item: SearchResultItem) {
  if (item.source === "exact") return "exact lexical match";
  if (item.source === "semantic") return "semantic similarity";
  if (item.source === "graph") return "overview graph match";
  if (item.source === "graphrag") return "GraphRAG relationship path";
  return item.rankReason;
}

function retrievalScoreLabel(item: SearchResultItem) {
  return item.scoreLabel.startsWith("#") ? `retrieval rank ${item.scoreLabel}` : item.scoreLabel;
}

function AnswerResults({
  onEvidenceSelect,
  response,
  selectedEvidenceId
}: {
  response: InvestigateSearchResponse;
  selectedEvidenceId: string | null;
  onEvidenceSelect: (evidenceId: string) => void;
}) {
  const [hoveredEvidenceId, setHoveredEvidenceId] = useState<string | null>(null);
  const evidenceById = useMemo(() => evidenceNumbering(response.evidence), [response.evidence]);
  const segments = useMemo(() => answerSegments(response), [response]);
  const citedIds = useMemo(
    () => new Set(segments.flatMap((segment) => segment.evidence_ids).filter((id) => evidenceById.has(id))),
    [evidenceById, segments]
  );
  const citedEvidence = useMemo(
    () => response.evidence.filter((item) => item.evidence_id && citedIds.has(item.evidence_id)),
    [citedIds, response.evidence]
  );
  const activeEvidenceId = hoveredEvidenceId ?? selectedEvidenceId;
  const selectCitation = (evidenceId: string) => {
    onEvidenceSelect(evidenceId);
    document.getElementById(evidenceCardId(evidenceId))?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
      <Card className="hg-panel">
        <CardHeader>
          <CardTitle>Answer</CardTitle>
          <p className="text-sm text-muted-foreground">
            Type {response.query_type.replaceAll("_", " ")} · confidence {response.confidence ?? "low"}
          </p>
        </CardHeader>
        <CardContent className="space-y-4">
          <SourceCoverageStrip citedIds={citedIds} response={response} />
          {citedEvidence.length ? (
            <div className="flex flex-wrap gap-2">
              {citedEvidence.slice(0, 8).map((item) => (
                <button
                  key={item.evidence_id}
                  className="rounded-md border border-border bg-secondary/30 px-2.5 py-1 text-left text-xs text-muted-foreground transition hover:border-primary/70 hover:text-foreground"
                  onClick={() => item.evidence_id && selectCitation(item.evidence_id)}
                  type="button"
                >
                  [{item.evidence_id ? evidenceById.get(item.evidence_id) : ""}] {item.path ?? item.label}
                </button>
              ))}
            </div>
          ) : null}
          <div className="space-y-3 text-sm leading-7 text-foreground">
            {segments.map((segment, index) => (
              <p
                key={`${segment.text}:${index}`}
                className={`rounded-md border px-3 py-2 transition ${
                  activeEvidenceId && segment.evidence_ids.includes(activeEvidenceId)
                    ? "border-[hsl(var(--signal)/0.55)] bg-[hsl(var(--signal)/0.08)]"
                    : "border-transparent"
                }`}
                onMouseEnter={() => setHoveredEvidenceId(segment.evidence_ids.find((id) => evidenceById.has(id)) ?? null)}
                onMouseLeave={() => setHoveredEvidenceId(null)}
              >
                {segment.text}
                <CitationButtons evidenceIds={sortEvidenceIds(segment.evidence_ids, evidenceById)} evidenceById={evidenceById} onSelect={selectCitation} />
              </p>
            ))}
          </div>
          {response.query_type === "operation_flow" && response.graph_paths.length ? <RelationshipPaths paths={response.graph_paths} /> : null}
        </CardContent>
      </Card>
      <Card className="hg-panel max-h-[720px] overflow-hidden">
        <CardHeader>
          <CardTitle>Sources</CardTitle>
        </CardHeader>
        <CardContent className="max-h-[620px] space-y-2 overflow-auto">
          {response.evidence.map((item) => (
            <SourceCard
              active={Boolean(item.evidence_id && item.evidence_id === activeEvidenceId)}
              cited={Boolean(item.evidence_id && citedIds.has(item.evidence_id))}
              evidenceById={evidenceById}
              item={item}
              key={`${item.source}:${item.label}:${item.evidence_id ?? ""}`}
              onHover={setHoveredEvidenceId}
              onSelect={selectCitation}
            />
          ))}
        </CardContent>
      </Card>
    </div>
  );
}

function SourceCard({
  active,
  cited,
  evidenceById,
  item,
  onHover,
  onSelect
}: {
  active: boolean;
  cited: boolean;
  evidenceById: Map<string, number>;
  item: InvestigateSearchResponse["evidence"][number];
  onHover: (evidenceId: string | null) => void;
  onSelect: (evidenceId: string) => void;
}) {
  const evidenceNumber = item.evidence_id ? evidenceById.get(item.evidence_id) : null;
  const relevance = relevancePercent(item.score, item.source);
  return (
    <button
      className={`block w-full rounded-md border bg-secondary/20 p-3 text-left transition ${
        active ? "border-[hsl(var(--signal)/0.75)] ring-1 ring-[hsl(var(--signal)/0.45)]" : "border-border"
      } ${cited ? "" : "opacity-60 hover:opacity-90"}`}
      id={item.evidence_id ? evidenceCardId(item.evidence_id) : undefined}
      onClick={() => item.evidence_id && onSelect(item.evidence_id)}
      onMouseEnter={() => onHover(item.evidence_id ?? null)}
      onMouseLeave={() => onHover(null)}
      type="button"
    >
      <div className="flex flex-wrap items-center gap-2">
        {evidenceNumber ? <Badge variant="secondary">[{evidenceNumber}]</Badge> : null}
        <Badge variant="secondary">{sourceLabel(item.source)}</Badge>
        <Badge variant={cited ? "success" : "muted"}>{cited ? "cited" : "retrieved, not cited"}</Badge>
      </div>
      <div className="mt-2 font-mono text-xs text-muted-foreground">
        {item.path ?? item.label}
        {item.line_start ? `:${item.line_start}-${item.line_end ?? item.line_start}` : ""}
      </div>
      {item.preview ? <p className="mt-2 text-sm leading-5">{item.preview}</p> : null}
      <div className="mt-3 space-y-1">
        <div className="flex justify-between text-xs text-muted-foreground">
          <span>relevance</span>
          <span>{Math.round(relevance)}%</span>
        </div>
        <div className="h-1.5 rounded-full bg-secondary">
          <div className="h-full rounded-full bg-[hsl(var(--signal))]" style={{ width: `${relevance}%` }} />
        </div>
      </div>
    </button>
  );
}

function SourceCoverageStrip({
  citedIds,
  response
}: {
  citedIds: Set<string>;
  response: InvestigateSearchResponse;
}) {
  const exactEvidence = response.evidence.filter((item) => item.source === "exact" && item.evidence_id);
  const exactCited = exactEvidence.filter((item) => item.evidence_id && citedIds.has(item.evidence_id));
  if (response.query_type !== "definition" || exactEvidence.length === 0) return null;
  return (
    <div className="rounded-md border border-border bg-secondary/20 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-sm font-semibold">Source coverage</div>
          <p className="text-xs text-muted-foreground">
            Cited {exactCited.length}/{exactEvidence.length} exact definition sources.
          </p>
        </div>
        <Badge variant={exactCited.length === exactEvidence.length ? "success" : "secondary"}>
          {exactCited.length === exactEvidence.length ? "complete" : "partial"}
        </Badge>
      </div>
      <div className="mt-2 h-1.5 rounded-full bg-secondary">
        <div
          className="h-full rounded-full bg-[hsl(var(--signal))]"
          style={{ width: `${Math.max(4, (exactCited.length / Math.max(1, exactEvidence.length)) * 100)}%` }}
        />
      </div>
    </div>
  );
}

function DiagnosticsResults({ response }: { response: InvestigateSearchResponse }) {
  const timeline = buildDiagnosticsTimeline(response);
  const matrix = buildRetrieverMatrix(response);
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
      <div className="space-y-4">
        <DiagnosticsTimeline steps={timeline} />
        <RetrieverContributionMatrix rows={matrix} />
      </div>
      <div className="space-y-4">
        <AnswerAuditCard response={response} />
        <GraphPathQualityCard response={response} />
        <RawDiagnosticsDisclosure response={response} />
      </div>
    </div>
  );
}

function DiagnosticsTimeline({ steps }: { steps: ReturnType<typeof buildDiagnosticsTimeline> }) {
  return (
    <Card className="hg-panel">
      <CardHeader>
        <CardTitle>Pipeline timeline</CardTitle>
        <p className="text-sm text-muted-foreground">Classification, retrieval, synthesis, and citation checks for this run.</p>
      </CardHeader>
      <CardContent className="space-y-2">
        {steps.map((step, index) => (
          <div className="grid grid-cols-[auto_minmax(0,1fr)] gap-3 rounded-md border border-border bg-secondary/20 p-3" key={step.id}>
            <div className="flex flex-col items-center">
              <StatusDot status={step.status} />
              {index < steps.length - 1 ? <div className="mt-2 h-full min-h-6 w-px bg-border" /> : null}
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="text-sm font-semibold">{step.title}</div>
                <StatusBadge status={step.status} />
              </div>
              <p className="mt-1 text-sm text-muted-foreground">{step.detail}</p>
              {step.meta ? <p className="mt-1 text-xs text-muted-foreground">{step.meta}</p> : null}
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function RetrieverContributionMatrix({ rows }: { rows: ReturnType<typeof buildRetrieverMatrix> }) {
  return (
    <Card className="hg-panel">
      <CardHeader>
        <CardTitle>Retriever contribution</CardTitle>
        <p className="text-sm text-muted-foreground">What each retriever was asked to do, what ran, and what made it into citations.</p>
      </CardHeader>
      <CardContent>
        <div className="overflow-hidden rounded-md border border-border">
          <table className="w-full min-w-[720px] border-collapse text-left text-sm">
            <thead className="bg-card text-xs uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="border-b border-border px-3 py-2">Retriever</th>
                <th className="border-b border-border px-3 py-2">Plan</th>
                <th className="border-b border-border px-3 py-2">Hits</th>
                <th className="border-b border-border px-3 py-2">Unique</th>
                <th className="border-b border-border px-3 py-2">Cited</th>
                <th className="border-b border-border px-3 py-2">Notes</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr className="border-b border-border/70 last:border-0" key={row.retriever}>
                  <td className="px-3 py-2 font-medium">{sourceLabel(row.retriever)}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-1.5">
                      {row.planned ? <Badge variant="secondary">planned</Badge> : <Badge variant="muted">not planned</Badge>}
                      {row.executed ? <Badge variant="success">executed</Badge> : null}
                    </div>
                  </td>
                  <td className="px-3 py-2">{row.hits}</td>
                  <td className="px-3 py-2">{row.uniqueEvidence}</td>
                  <td className="px-3 py-2">{row.cited}</td>
                  <td className="px-3 py-2 text-xs text-muted-foreground">
                    {row.error ?? row.skippedReason ?? "No issues recorded"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

function AnswerAuditCard({ response }: { response: InvestigateSearchResponse }) {
  const audit = answerAudit(response);
  const coverage = audit.coverageAfter;
  return (
    <Card className="hg-panel">
      <CardHeader>
        <div className="flex items-center justify-between gap-2">
          <CardTitle>Answer audit</CardTitle>
          <StatusBadge status={audit.status} />
        </div>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <DiagnosticFact label="LLM used" value={audit.llmUsed ? "yes" : "no"} />
        <DiagnosticFact label="Structured output" value={audit.structuredOutput ? "yes" : "no"} />
        <DiagnosticFact label="Citation repair" value={audit.citationRepairUsed ? "applied" : "not needed"} />
        <DiagnosticFact label="Citation order" value={audit.citationOrderNormalized ? "normalized" : "unchanged"} />
        {audit.fallbackReason ? <DiagnosticFact label="Fallback" value={audit.fallbackReason} /> : null}
        {coverage ? (
          <div className="rounded-md border border-border bg-secondary/20 p-3">
            <div className="flex justify-between gap-3 text-xs text-muted-foreground">
              <span>Citation coverage</span>
              <span>{coverage.cited}/{Math.max(coverage.required, coverage.cited)} cited</span>
            </div>
            <div className="mt-2 h-1.5 rounded-full bg-secondary">
              <div
                className="h-full rounded-full bg-[hsl(var(--signal))]"
                style={{ width: `${Math.max(4, (coverage.cited / Math.max(1, coverage.required || coverage.cited)) * 100)}%` }}
              />
            </div>
            <p className="mt-2 text-xs text-muted-foreground">{coverage.requiredReason.replaceAll("_", " ")}</p>
          </div>
        ) : null}
        {audit.invalidEvidenceRefs.length ? (
          <div className="rounded-md border border-[hsl(var(--destructive)/0.35)] bg-[hsl(var(--destructive)/0.08)] p-3 text-xs text-[hsl(var(--destructive))]">
            Invalid citation refs: {audit.invalidEvidenceRefs.join(", ")}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function GraphPathQualityCard({ response }: { response: InvestigateSearchResponse }) {
  const quality = graphPathQuality(response);
  const maxEdgeCount = Math.max(1, ...quality.edgeTypeCounts.map((item) => item.count));
  return (
    <Card className="hg-panel">
      <CardHeader>
        <div className="flex items-center justify-between gap-2">
          <CardTitle>GraphRAG path quality</CardTitle>
          <StatusBadge status={quality.status} />
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid grid-cols-3 gap-2 text-center text-sm">
          <MetricTile label="meaningful" value={quality.meaningfulPaths} />
          <MetricTile label="structural-only" value={quality.structuralOnlyPaths} />
          <MetricTile label="empty" value={quality.emptyPaths} />
        </div>
        {quality.totalPaths === 0 ? (
          <p className="text-xs text-muted-foreground">GraphRAG did not return relationship paths for this query.</p>
        ) : null}
        {quality.edgeTypeCounts.length ? (
          <div className="space-y-2">
            {quality.edgeTypeCounts.slice(0, 6).map((item) => (
              <div key={item.type}>
                <div className="mb-1 flex justify-between text-xs text-muted-foreground">
                  <span>{item.type}</span>
                  <span>{item.count}</span>
                </div>
                <div className="h-1.5 rounded-full bg-secondary">
                  <div className="h-full rounded-full bg-primary" style={{ width: `${Math.max(5, (item.count / maxEdgeCount) * 100)}%` }} />
                </div>
              </div>
            ))}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function RawDiagnosticsDisclosure({ response }: { response: InvestigateSearchResponse }) {
  return (
    <Card className="hg-panel">
      <CardContent className="p-4">
        <details>
          <summary className="cursor-pointer text-sm font-semibold">Raw event payload</summary>
          <pre className="hg-code mt-3 max-h-[420px] max-w-full overflow-auto whitespace-pre-wrap break-words rounded-md p-3 text-xs [overflow-wrap:anywhere]">
            {JSON.stringify(response.observability, null, 2)}
          </pre>
        </details>
      </CardContent>
    </Card>
  );
}

function StatusBadge({ status }: { status: DiagnosticsStatus }) {
  const variant = status === "success" ? "success" : status === "danger" ? "danger" : status === "warning" ? "warning" : "muted";
  return <Badge variant={variant}>{status}</Badge>;
}

function StatusDot({ status }: { status: DiagnosticsStatus }) {
  const color =
    status === "success"
      ? "bg-[hsl(var(--signal))]"
      : status === "danger"
        ? "bg-[hsl(var(--destructive))]"
        : status === "warning"
          ? "bg-[hsl(var(--warning))]"
          : "bg-muted-foreground";
  return <span className={`mt-1 size-2.5 rounded-full ${color}`} />;
}

function DiagnosticFact({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-border/60 pb-2 last:border-0 last:pb-0">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-right font-medium">{value}</span>
    </div>
  );
}

function MetricTile({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-md border border-border bg-secondary/20 p-2">
      <div className="text-base font-semibold">{value}</div>
      <div className="text-[11px] uppercase tracking-wide text-muted-foreground">{label}</div>
    </div>
  );
}

function RetrievalSummaryCard({ response }: { response: InvestigateSearchResponse }) {
  const hitCounts = recordValue(response.observability.hit_counts);
  const overlap = recordValue(response.observability.semantic_graphrag_overlap);
  const executedRetrievers = arrayValue(response.observability.executed_retrievers);
  const plannedRetrievers = arrayValue(response.observability.planned_retrievers);
  const maxHits = Math.max(1, ...Object.values(hitCounts).map((value) => numberValue(value)));
  return (
    <Card className="hg-panel">
      <CardHeader>
        <CardTitle>Retrieval summary</CardTitle>
        <p className="text-sm text-muted-foreground">
          {response.query_type.replaceAll("_", " ")} · {response.evidence_ids.length} unique evidence refs
        </p>
      </CardHeader>
      <CardContent className="space-y-3">
        {executedRetrievers.length ? (
          <div className="rounded-md border border-border bg-secondary/20 p-2 text-xs leading-5 text-muted-foreground">
            Executed {executedRetrievers.map(sourceLabel).join(" + ")}
            {plannedRetrievers.length && plannedRetrievers.join("|") !== executedRetrievers.join("|")
              ? ` · planned ${plannedRetrievers.map(sourceLabel).join(" + ")}`
              : ""}
          </div>
        ) : null}
        {Object.entries(hitCounts).map(([key, rawValue]) => {
          const value = numberValue(rawValue);
          return (
            <div key={key}>
              <div className="mb-1 flex justify-between text-xs text-muted-foreground">
                <span>{key}</span>
                <span>{value}</span>
              </div>
              <div className="h-1.5 rounded-full bg-secondary">
                <div className="h-full rounded-full bg-primary" style={{ width: `${Math.max(4, (value / maxHits) * 100)}%` }} />
              </div>
            </div>
          );
        })}
        {"new_from_graphrag" in overlap ? (
          <p className="text-xs leading-5 text-muted-foreground">
            GraphRAG added {numberValue(overlap.new_from_graphrag)} evidence refs beyond semantic overlap.
          </p>
        ) : null}
        <GraphPathDiagnostics observability={response.observability} />
      </CardContent>
    </Card>
  );
}

function GraphPathDiagnostics({ observability }: { observability: Record<string, unknown> }) {
  const diagnostics = recordValue(observability.graphrag_path_diagnostics);
  const total = numberValue(diagnostics.total_paths);
  if (!total) return null;
  return (
    <div className="rounded-md border border-border bg-secondary/20 p-2 text-xs leading-5 text-muted-foreground">
      Graph paths: {numberValue(diagnostics.meaningful_paths)} meaningful · {numberValue(diagnostics.structural_only_paths)} structural-only
    </div>
  );
}

function CitationButtons({
  evidenceById,
  evidenceIds,
  onSelect
}: {
  evidenceById: Map<string, number>;
  evidenceIds: string[];
  onSelect: (evidenceId: string) => void;
}) {
  const ids = evidenceIds.filter((id) => evidenceById.has(id));
  if (ids.length === 0) return null;
  return (
    <span className="ml-1 inline-flex flex-wrap gap-1 align-baseline">
      {ids.map((id) => (
        <button
          key={id}
          className="rounded-sm border border-[hsl(var(--signal)/0.45)] bg-[hsl(var(--signal)/0.10)] px-1.5 py-0.5 text-[11px] leading-none text-[hsl(var(--signal))] hover:bg-[hsl(var(--signal)/0.16)]"
          onClick={() => onSelect(id)}
          type="button"
        >
          [{evidenceById.get(id)}]
        </button>
      ))}
    </span>
  );
}

function RelationshipPaths({ paths }: { paths: InvestigateSearchResponse["graph_paths"] }) {
  const visiblePaths = meaningfulRelationshipPaths(paths);
  return (
    <div className="rounded-md border border-border bg-secondary/20 p-3">
      <div className="text-sm font-semibold">Relationship paths</div>
      <div className="mt-3 space-y-3">
        {visiblePaths.slice(0, 3).map((path) => (
          <div key={path.id} className="rounded-md border border-border/80 bg-background/30 p-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {relationshipPathSteps(path).map((step, index) =>
                step.kind === "node" ? (
                  <span className="rounded border border-border bg-secondary/40 px-2 py-1 text-[11px] text-foreground" key={`${path.id}:node:${step.id}:${index}`}>
                    {step.label}
                  </span>
                ) : (
                  <span className="rounded-full border border-[hsl(var(--signal)/0.45)] bg-[hsl(var(--signal)/0.08)] px-2 py-0.5 text-[10px] uppercase tracking-wide text-[hsl(var(--signal))]" key={`${path.id}:edge:${step.id}:${index}`}>
                    {step.label}
                  </span>
                )
              )}
            </div>
            <div className="mt-2 text-xs leading-5 text-muted-foreground">{path.explanation}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function answerSegments(response: InvestigateSearchResponse) {
  if (response.answer_segments.length > 0) {
    return response.answer_segments;
  }
  if (response.claims.length > 0) {
    return response.claims.map((claim) => ({ text: claim.text, evidence_ids: claim.evidence_ids }));
  }
  return response.answer ? [{ text: response.answer, evidence_ids: response.evidence.map((item) => item.evidence_id).filter((id): id is string => Boolean(id)).slice(0, 3) }] : [];
}

function sortEvidenceIds(evidenceIds: string[], evidenceById: Map<string, number>) {
  return [...evidenceIds].sort((a, b) => (evidenceById.get(a) ?? Number.MAX_SAFE_INTEGER) - (evidenceById.get(b) ?? Number.MAX_SAFE_INTEGER));
}

function evidenceNumbering(evidence: InvestigateSearchResponse["evidence"]) {
  const map = new Map<string, number>();
  for (const item of evidence) {
    if (!item.evidence_id || map.has(item.evidence_id)) continue;
    map.set(item.evidence_id, map.size + 1);
  }
  return map;
}

function evidenceCardId(evidenceId: string) {
  return `investigate-evidence-${evidenceId}`;
}

function relationshipPathSteps(path: InvestigateSearchResponse["graph_paths"][number]) {
  const steps: Array<{ kind: "node" | "edge"; id: string; label: string }> = [];
  const nodes = path.nodes.slice(0, 6);
  for (let index = 0; index < nodes.length; index += 1) {
    const node = nodes[index];
    steps.push({ kind: "node", id: node.id, label: node.label });
    const edge = path.edges[index];
    if (edge && index < nodes.length - 1) {
      steps.push({ kind: "edge", id: edge.id, label: edge.type.replaceAll("_", " ") });
    } else if (index < nodes.length - 1) {
      steps.push({ kind: "edge", id: `${path.id}:edge:${index}`, label: "links to" });
    }
  }
  return steps;
}

const MEANINGFUL_RELATIONSHIP_EDGE_TYPES = new Set([
  "ACTIVATES",
  "IMPLEMENTS",
  "SPAWNS",
  "READS_STATE",
  "WRITES_STATE",
  "LAUNCHES",
  "INJECTS_CONTEXT",
  "REGISTERS",
  "USES_PROMPT_TEMPLATE"
]);

function meaningfulRelationshipPaths(paths: InvestigateSearchResponse["graph_paths"]) {
  const meaningful = paths.filter((path) => path.edges.some((edge) => MEANINGFUL_RELATIONSHIP_EDGE_TYPES.has(edge.type)));
  return meaningful.length ? meaningful : paths;
}

function recordValue(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function numberValue(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

function arrayValue(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)) : [];
}

function relevancePercent(score: number | null | undefined, source: string) {
  if (typeof score !== "number" || !Number.isFinite(score)) {
    return source === "graphrag" ? 72 : source === "graph" ? 46 : 50;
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
