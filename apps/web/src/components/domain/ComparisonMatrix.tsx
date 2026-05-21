import { CheckCircle2, CircleSlash, Clock3, FileJson, GitCompareArrows } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { AnalysisRunSummary, ReportListItem, Repo } from "@/lib/api";
import { formatDateTime } from "@/lib/utils";

type ComparisonMatrixProps = {
  repos: Repo[];
  runs?: AnalysisRunSummary[];
  reports?: ReportListItem[];
  runsLoading?: boolean;
  runsError?: string | null;
};

type MatrixCell = {
  status: "ready" | "pending" | "failed";
  label: string;
  detail: string;
};

const axes = [
  { id: "latest_analysis", label: "Latest analysis" },
  { id: "artifacts", label: "Artifacts created" },
  { id: "entities", label: "Entities extracted" },
  { id: "graph", label: "Graph projection" },
  { id: "reports", label: "Reports generated" }
] as const;

export function ComparisonMatrix({
  repos,
  runs = [],
  reports = [],
  runsLoading = false,
  runsError = null
}: ComparisonMatrixProps) {
  if (repos.length === 0) {
    return (
      <div className="rounded-md border border-dashed border-border bg-secondary/20 px-3 py-8 text-center text-sm text-muted-foreground">
        Select repos to compare.
      </div>
    );
  }

  return (
    <Card className="hg-panel">
      <CardHeader className="border-b border-border bg-secondary/20">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <CardTitle className="flex items-center gap-2">
            <GitCompareArrows className="size-4 text-primary" />
            Comparison Matrix
          </CardTitle>
          {runsLoading ? (
            <span className="inline-flex items-center gap-2 text-xs text-muted-foreground">
              <Clock3 className="size-3.5" />
              Loading run evidence
            </span>
          ) : null}
          {runsError ? (
            <span className="text-xs text-[hsl(var(--warning))]">{runsError}</span>
          ) : null}
        </div>
      </CardHeader>
      <CardContent>
        <div className="hg-scrollbar overflow-auto rounded-md border border-border">
          <table className="w-full min-w-[640px] text-sm">
            <thead className="bg-secondary/25 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-3 py-2 font-semibold">Axis</th>
                {repos.map((repo) => (
                  <th key={repo.repo_id} className="px-3 py-2 font-semibold">
                    {repo.display_name || repo.repo_id}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {axes.map((axis) => (
                <tr key={axis.id} className="border-t border-border">
                  <td className="px-3 py-3 font-medium">{axis.label}</td>
                  {repos.map((repo) => (
                    <td key={`${repo.repo_id}-${axis.id}`} className="px-3 py-3">
                      <StatusCell cell={getMatrixCell(repo, repos, runs, reports, axis.id)} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

function StatusCell({ cell }: { cell: MatrixCell }) {
  const Icon =
    cell.status === "ready" ? CheckCircle2 : cell.status === "failed" ? CircleSlash : FileJson;
  const color =
    cell.status === "ready"
      ? "text-[hsl(var(--signal))]"
      : cell.status === "failed"
        ? "text-[hsl(var(--destructive))]"
        : "text-muted-foreground";

  return (
    <div className="flex items-start gap-2">
      <Icon className={`mt-0.5 size-4 shrink-0 ${color}`} />
      <div className="min-w-0">
        <div className="text-sm font-medium text-foreground">{cell.label}</div>
        <div className="mt-0.5 text-xs text-muted-foreground">{cell.detail}</div>
      </div>
    </div>
  );
}

function getMatrixCell(
  repo: Repo,
  selectedRepos: Repo[],
  runs: AnalysisRunSummary[],
  reports: ReportListItem[],
  axis: (typeof axes)[number]["id"]
): MatrixCell {
  const latestAnalysis = latestRunForRepo(runs, repo.repo_id, (run) => run.kind === "analysis");
  const artifactKeys = latestAnalysis?.artifact_keys ?? [];

  if (axis === "latest_analysis") {
    if (!latestAnalysis) return pending("No analysis run", "Run analysis before comparison.");
    return latestAnalysis.status === "succeeded"
      ? ready("Succeeded", formatDate(latestAnalysis.updated_at))
      : latestAnalysis.status === "failed"
        ? failed("Failed", formatDate(latestAnalysis.updated_at))
        : pending(latestAnalysis.status, formatDate(latestAnalysis.updated_at));
  }

  if (axis === "artifacts") {
    const count = latestAnalysis?.artifact_count ?? artifactKeys.length;
    return count > 0
      ? ready(`${count} artifact refs`, "Latest analysis summary")
      : pending("No artifacts", "Analysis has not produced artifact refs.");
  }

  if (axis === "entities") {
    return artifactKeys.includes("entity_map") || artifactKeys.includes("entity_index")
      ? ready("Entity map ready", "entity_map/entity_index artifact present")
      : pending("Pending", "No entity artifact ref found.");
  }

  if (axis === "graph") {
    return artifactKeys.includes("graph_projection_index") ||
      artifactKeys.includes("canonical_relation_index")
      ? ready("Projection ready", "graph_projection_index/canonical_relation_index present")
      : pending("Pending", "Run analysis and graph import.");
  }

  if (axis === "reports") {
    return reportCellForRepo(repo.repo_id, selectedRepos, reports);
  }

  return pending("Pending", "No status available.");
}

function latestRunForRepo(
  runs: AnalysisRunSummary[],
  repoId: string,
  predicate: (run: AnalysisRunSummary) => boolean
) {
  return runs
    .filter((run) => run.repo_id === repoId && predicate(run))
    .sort(compareRunsNewestFirst)[0];
}

function compareRunsNewestFirst(left: AnalysisRunSummary, right: AnalysisRunSummary) {
  return (
    new Date(right.updated_at || right.created_at).getTime() -
    new Date(left.updated_at || left.created_at).getTime()
  );
}

function reportCellForRepo(
  repoId: string,
  selectedRepos: Repo[],
  reports: ReportListItem[]
): MatrixCell {
  const selectedRepoIds = selectedRepos.map((repo) => repo.repo_id);
  const pairReport = latestReportForRepoSet(
    reports.filter((report) => report.report_type === "comparison"),
    selectedRepoIds
  );
  if (pairReport && selectedRepoIds.length >= 2) {
    return reportStatusCell("Pair comparison ready", pairReport);
  }
  const repoReports = reports
    .filter(
      (report) => report.report_type !== "comparison" && sameRepoSet(report.repo_ids, [repoId])
    )
    .sort(compareReportsNewestFirst);
  if (repoReports.length > 0) {
    return reportStatusCell(
      `${repoReports.length} repo report${repoReports.length === 1 ? "" : "s"}`,
      repoReports[0]
    );
  }
  return pending("No reports", "Generate repo teardown or comparison reports.");
}

function latestReportForRepoSet(reports: ReportListItem[], repoIds: string[]) {
  return reports
    .filter((report) => sameRepoSet(report.repo_ids, repoIds))
    .sort(compareReportsNewestFirst)[0];
}

function reportStatusCell(label: string, report: ReportListItem): MatrixCell {
  const detail = `${humanizeReportStatus(report.status)} · ${formatDate(report.updated_at)}`;
  return report.status.toLowerCase().includes("failed")
    ? failed(label, detail)
    : ready(label, detail);
}

function humanizeReportStatus(status: string) {
  return status
    .replace(/^ready_with_unsupported_claims$/i, "Ready with review notes")
    .replace(/^ready$/i, "Ready")
    .replace(/^succeeded$/i, "Succeeded")
    .replace(/^failed$/i, "Failed");
}

function compareReportsNewestFirst(left: ReportListItem, right: ReportListItem) {
  return new Date(right.updated_at).getTime() - new Date(left.updated_at).getTime();
}

function sameRepoSet(left: string[], right: string[]) {
  return left.length === right.length && right.every((repoId) => left.includes(repoId));
}

function formatDate(value: string) {
  return formatDateTime(value);
}

function ready(label: string, detail: string): MatrixCell {
  return { status: "ready", label, detail };
}

function pending(label: string, detail: string): MatrixCell {
  return { status: "pending", label, detail };
}

function failed(label: string, detail: string): MatrixCell {
  return { status: "failed", label, detail };
}
