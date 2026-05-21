"use client";

import Link from "next/link";
import { Activity, ArrowRight, GitBranch, ShieldCheck } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { AnalysisRun, AnalysisRunSummary, Repo } from "@/lib/api";
import { formatDateTime } from "@/lib/utils";
import { RunStatusBadge } from "@/components/domain/RunStatusBadge";

export function RepoCard({
  repo,
  latestRun
}: {
  repo: Repo;
  latestRun?: AnalysisRun | AnalysisRunSummary;
}) {
  return (
    <Card className="hg-panel overflow-hidden">
      <CardHeader className="border-b border-border bg-secondary/20 pb-3">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <CardTitle className="truncate">{repo.display_name || repo.repo_id}</CardTitle>
            <div className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
              <GitBranch className="size-3.5" />
              <span className="truncate">{repo.repo_id}</span>
            </div>
          </div>
          {latestRun ? <RunStatusBadge status={latestRun.status} /> : null}
        </div>
      </CardHeader>
      <CardContent>
        <div className="space-y-3">
          <div className="break-all rounded-md border border-border bg-ink-soft/70 px-3 py-2 font-mono text-xs text-muted-foreground">
            {repo.local_path}
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck className="size-3.5 text-[hsl(var(--signal))]" />
              {repo.read_only ? "Read-only" : "Writable metadata"}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <Activity className="size-3.5" />
              {latestRun
                ? `Updated ${formatDateTime(latestRun.updated_at)}`
                : `Registered ${formatDateTime(repo.created_at)}`}
            </span>
          </div>
          <Button asChild variant="outline" size="sm" className="w-full justify-between">
            <Link href={`/repos/${encodeURIComponent(repo.repo_id)}`}>
              Open repo
              <ArrowRight className="size-4" />
            </Link>
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
