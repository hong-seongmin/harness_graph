"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock3,
  FileSearch,
  GitFork,
  Network,
  Search,
  ShieldCheck,
  Sparkles
} from "lucide-react";

import { PageHeader } from "@/components/domain/PageHeader";
import { RunStatusBadge } from "@/components/domain/RunStatusBadge";
import { EmptyState, ErrorState, LoadingPanel } from "@/components/domain/States";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  apiClient,
  type DashboardActivityItem,
  type DashboardAttentionItem,
  type DashboardDependencyIssue,
  type DashboardRepoInsight,
  type DashboardSummary
} from "@/lib/api";
import { cn, formatDateTime, pluralize } from "@/lib/utils";

export default function DashboardPage() {
  const dashboardQuery = useQuery({
    queryKey: ["dashboard-analyst-summary"],
    queryFn: apiClient.getDashboardSummary,
    staleTime: 30_000
  });

  return (
    <div>
      <PageHeader
        eyebrow="Investigation Console"
        title="Today’s harness investigation"
        description="Start from the repos, changes, and evidence gaps that need analyst attention now."
        actions={
          <>
            <Button asChild variant="outline">
              <Link href="/search">
                <Search className="size-4" />
                Search evidence
              </Link>
            </Button>
            <Button asChild>
              <Link href="/repos">
                <GitFork className="size-4" />
                Repos
              </Link>
            </Button>
          </>
        }
      />

      {dashboardQuery.isLoading ? <LoadingPanel rows={5} /> : null}
      {dashboardQuery.isError ? <ErrorState message={dashboardQuery.error.message} /> : null}
      {dashboardQuery.data ? <DashboardWorkspace dashboard={dashboardQuery.data} /> : null}
    </div>
  );
}

function DashboardWorkspace({ dashboard }: { dashboard: DashboardSummary }) {
  return (
    <div className="space-y-6">
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
        <TodayQueue items={dashboard.attention_items} />
        <WorkspacePulse dashboard={dashboard} />
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_420px]">
        <section>
          <div className="mb-3 flex items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold tracking-normal">Repository Intelligence</h2>
              <p className="text-sm text-muted-foreground">
                Harness readiness, operation coverage, and newest source-backed movement.
              </p>
            </div>
            <span className="text-sm text-muted-foreground">
              {pluralize(dashboard.repos.length, "repo")}
            </span>
          </div>
          {dashboard.repos.length === 0 ? (
            <EmptyState
              title="No repositories registered"
              detail="Register a read-only target repository to start analysis."
            />
          ) : (
            <div className="grid gap-4 2xl:grid-cols-2">
              {dashboard.repos.map((repo) => (
                <DashboardRepoCard key={repo.repo_id} repo={repo} />
              ))}
            </div>
          )}
        </section>

        <ActivityFeed items={dashboard.recent_activity} />
      </div>

      <RecentChanges repos={dashboard.repos} />
    </div>
  );
}

function TodayQueue({ items }: { items: DashboardAttentionItem[] }) {
  return (
    <Card className="hg-panel overflow-hidden">
      <CardHeader className="border-b border-border bg-secondary/20">
        <div className="flex items-center justify-between gap-3">
          <div>
            <CardTitle>Today’s Investigation Queue</CardTitle>
            <p className="mt-1 text-sm text-muted-foreground">
              The shortest path back into yesterday’s unresolved work.
            </p>
          </div>
          <Sparkles className="size-5 text-primary" />
        </div>
      </CardHeader>
      <CardContent className="p-0">
        {items.length === 0 ? (
          <div className="flex items-start gap-3 p-5">
            <CheckCircle2 className="mt-0.5 size-5 text-[hsl(var(--signal))]" />
            <div>
              <div className="text-sm font-semibold">No blocking analyst items</div>
              <div className="mt-1 text-sm text-muted-foreground">
                Infrastructure is usable and registered repos have recent analysis outputs.
              </div>
            </div>
          </div>
        ) : (
          items.slice(0, 3).map((item) => (
            <Link
              key={item.id}
              href={item.href}
              className="group block border-b border-border px-5 py-4 last:border-b-0 hover:bg-secondary/40"
            >
              <div className="flex items-start gap-3">
                <div
                  className={cn(
                    "mt-0.5 grid size-8 shrink-0 place-items-center rounded-md border",
                    severityTone(item.severity)
                  )}
                >
                  <AlertTriangle className="size-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-3">
                    <div className="truncate text-sm font-semibold">{item.title}</div>
                    <span className="shrink-0 text-xs font-medium text-primary">
                      {item.cta_label}
                    </span>
                  </div>
                  <div className="mt-1 line-clamp-2 text-sm leading-6 text-muted-foreground">
                    {item.detail}
                  </div>
                </div>
                <ArrowRight className="mt-1 size-4 shrink-0 text-muted-foreground transition group-hover:translate-x-0.5 group-hover:text-foreground" />
              </div>
            </Link>
          ))
        )}
      </CardContent>
    </Card>
  );
}

function WorkspacePulse({ dashboard }: { dashboard: DashboardSummary }) {
  const issueCount = dashboard.dependency_issues.length;
  return (
    <Card className="hg-panel">
      <CardHeader className="border-b border-border bg-secondary/20">
        <CardTitle>Workspace Pulse</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <PulseMetric label="Repos" value={dashboard.summary.repo_count} />
          <PulseMetric label="Ready" value={dashboard.summary.ready_repo_count} />
          <PulseMetric label="Active runs" value={dashboard.summary.active_run_count} />
          <PulseMetric label="Attention" value={dashboard.summary.attention_count} />
        </div>
        <div id="diagnostics" className="rounded-md border border-border bg-secondary/25 p-3">
          {issueCount === 0 ? (
            <div className="flex items-center gap-2 text-sm text-[hsl(var(--signal))]">
              <CheckCircle2 className="size-4" />
              Infrastructure ready
            </div>
          ) : (
            <div className="space-y-2">
              <div className="text-xs font-semibold uppercase tracking-normal text-muted-foreground">
                Dependency issues
              </div>
              {dashboard.dependency_issues.map((issue) => (
                <DependencyIssue key={issue.id} issue={issue} />
              ))}
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

function PulseMetric({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-md border border-border bg-background/60 px-3 py-2">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="mt-1 text-xl font-semibold tracking-normal">{value.toLocaleString()}</div>
    </div>
  );
}

function DependencyIssue({ issue }: { issue: DashboardDependencyIssue }) {
  return (
    <div className="flex items-start justify-between gap-3 rounded-md border border-border bg-background/65 px-3 py-2">
      <div className="min-w-0">
        <div className="text-sm font-medium capitalize">{issue.name}</div>
        {issue.detail ? (
          <div className="mt-0.5 truncate text-xs text-muted-foreground">{issue.detail}</div>
        ) : null}
      </div>
      <span
        className={cn(
          "text-xs font-medium",
          issue.severity === "critical" ? "text-destructive" : "text-[hsl(var(--warning))]"
        )}
      >
        {issue.status}
      </span>
    </div>
  );
}

function DashboardRepoCard({ repo }: { repo: DashboardRepoInsight }) {
  return (
    <Card className="hg-panel overflow-hidden">
      <CardHeader className="border-b border-border bg-secondary/20 pb-3">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <CardTitle className="truncate">{repo.display_name}</CardTitle>
            <div className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
              <GitFork className="size-3.5" />
              <span className="truncate">{repo.repo_id}</span>
            </div>
          </div>
          {repo.latest_analysis_status ? (
            <RunStatusBadge status={repo.latest_analysis_status} />
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid grid-cols-3 gap-2 text-sm">
          <MiniStat label="operations" value={repo.operation_count} />
          <MiniStat label="evidence" value={repo.evidence_count} />
          <MiniStat label="artifacts" value={repo.artifact_count} />
        </div>
        <div className="rounded-md border border-border bg-secondary/25 p-3">
          <div className="flex items-center justify-between gap-3 text-xs text-muted-foreground">
            <span>{repo.complete_operation_count} complete flows</span>
            <span>
              {repo.partial_operation_count + repo.incomplete_operation_count} needs review
            </span>
          </div>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-background">
            <div
              className="h-full rounded-full bg-primary"
              style={{
                width: `${coveragePercent(repo.complete_operation_count, repo.operation_count)}%`
              }}
            />
          </div>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {repo.readiness.map((item) => (
            <span
              key={item.key}
              className={cn(
                "inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px]",
                item.ready
                  ? "border-[hsl(var(--signal)/0.28)] bg-[hsl(var(--signal)/0.08)] text-[hsl(var(--signal))]"
                  : "border-border bg-secondary/30 text-muted-foreground"
              )}
            >
              {item.ready ? <CheckCircle2 className="size-3" /> : <Clock3 className="size-3" />}
              {item.label}
            </span>
          ))}
        </div>
        {repo.latest_change ? (
          <div className="rounded-md border border-border bg-background/60 p-3">
            <div className="text-xs font-semibold uppercase tracking-normal text-muted-foreground">
              Newest source movement
            </div>
            <div className="mt-1 line-clamp-1 text-sm font-medium">{repo.latest_change.label}</div>
            <div className="mt-1 text-xs text-muted-foreground">{repo.latest_change.detail}</div>
          </div>
        ) : null}
        <div className="flex items-center justify-between gap-3 text-xs text-muted-foreground">
          <span className="inline-flex items-center gap-1.5">
            <ShieldCheck className="size-3.5 text-[hsl(var(--signal))]" />
            {repo.read_only ? "Read-only" : "Writable metadata"}
          </span>
          <span>{repo.freshness_label}</span>
        </div>
        <div className="grid gap-2 sm:grid-cols-3">
          <Button asChild variant="outline" size="sm">
            <Link href={`/repos/${encodeURIComponent(repo.repo_id)}`}>Open</Link>
          </Button>
          <Button asChild variant="outline" size="sm">
            <Link href={`/repos/${encodeURIComponent(repo.repo_id)}/graph`}>
              <Network className="size-4" />
              Graph
            </Link>
          </Button>
          <Button asChild variant="outline" size="sm">
            <Link href={`/repos/${encodeURIComponent(repo.repo_id)}/timeline`}>Timeline</Link>
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

function MiniStat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-md border border-border bg-background/60 px-3 py-2">
      <div className="text-lg font-semibold tracking-normal">{value.toLocaleString()}</div>
      <div className="text-[11px] text-muted-foreground">{label}</div>
    </div>
  );
}

function ActivityFeed({ items }: { items: DashboardActivityItem[] }) {
  return (
    <section>
      <div className="mb-3">
        <h2 className="text-lg font-semibold tracking-normal">Continue Where You Left Off</h2>
        <p className="text-sm text-muted-foreground">
          Recent analysis, ask, report, and comparison work.
        </p>
      </div>
      <Card className="hg-panel overflow-hidden">
        <CardContent className="p-0">
          {items.length === 0 ? (
            <div className="p-4">
              <EmptyState title="No recent activity" />
            </div>
          ) : (
            items.slice(0, 8).map((item) => (
              <Link
                key={item.id}
                href={item.href}
                className="block border-b border-border px-4 py-3 last:border-b-0 hover:bg-secondary/45"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="line-clamp-1 text-sm font-medium">{item.label}</div>
                    <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                      <span>{item.detail}</span>
                      <span>{formatDateTime(item.updated_at)}</span>
                    </div>
                  </div>
                  <RunStatusBadge status={item.status} />
                </div>
              </Link>
            ))
          )}
        </CardContent>
      </Card>
    </section>
  );
}

function RecentChanges({ repos }: { repos: DashboardRepoInsight[] }) {
  const changedRepos = repos.filter((repo) => repo.latest_change);
  if (changedRepos.length === 0) return null;
  return (
    <section>
      <div className="mb-3 flex items-center gap-2">
        <FileSearch className="size-4 text-primary" />
        <h2 className="text-lg font-semibold tracking-normal">What Changed Recently</h2>
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        {changedRepos.map((repo) => (
          <Link
            key={repo.repo_id}
            href={`/repos/${encodeURIComponent(repo.repo_id)}/timeline`}
            className="group rounded-md border border-border bg-card/75 p-4 hover:bg-secondary/35"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="text-sm font-semibold">{repo.display_name}</div>
                <div className="mt-1 line-clamp-1 text-sm text-foreground">
                  {repo.latest_change?.label}
                </div>
                <div className="mt-1 text-xs text-muted-foreground">
                  {repo.latest_change?.detail}
                </div>
              </div>
              <ArrowRight className="size-4 shrink-0 text-muted-foreground transition group-hover:translate-x-0.5 group-hover:text-foreground" />
            </div>
          </Link>
        ))}
      </div>
    </section>
  );
}

function coveragePercent(complete: number, total: number) {
  if (total <= 0) return 0;
  return Math.max(3, Math.round((complete / total) * 100));
}

function severityTone(severity: string) {
  if (severity === "critical") return "border-destructive/35 bg-destructive/10 text-destructive";
  if (severity === "warning")
    return "border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.10)] text-[hsl(var(--warning))]";
  return "border-primary/30 bg-primary/10 text-primary";
}
