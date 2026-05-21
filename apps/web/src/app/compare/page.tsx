"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, FileText, GitCompareArrows } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { ComparisonMatrix } from "@/components/domain/ComparisonMatrix";
import { PageHeader } from "@/components/domain/PageHeader";
import { RunEventStream } from "@/components/domain/RunEventStream";
import { LoadingPanel } from "@/components/domain/States";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  ApiError,
  ApiNetworkError,
  apiClient,
  type AnalysisRun,
  type ReportListItem
} from "@/lib/api";

export default function ComparePage() {
  const queryClient = useQueryClient();
  const reposQuery = useQuery({ queryKey: ["repos"], queryFn: apiClient.listRepos });
  const runsQuery = useQuery({
    queryKey: ["run-summaries"],
    queryFn: () => apiClient.listRunSummaries({ limit: 200 })
  });
  const healthQuery = useQuery({
    queryKey: ["dependency-health"],
    queryFn: apiClient.getDependencyHealth,
    staleTime: 60_000
  });
  const reportsQuery = useQuery({
    queryKey: ["reports", "comparison"],
    queryFn: () => apiClient.listReports({ kind: "comparison", limit: 50 })
  });
  const [selectedRepoIds, setSelectedRepoIds] = useState<string[]>([]);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const compareMutation = useMutation({
    mutationFn: (repoIds: string[]) =>
      apiClient.compare({ repo_ids: repoIds, title: "Harness comparison" }),
    onSuccess: (run) => {
      setActiveRunId(run.run_id);
      void queryClient.invalidateQueries({ queryKey: ["run-summaries"] });
    }
  });

  useEffect(() => {
    if (selectedRepoIds.length > 0 || !reposQuery.data || reposQuery.data.length < 2) return;
    setSelectedRepoIds(reposQuery.data.slice(0, 2).map((repo) => repo.repo_id));
  }, [reposQuery.data, selectedRepoIds.length]);

  useEffect(() => {
    if (!activeRunId) return;
    const interval = window.setInterval(() => {
      void queryClient.invalidateQueries({ queryKey: ["run", activeRunId] });
      void queryClient.invalidateQueries({ queryKey: ["run-summaries"] });
      void queryClient.invalidateQueries({ queryKey: ["reports", "comparison"] });
    }, 2000);
    return () => window.clearInterval(interval);
  }, [activeRunId, queryClient]);

  const selectedRepos = useMemo(
    () => (reposQuery.data ?? []).filter((repo) => selectedRepoIds.includes(repo.repo_id)),
    [reposQuery.data, selectedRepoIds]
  );
  const activeRunQuery = useQuery({
    queryKey: ["run", activeRunId],
    queryFn: () => apiClient.getRun(activeRunId as string),
    enabled: Boolean(activeRunId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "queued" || status === "running" ? 2000 : false;
    }
  });
  const matchingReports = useMemo(
    () =>
      (reportsQuery.data ?? []).filter((report) => sameRepoSet(report.repo_ids, selectedRepoIds)),
    [reportsQuery.data, selectedRepoIds]
  );
  const activeReport = useMemo(
    () => reportForRunOrLatest(matchingReports, activeRunId),
    [activeRunId, matchingReports]
  );
  const compareError = compareMutation.isError ? formatCompareError(compareMutation.error) : null;
  const workerHealth = healthQuery.data?.dependencies.worker;
  const workerReady = workerHealth ? workerHealth.status === "ok" : true;
  const generateDisabled =
    selectedRepoIds.length < 2 || compareMutation.isPending || workerReady === false;
  const generateLabel = activeReport ? "Generate new comparison" : "Generate comparison";

  return (
    <div>
      <PageHeader
        eyebrow="Comparison"
        title="Compare"
        description="Compare harness repository surfaces, workflows, and evidence coverage."
      />

      <div className="grid gap-6 xl:grid-cols-[360px_minmax(0,1fr)]">
        <Card className="hg-panel">
          <CardHeader className="border-b border-border bg-secondary/20">
            <CardTitle>Repositories</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {reposQuery.isLoading ? <LoadingPanel rows={3} /> : null}
            {reposQuery.isError ? <CompareErrorPanel message={reposQuery.error.message} /> : null}
            {!reposQuery.isLoading &&
            !reposQuery.isError &&
            (reposQuery.data ?? []).length === 0 ? (
              <div className="rounded-md border border-dashed border-border bg-secondary/20 px-3 py-8 text-center text-sm text-muted-foreground">
                No repositories are registered.
              </div>
            ) : null}
            {(reposQuery.data ?? []).map((repo) => (
              <label
                key={repo.repo_id}
                className="flex items-center gap-3 rounded-md border border-border bg-secondary/25 px-3 py-2 text-sm"
              >
                <input
                  type="checkbox"
                  checked={selectedRepoIds.includes(repo.repo_id)}
                  onChange={(event) => {
                    setSelectedRepoIds((current) =>
                      event.target.checked
                        ? [...current, repo.repo_id]
                        : current.filter((repoId) => repoId !== repo.repo_id)
                    );
                  }}
                  className="size-4 accent-primary"
                />
                <span>{repo.display_name || repo.repo_id}</span>
              </label>
            ))}
            <Button
              className="w-full"
              disabled={generateDisabled}
              onClick={() => compareMutation.mutate(selectedRepoIds)}
            >
              <GitCompareArrows className="size-4" />
              {generateLabel}
            </Button>
            {activeReport ? (
              <Button asChild variant="outline" className="w-full">
                <Link href={`/reports/${activeReport.report_id}`}>View existing comparison</Link>
              </Button>
            ) : null}
            {workerReady === false ? (
              <div className="rounded-md border border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.10)] px-3 py-2 text-xs text-[hsl(var(--warning))]">
                Background worker is {workerHealth?.status}. {workerHealth?.detail}
              </div>
            ) : null}
          </CardContent>
        </Card>

        <section className="space-y-6">
          <ComparisonMatrix
            repos={selectedRepos}
            runs={runsQuery.data ?? []}
            reports={reportsQuery.data ?? []}
            runsLoading={runsQuery.isLoading}
            runsError={runsQuery.isError ? runsQuery.error.message : null}
          />
          {compareError ? <CompareErrorPanel message={compareError} /> : null}
          <ComparisonReportWorkspace
            activeRun={activeRunQuery.data}
            activeRunId={activeRunId}
            queuedRunId={compareMutation.data?.run_id ?? null}
            reportItem={activeReport}
            reportLoading={reportsQuery.isLoading}
            reportError={reportsQuery.isError ? reportsQuery.error.message : null}
            onRetry={() => compareMutation.mutate(selectedRepoIds)}
            retryDisabled={generateDisabled}
          />
        </section>
      </div>
    </div>
  );
}

function ComparisonReportWorkspace({
  activeRun,
  activeRunId,
  queuedRunId,
  reportItem,
  reportLoading,
  reportError,
  onRetry,
  retryDisabled
}: {
  activeRun?: AnalysisRun;
  activeRunId: string | null;
  queuedRunId: string | null;
  reportItem?: ReportListItem;
  reportLoading: boolean;
  reportError: string | null;
  onRetry: () => void;
  retryDisabled: boolean;
}) {
  const runId = activeRunId ?? queuedRunId;
  const status = activeRun?.status ?? (queuedRunId ? "queued" : null);
  const isRunning = status === "queued" || status === "running";
  const isFailed = status === "failed";

  if (isRunning && runId) {
    return (
      <Card className="hg-panel">
        <CardHeader className="border-b border-border bg-secondary/20">
          <CardTitle>Comparison Report Generation</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="rounded-md border border-[hsl(var(--signal)/0.35)] bg-[hsl(var(--signal)/0.08)] px-4 py-3 text-sm">
            Report workflow queued. Progress is streamed from the shared run event channel.
          </div>
          <RunEventStream runId={runId} run={activeRun ?? null} />
        </CardContent>
      </Card>
    );
  }

  if (isFailed && activeRun) {
    return (
      <Card className="hg-panel">
        <CardHeader className="border-b border-border bg-secondary/20">
          <CardTitle>Comparison Report Failed</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <RunEventStream runId={activeRun.run_id} run={activeRun} />
          <Button onClick={onRetry} disabled={retryDisabled}>
            Retry comparison report
          </Button>
        </CardContent>
      </Card>
    );
  }

  if (reportItem) {
    return (
      <Card className="hg-panel border-[hsl(var(--signal)/0.30)] bg-[hsl(var(--signal)/0.08)]">
        <CardContent className="flex flex-col gap-4 pt-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-3">
            <FileText className="mt-0.5 size-4 shrink-0 text-[hsl(var(--signal))]" />
            <div>
              <div className="text-sm font-semibold text-foreground">
                Comparison report ready
              </div>
              <div className="mt-1 text-xs leading-5 text-muted-foreground">
                {reportItem.title} • status:{reportItem.status}
              </div>
              <div className="mt-1 font-mono text-[11px] text-muted-foreground">
                report:{reportItem.report_id}
              </div>
            </div>
          </div>
          <Button asChild variant="outline" size="sm">
            <Link href={`/reports/${reportItem.report_id}`}>Open report page</Link>
          </Button>
        </CardContent>
      </Card>
    );
  }

  if (reportLoading && (activeRun?.status === "succeeded" || reportItem)) {
    return <LoadingPanel rows={2} />;
  }

  if (reportError) {
    return <CompareErrorPanel message={reportError} />;
  }

  return (
    <Card className="hg-panel">
      <CardHeader className="border-b border-border bg-secondary/20">
        <CardTitle>Comparison Report</CardTitle>
      </CardHeader>
      <CardContent className="flex items-start gap-3 text-sm text-muted-foreground">
        <FileText className="mt-0.5 size-4 shrink-0" />
        <div>
          Generate a comparison report to inspect surface differences, workflow differences,
          evidence coverage, and unsupported claims. The matrix above remains available without
          running a live report.
        </div>
      </CardContent>
    </Card>
  );
}

function reportForRunOrLatest(reports: ReportListItem[], runId: string | null) {
  if (runId) {
    const match = reports.find((report) => report.run_id === runId);
    if (match) return match;
  }
  return [...reports].sort(
    (left, right) => new Date(right.updated_at).getTime() - new Date(left.updated_at).getTime()
  )[0];
}

function sameRepoSet(left: string[], right: string[]) {
  return left.length === right.length && right.every((repoId) => left.includes(repoId));
}

function CompareErrorPanel({ message }: { message: string }) {
  return (
    <div className="flex items-start gap-3 rounded-md border border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.10)] px-4 py-3 text-sm text-[hsl(var(--warning))]">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" />
      <div className="space-y-1">
        <div className="font-semibold">Comparison generation failed</div>
        <div className="leading-6">{message}</div>
      </div>
    </div>
  );
}

function formatCompareError(error: unknown) {
  if (error instanceof ApiError && error.status === 503) {
    return `${error.message} Check report agent, Qdrant, Neo4j, and database health before retrying.`;
  }
  if (error instanceof ApiNetworkError) {
    return error.message;
  }
  return error instanceof Error ? error.message : "Unknown comparison error.";
}
