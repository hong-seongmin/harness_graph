"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Boxes, Lock, Network, Play, RefreshCw, Search, X } from "lucide-react";

import { AnalystBrief } from "@/components/domain/AnalystBrief";
import { EntityMapTable } from "@/components/domain/EntityMapTable";
import { FileMapTable } from "@/components/domain/FileMapTable";
import { PageHeader } from "@/components/domain/PageHeader";
import { RunEventStream } from "@/components/domain/RunEventStream";
import { RunStatusBadge } from "@/components/domain/RunStatusBadge";
import { EmptyState, ErrorState, LoadingPanel } from "@/components/domain/States";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  apiClient,
  type AnalysisRun,
  type AnalysisRunSummary,
  type EntityMapEntry,
  type OperationProjectionOperation,
  type RepoReadiness
} from "@/lib/api";
import { artifactRef, normalizeEntityIndex, normalizeFileIndex } from "@/lib/artifacts";
import { formatDateTime } from "@/lib/utils";

const OperationWorkspace = dynamic(
  () =>
    import("@/components/domain/OperationWorkspace").then((module) => module.OperationWorkspace),
  {
    ssr: false,
    loading: () => <LoadingPanel rows={4} />
  }
);

export default function RepoDetailPage() {
  const params = useParams<{ repoId: string }>();
  const repoId = decodeURIComponent(params.repoId);
  const queryClient = useQueryClient();
  const [runEventsOpen, setRunEventsOpen] = useState(false);
  const [openSections, setOpenSections] = useState<Record<string, boolean>>({});
  const sectionOpen = (section: string) => Boolean(openSections[section]);
  const setSectionOpen = (section: string, open: boolean) =>
    setOpenSections((current) => ({ ...current, [section]: open }));

  const repoQuery = useQuery({
    queryKey: ["repo", repoId],
    queryFn: () => apiClient.getRepo(repoId)
  });
  const runSummariesQuery = useQuery({
    queryKey: ["run-summaries", repoId],
    queryFn: () => apiClient.listRunSummaries({ repo_id: repoId, limit: 100 }),
    refetchInterval: (query) =>
      (query.state.data ?? []).some((run) => run.status === "queued" || run.status === "running")
        ? 2000
        : false
  });
  const repoRuns = (runSummariesQuery.data ?? []).sort(
    (a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()
  );
  const latestRunSummary = repoRuns[0];
  const analysisRuns = repoRuns.filter((run) => run.kind === "analysis");
  const latestAnalysisRunSummary = analysisRuns[0];
  const activeRunSummary = analysisRuns.find((run) => isActiveRun(run.status));
  const latestSucceededRunSummary = analysisRuns.find((run) => run.status === "succeeded");
  const dataRunSummary =
    activeRunSummary && latestSucceededRunSummary
      ? latestSucceededRunSummary
      : (latestAnalysisRunSummary ?? latestRunSummary);
  const latestRunQuery = useQuery({
    queryKey: ["run", latestRunSummary?.run_id],
    queryFn: () => apiClient.getRun(latestRunSummary?.run_id as string),
    enabled: Boolean(latestRunSummary?.run_id)
  });
  const dataRunQuery = useQuery({
    queryKey: ["run", dataRunSummary?.run_id],
    queryFn: () => apiClient.getRun(dataRunSummary?.run_id as string),
    enabled: Boolean(dataRunSummary?.run_id && dataRunSummary.run_id !== latestRunSummary?.run_id)
  });
  const latestRun = latestRunQuery.data;
  const dataRun =
    dataRunSummary?.run_id === latestRunSummary?.run_id ? latestRun : dataRunQuery.data;
  const fileIndexArtifactId = artifactRef(dataRun, "file_index");
  const entityIndexArtifactId = artifactRef(dataRun, "entity_index");

  const fileIndexQuery = useQuery({
    queryKey: ["artifact", fileIndexArtifactId],
    queryFn: () => apiClient.readArtifact(fileIndexArtifactId as string),
    enabled: Boolean(fileIndexArtifactId && sectionOpen("artifacts"))
  });
  const entityIndexQuery = useQuery({
    queryKey: ["artifact", entityIndexArtifactId],
    queryFn: () => apiClient.readArtifact(entityIndexArtifactId as string),
    enabled: Boolean(entityIndexArtifactId && sectionOpen("artifacts"))
  });
  const analystBriefQuery = useQuery({
    queryKey: ["repo-analyst-brief", repoId],
    queryFn: () => apiClient.getRepoAnalystBrief(repoId),
    enabled: Boolean(repoQuery.data && sectionOpen("brief"))
  });
  const operationProjectionQuery = useQuery({
    queryKey: ["repo-operation-projection", repoId],
    queryFn: () => apiClient.getRepoOperationProjection(repoId),
    enabled: Boolean(repoQuery.data)
  });
  const readinessQuery = useQuery({
    queryKey: ["repo-readiness", repoId],
    queryFn: () => apiClient.getRepoReadiness(repoId),
    enabled: Boolean(repoQuery.data),
    refetchInterval: 30_000
  });
  const demoStatusQuery = useQuery({
    queryKey: ["demo-status"],
    queryFn: apiClient.getDemoStatus,
    staleTime: 30_000,
    refetchInterval: 30_000
  });

  const analyzeMutation = useMutation({
    mutationFn: () => apiClient.analyzeRepo(repoId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["run-summaries"] });
      void queryClient.invalidateQueries({ queryKey: ["repo-readiness", repoId] });
      void queryClient.invalidateQueries({ queryKey: ["repo-analyst-brief", repoId] });
      void queryClient.invalidateQueries({ queryKey: ["repo-operation-projection", repoId] });
    }
  });
  const qdrantMutation = useMutation({
    mutationFn: () => apiClient.indexQdrant(repoId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["repo-readiness", repoId] });
    }
  });
  const neo4jMutation = useMutation({
    mutationFn: () => apiClient.indexNeo4j(repoId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["repo-readiness", repoId] });
    }
  });

  const files = normalizeFileIndex(fileIndexQuery.data?.content);
  const entities = normalizeEntityIndex(entityIndexQuery.data?.content);
  const operationProjection = operationProjectionQuery.data;
  const operationCount = operationProjection?.operations.length ?? 0;
  const operationEvidenceCount = operationProjection
    ? uniqueOperationEvidenceCount(operationProjection.operations)
    : 0;
  const demoStatus = demoStatusQuery.data;
  const demoPolicyKnown = demoStatusQuery.isSuccess;
  const readOnlyDemo = demoStatus?.read_only === true;
  const writeActionsAvailable = demoPolicyKnown && (!readOnlyDemo || Boolean(demoStatus?.unlocked));
  const runInProgress = Boolean(activeRunSummary);
  const canStartAnalysis =
    writeActionsAvailable &&
    !runInProgress &&
    !analyzeMutation.isPending &&
    !demoStatusQuery.isLoading;
  const writeLockedReason = !demoPolicyKnown
    ? "Checking demo access policy"
    : readOnlyDemo && !demoStatus?.unlocked
      ? "Unlock demo access to run live analysis"
      : null;
  const showingPreviousRunData = Boolean(
    activeRunSummary &&
    latestSucceededRunSummary &&
    activeRunSummary.run_id !== latestSucceededRunSummary.run_id
  );

  return (
    <div>
      <PageHeader
        eyebrow="Repo Dossier"
        title={repoQuery.data?.display_name ?? repoId}
        description={repoQuery.data?.local_path ?? "Loading repository metadata."}
        actions={
          <>
            <Button
              variant={canStartAnalysis ? "default" : "outline"}
              onClick={() => {
                if (canStartAnalysis) analyzeMutation.mutate();
              }}
              disabled={!canStartAnalysis}
              title={
                runInProgress
                  ? "An analysis run is already in progress."
                  : (writeLockedReason ?? undefined)
              }
            >
              {runInProgress ? (
                <RefreshCw className="size-4" />
              ) : writeActionsAvailable ? (
                <Play className="size-4" />
              ) : (
                <Lock className="size-4" />
              )}
              {runInProgress
                ? "Analysis running"
                : writeActionsAvailable
                  ? "Analyze"
                  : "Unlock to analyze"}
            </Button>
            <Button asChild variant="outline">
              <Link href={`/repos/${encodeURIComponent(repoId)}/graph`}>
                <Network className="size-4" />
                Graph
              </Link>
            </Button>
            <Button variant="outline" onClick={() => setRunEventsOpen(true)}>
              <Activity className="size-4" />
              Run events
            </Button>
            <Button asChild variant="outline">
              <Link href={`/search?repo=${encodeURIComponent(repoId)}`}>
                <Search className="size-4" />
                Search
              </Link>
            </Button>
          </>
        }
      />

      {repoQuery.isError ? <ErrorState message={repoQuery.error.message} /> : null}
      {analyzeMutation.isError ? (
        <div className="mb-4">
          <ErrorState message={analyzeMutation.error.message} />
        </div>
      ) : null}
      {qdrantMutation.isError ? (
        <div className="mb-4">
          <ErrorState message={qdrantMutation.error.message} />
        </div>
      ) : null}
      {neo4jMutation.isError ? (
        <div className="mb-4">
          <ErrorState message={neo4jMutation.error.message} />
        </div>
      ) : null}

      {showingPreviousRunData ? (
        <div className="mb-4 rounded-md border border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.10)] px-4 py-3 text-sm leading-6 text-[hsl(var(--warning))]">
          Re-analysis is in progress. This page is showing the latest completed analysis from{" "}
          {formatDateTime(
            latestSucceededRunSummary?.updated_at ?? dataRunSummary?.updated_at ?? ""
          )}{" "}
          until the running job finishes.
        </div>
      ) : null}
      {activeRunSummary && !latestSucceededRunSummary ? (
        <div className="mb-4 rounded-md border border-border bg-secondary/25 px-4 py-3 text-sm leading-6 text-muted-foreground">
          The first analysis run is still {activeRunSummary.status}. Evidence-backed maps will
          appear here when artifacts are created.
        </div>
      ) : null}

      <div className="mb-4 grid gap-3 md:grid-cols-4">
        <LatestRunCard
          latestRun={latestRunSummary}
          dataRun={dataRunSummary}
          showingPreviousRunData={showingPreviousRunData}
        />
        <SummaryCard
          icon={Network}
          label="Operations"
          value={operationProjectionQuery.isLoading ? "loading" : operationCount.toLocaleString()}
          detail={operationProjection ? "operation-projection graph" : "waiting for projection"}
        />
        <SummaryCard
          icon={Boxes}
          label="Evidence"
          value={
            operationProjectionQuery.isLoading ? "loading" : operationEvidenceCount.toLocaleString()
          }
          detail={operationProjection ? "unique operation evidence refs" : "waiting for evidence"}
        />
        <ReadinessCard
          readiness={readinessQuery.data}
          loading={readinessQuery.isLoading}
          onIndexQdrant={() => qdrantMutation.mutate()}
          onIndexNeo4j={() => neo4jMutation.mutate()}
          qdrantPending={qdrantMutation.isPending}
          neo4jPending={neo4jMutation.isPending}
          canWrite={writeActionsAvailable}
          writeLockedReason={writeLockedReason}
        />
      </div>

      <div className="mb-6">
        {operationProjectionQuery.isLoading ? <LoadingPanel rows={4} /> : null}
        {operationProjectionQuery.isError ? (
          <ErrorState message={operationProjectionQuery.error.message} />
        ) : null}
        {operationProjectionQuery.data ? (
          <OperationWorkspace repoId={repoId} operationProjection={operationProjectionQuery.data} />
        ) : null}
      </div>

      <div className="mt-6 space-y-3">
        <RepoDisclosure
          title="Analyst brief"
          open={sectionOpen("brief")}
          onToggle={(open) => setSectionOpen("brief", open)}
        >
          {analystBriefQuery.isLoading ? <LoadingPanel rows={3} /> : null}
          {analystBriefQuery.isError ? (
            <ErrorState message={analystBriefQuery.error.message} />
          ) : null}
          {analystBriefQuery.data ? <AnalystBrief brief={analystBriefQuery.data} /> : null}
        </RepoDisclosure>
        <RepoDisclosure
          title="Repository artifacts"
          open={sectionOpen("artifacts")}
          onToggle={(open) => setSectionOpen("artifacts", open)}
        >
          {fileIndexQuery.isLoading || entityIndexQuery.isLoading ? (
            <LoadingPanel rows={3} />
          ) : null}
          {fileIndexQuery.isError ? <ErrorState message={fileIndexQuery.error.message} /> : null}
          {entityIndexQuery.isError ? (
            <ErrorState message={entityIndexQuery.error.message} />
          ) : null}
          {!dataRun ? (
            <EmptyState
              title="No analysis run found"
              detail="Start an analysis run to create file-map, entity-map, and evolution artifacts."
            />
          ) : null}
          <HarnessDossier entities={entities} repoId={repoId} />
          <FileMapTable files={files} />
          <EntityMapTable entities={entities} />
        </RepoDisclosure>
        <RepoDisclosure
          title="Evolution and runs"
          open={sectionOpen("evolution")}
          onToggle={(open) => setSectionOpen("evolution", open)}
        >
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
            <Card className="hg-panel">
              <CardHeader>
                <CardTitle>Evolution timeline</CardTitle>
              </CardHeader>
              <CardContent>
                <Button asChild variant="outline">
                  <Link href={`/repos/${encodeURIComponent(repoId)}/timeline`}>Open timeline</Link>
                </Button>
              </CardContent>
            </Card>
            <RunsList runs={repoRuns} />
          </div>
        </RepoDisclosure>
      </div>

      {runEventsOpen ? (
        <RunEventsDrawer
          run={latestRun}
          repoRuns={repoRuns}
          onClose={() => setRunEventsOpen(false)}
        />
      ) : null}
    </div>
  );
}

function RepoDisclosure({
  title,
  open,
  onToggle,
  children
}: {
  title: string;
  open: boolean;
  onToggle: (open: boolean) => void;
  children: ReactNode;
}) {
  return (
    <details
      open={open}
      className="rounded-md border border-border bg-card/70"
      onToggle={(event) => onToggle(event.currentTarget.open)}
    >
      <summary className="cursor-pointer px-4 py-3 text-sm font-semibold">{title}</summary>
      <div className="space-y-4 border-t border-border p-4">{children}</div>
    </details>
  );
}

function ReadinessCard({
  readiness,
  loading,
  onIndexQdrant,
  onIndexNeo4j,
  qdrantPending,
  neo4jPending,
  canWrite,
  writeLockedReason
}: {
  readiness?: RepoReadiness;
  loading: boolean;
  onIndexQdrant: () => void;
  onIndexNeo4j: () => void;
  qdrantPending: boolean;
  neo4jPending: boolean;
  canWrite: boolean;
  writeLockedReason: string | null;
}) {
  const analysisSucceeded = readiness?.analysis.status === "succeeded";
  return (
    <Card className="hg-panel">
      <CardHeader className="pb-2">
        <CardTitle className="text-sm text-muted-foreground">Readiness</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {loading ? (
          <div className="text-sm text-muted-foreground">Checking repo readiness...</div>
        ) : null}
        {readiness ? (
          <>
            <div className="grid grid-cols-3 gap-2 text-xs">
              <ReadinessPill label="analysis" status={readiness.analysis.status} />
              <ReadinessPill label="qdrant" status={readiness.qdrant.status} />
              <ReadinessPill label="neo4j" status={readiness.neo4j.status} />
            </div>
            <div className="text-xs leading-5 text-muted-foreground">
              {readiness.search_modes.semantic.enabled
                ? `${readiness.qdrant.point_count.toLocaleString()} semantic chunks indexed.`
                : readinessMessage(readiness.search_modes.semantic.reason)}
              {!readiness.search_modes.graph.enabled ? (
                <span className="block">
                  {readinessMessage(readiness.search_modes.graph.reason)}
                </span>
              ) : null}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="outline"
                onClick={onIndexQdrant}
                disabled={qdrantPending || !analysisSucceeded || !canWrite}
              >
                Qdrant
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={onIndexNeo4j}
                disabled={neo4jPending || !analysisSucceeded || !canWrite}
              >
                Neo4j
              </Button>
            </div>
            {!canWrite && writeLockedReason ? (
              <div className="text-xs text-muted-foreground">{writeLockedReason}.</div>
            ) : null}
            {!analysisSucceeded ? (
              <div className="text-xs text-muted-foreground">
                Run analysis before building indexes.
              </div>
            ) : null}
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}

function ReadinessPill({ label, status }: { label: string; status: string }) {
  const ready = status === "ready" || status === "succeeded";
  return (
    <div className="rounded-md border border-border bg-secondary/25 px-2 py-1">
      <div className="text-[10px] uppercase text-muted-foreground">{label}</div>
      <Badge variant={ready ? "secondary" : "muted"}>{status}</Badge>
    </div>
  );
}

function readinessMessage(reason: string | null) {
  if (reason === "semantic_index_missing") return "Semantic index is not built yet.";
  if (reason === "graph_index_missing") return "Neo4j graph import is not built yet.";
  if (reason === "embedding_provider_unavailable") return "OpenAI embeddings are not configured.";
  if (reason === "qdrant_unavailable") return "Qdrant is unavailable.";
  if (reason === "neo4j_unavailable") return "Neo4j is unavailable.";
  if (reason === "repo_path_missing") return "Repository path is missing on this server.";
  return reason ?? "Ready.";
}

function RunsList({ runs }: { runs: Array<AnalysisRun | AnalysisRunSummary> }) {
  return (
    <Card className="hg-panel overflow-hidden">
      <CardHeader className="border-b border-border bg-secondary/20">
        <CardTitle>Runs</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {runs.length === 0 ? (
          <div className="text-sm text-muted-foreground">No runs for this repo.</div>
        ) : null}
        {runs.slice(0, 8).map((run) => (
          <div
            key={run.run_id}
            className="flex items-center justify-between gap-3 rounded-md border border-border bg-secondary/25 px-3 py-2"
          >
            <div className="min-w-0">
              <div className="truncate font-mono text-xs">{run.run_id}</div>
              <div className="mt-1 text-xs text-muted-foreground">
                {formatDateTime(run.updated_at)}
              </div>
            </div>
            <RunStatusBadge status={run.status} />
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function RunEventsDrawer({
  run,
  repoRuns,
  onClose
}: {
  run?: AnalysisRun;
  repoRuns: AnalysisRunSummary[];
  onClose: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 bg-black/45">
      <div className="absolute right-0 top-0 flex h-full w-full max-w-[520px] flex-col border-l border-border bg-background shadow-[0_24px_80px_rgba(0,0,0,0.45)]">
        <div className="flex items-center justify-between border-b border-border p-4">
          <div>
            <div className="text-xs font-semibold uppercase text-muted-foreground">
              Run event drawer
            </div>
            <h2 className="mt-1 text-lg font-semibold">Latest analysis activity</h2>
          </div>
          <Button variant="ghost" size="icon" aria-label="Close run events" onClick={onClose}>
            <X className="size-4" />
          </Button>
        </div>
        <div className="hg-scrollbar min-h-0 flex-1 space-y-4 overflow-auto p-4">
          <RunEventStream runId={run?.run_id} run={run} />
          <RunsList runs={repoRuns} />
        </div>
      </div>
    </div>
  );
}

function uniqueOperationEvidenceCount(operations: OperationProjectionOperation[]) {
  const evidenceIds = new Set<string>();
  for (const operation of operations) {
    for (const evidenceId of operation.evidence_ids ?? []) evidenceIds.add(evidenceId);
    for (const node of operation.nodes ?? []) {
      for (const evidenceId of node.evidence_ids ?? []) evidenceIds.add(evidenceId);
    }
    for (const edge of operation.edges ?? []) {
      for (const evidenceId of edge.evidence_ids ?? []) evidenceIds.add(evidenceId);
    }
    for (const group of operation.groups ?? []) {
      for (const evidenceId of group.evidence_ids ?? []) evidenceIds.add(evidenceId);
    }
    for (const relation of operation.supporting_relations ?? []) {
      for (const evidenceId of relation.evidence_ids ?? []) evidenceIds.add(evidenceId);
    }
  }
  return evidenceIds.size;
}

function relativeTime(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "unknown freshness";
  const diffMs = Math.abs(Date.now() - date.getTime());
  const minute = 60 * 1000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (diffMs < minute) return "just now";
  if (diffMs < hour) return `${Math.round(diffMs / minute)}m ago`;
  if (diffMs < day) return `${Math.round(diffMs / hour)}h ago`;
  return `${Math.round(diffMs / day)}d ago`;
}

function isActiveRun(status: string) {
  return status === "queued" || status === "running";
}

function shortRunId(runId: string) {
  return runId.length > 10 ? `${runId.slice(0, 8)}...` : runId;
}

function HarnessDossier({ entities, repoId }: { entities: EntityMapEntry[]; repoId: string }) {
  if (entities.length === 0) return null;
  const counts = entityTypeCounts(entities);
  const evidenceCoverage =
    entities.length === 0
      ? 0
      : Math.round(
          (entities.filter((entity) => Boolean(entity.evidence_ref)).length / entities.length) * 100
        );
  const surfaces = firstEntities(entities, ["agent_role", "plugin_surface", "hook"], 6);
  const workflows = firstEntities(entities, ["workflow", "workflow_step"], 6);
  const commands = firstEntities(entities, ["skill", "command"], 6);
  return (
    <Card className="hg-panel overflow-hidden">
      <CardHeader className="border-b border-border bg-secondary/20">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <CardTitle>Harness Dossier</CardTitle>
            <div className="mt-1 text-sm text-muted-foreground">
              Evidence-backed summary of the surfaces an analyst should inspect first.
            </div>
          </div>
          <Button asChild variant="outline" size="sm">
            <Link href={`/repos/${encodeURIComponent(repoId)}/graph`}>Open harness map</Link>
          </Button>
        </div>
      </CardHeader>
      <CardContent className="grid gap-4 lg:grid-cols-3">
        <SummaryColumn title="Harness surfaces" entities={surfaces} empty="No surfaces detected." />
        <SummaryColumn
          title="Workflow signals"
          entities={workflows}
          empty="No workflows detected."
        />
        <SummaryColumn
          title="Skills and commands"
          entities={commands}
          empty="No skills or commands detected."
        />
        <div className="lg:col-span-3">
          <div className="mb-2 text-xs font-semibold uppercase tracking-normal text-muted-foreground">
            Evidence coverage: {evidenceCoverage}%
          </div>
          <div className="flex flex-wrap gap-2">
            {Object.entries(counts)
              .slice(0, 10)
              .map(([type, count]) => (
                <Badge key={type} variant="outline">
                  {type}: {count}
                </Badge>
              ))}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function SummaryColumn({
  title,
  entities,
  empty
}: {
  title: string;
  entities: EntityMapEntry[];
  empty: string;
}) {
  return (
    <div className="rounded-md border border-border bg-secondary/25 p-3">
      <h3 className="text-sm font-semibold">{title}</h3>
      {entities.length === 0 ? (
        <div className="mt-2 text-sm text-muted-foreground">{empty}</div>
      ) : (
        <ul className="mt-2 space-y-2 text-sm">
          {entities.map((entity) => (
            <li key={entity.entity_id ?? `${entity.path}:${entity.line_start}`}>
              <div className="font-medium">{entity.name ?? entity.entity_id ?? "Unnamed"}</div>
              <div className="font-mono text-xs text-muted-foreground">
                {entity.path}
                {entity.line_start
                  ? `:${entity.line_start}-${entity.line_end ?? entity.line_start}`
                  : ""}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function entityTypeCounts(entities: EntityMapEntry[]) {
  const counts: Record<string, number> = {};
  for (const entity of entities) {
    const type = entity.entity_type ?? entity.type ?? "entity";
    counts[type] = (counts[type] ?? 0) + 1;
  }
  return Object.fromEntries(Object.entries(counts).sort((left, right) => right[1] - left[1]));
}

function firstEntities(entities: EntityMapEntry[], types: string[], limit: number) {
  const typeSet = new Set(types);
  return entities
    .filter((entity) => typeSet.has(entity.entity_type ?? entity.type ?? ""))
    .slice(0, limit);
}

function LatestRunCard({
  latestRun,
  dataRun,
  showingPreviousRunData
}: {
  latestRun?: AnalysisRunSummary;
  dataRun?: AnalysisRunSummary;
  showingPreviousRunData: boolean;
}) {
  const active = latestRun ? isActiveRun(latestRun.status) : false;
  return (
    <Card className="hg-panel">
      <CardHeader className="flex-row items-center justify-between space-y-0 pb-2">
        <CardTitle className="text-sm text-muted-foreground">Latest Run</CardTitle>
        <RefreshCw className="size-4 text-primary" />
      </CardHeader>
      <CardContent>
        <div className="flex items-center gap-2 text-2xl font-semibold tracking-normal">
          {latestRun ? <RunStatusBadge status={latestRun.status} /> : "none"}
        </div>
        <div className="mt-2 text-xs leading-5 text-muted-foreground">
          {latestRun
            ? `${formatDateTime(latestRun.updated_at)} · ${relativeTime(latestRun.updated_at)}`
            : "No analysis yet"}
        </div>
        {active ? (
          <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-secondary">
            <div className="h-full w-2/3 animate-pulse rounded-full bg-primary" />
          </div>
        ) : null}
        {showingPreviousRunData && dataRun ? (
          <div className="mt-2 text-xs leading-5 text-muted-foreground">
            Showing completed run {shortRunId(dataRun.run_id)} while the new run finishes.
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function SummaryCard({
  icon: Icon,
  label,
  value,
  detail
}: {
  icon: typeof RefreshCw;
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <Card className="hg-panel">
      <CardHeader className="flex-row items-center justify-between space-y-0 pb-2">
        <CardTitle className="text-sm text-muted-foreground">{label}</CardTitle>
        <Icon className="size-4 text-primary" />
      </CardHeader>
      <CardContent>
        <div className="flex items-center gap-2 text-2xl font-semibold tracking-normal">
          {value}
        </div>
        <div className="mt-2 text-xs text-muted-foreground">{detail}</div>
      </CardContent>
    </Card>
  );
}
