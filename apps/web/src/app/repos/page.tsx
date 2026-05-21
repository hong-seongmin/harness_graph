"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/domain/PageHeader";
import { RepoCard } from "@/components/domain/RepoCard";
import { EmptyState, ErrorState, LoadingPanel } from "@/components/domain/States";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient, type AnalysisRunSummary, type RepoCreate } from "@/lib/api";

export default function ReposPage() {
  const queryClient = useQueryClient();
  const reposQuery = useQuery({ queryKey: ["repos"], queryFn: apiClient.listRepos });
  const runsQuery = useQuery({
    queryKey: ["run-summaries"],
    queryFn: () => apiClient.listRunSummaries({ limit: 100 })
  });
  const [form, setForm] = useState<RepoFormState>(emptyForm());
  const preview = useMemo(() => repoPreview(form.upstream_url), [form.upstream_url]);

  const createMutation = useMutation({
    mutationFn: () => apiClient.createRepo(toRepoCreatePayload(form)),
    onSuccess: () => {
      setForm(emptyForm());
      void queryClient.invalidateQueries({ queryKey: ["repos"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    }
  });

  const latestRuns = latestByRepo(runsQuery.data ?? []);

  return (
    <div>
      <PageHeader
        eyebrow="Targets"
        title="Repositories"
        description="Register local harness repositories for read-only ingestion and evidence-backed architecture mapping."
      />

      <div className="grid gap-6 xl:grid-cols-[420px_minmax(0,1fr)]">
        <Card>
          <CardHeader>
            <CardTitle>Register Repo</CardTitle>
          </CardHeader>
          <CardContent>
            <form
              className="space-y-3"
              onSubmit={(event) => {
                event.preventDefault();
                createMutation.mutate();
              }}
            >
              <label className="block space-y-1">
                <span className="text-xs font-semibold uppercase tracking-normal text-muted-foreground">
                  GitHub repository URL
                </span>
                <Input
                  value={form.upstream_url}
                  onChange={(event) => setForm({ ...form, upstream_url: event.target.value })}
                  placeholder="https://github.com/owner/repo"
                  aria-label="GitHub repository URL"
                />
              </label>

              {preview ? (
                <div className="rounded-lg border border-border bg-muted/20 p-3 text-xs text-muted-foreground">
                  <div className="font-semibold text-foreground">Auto-filled on registration</div>
                  <dl className="mt-2 grid gap-1">
                    <div className="flex justify-between gap-3">
                      <dt>Repo ID</dt>
                      <dd className="truncate text-foreground">{form.repo_id || preview.repoId}</dd>
                    </div>
                    <div className="flex justify-between gap-3">
                      <dt>Display name</dt>
                      <dd className="truncate text-foreground">
                        {form.display_name || preview.displayName}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-3">
                      <dt>Managed path</dt>
                      <dd className="truncate text-foreground">
                        {form.local_path || preview.localPath}
                      </dd>
                    </div>
                  </dl>
                </div>
              ) : null}

              <details className="rounded-lg border border-border bg-card/60 p-3">
                <summary className="cursor-pointer text-sm font-medium text-foreground">
                  Advanced overrides
                </summary>
                <div className="mt-3 space-y-3">
                  <Input
                    value={form.repo_id}
                    onChange={(event) => setForm({ ...form, repo_id: event.target.value })}
                    placeholder={preview?.repoId ?? "oh-my-codex"}
                    aria-label="Repository id"
                  />
                  <Input
                    value={form.display_name}
                    onChange={(event) => setForm({ ...form, display_name: event.target.value })}
                    placeholder={preview?.displayName ?? "Oh My Codex"}
                    aria-label="Display name"
                  />
                  <Input
                    value={form.local_path}
                    onChange={(event) => setForm({ ...form, local_path: event.target.value })}
                    placeholder={preview?.localPath ?? "data/repos/oh-my-codex"}
                    aria-label="Local path"
                  />
                </div>
              </details>

              {form.upstream_url.trim() && !preview ? (
                <p className="text-xs text-amber-300">
                  Use a GitHub repository URL like https://github.com/owner/repo.
                </p>
              ) : null}

              <Button
                type="submit"
                disabled={!form.upstream_url.trim() || !preview || createMutation.isPending}
                className="w-full"
              >
                <Plus className="size-4" />
                {createMutation.isPending ? "Registering..." : "Register"}
              </Button>
            </form>
            {createMutation.isError ? (
              <div className="mt-4">
                <ErrorState message={createMutation.error.message} />
              </div>
            ) : null}
          </CardContent>
        </Card>

        <section>
          {reposQuery.isLoading ? <LoadingPanel rows={4} /> : null}
          {reposQuery.isError ? <ErrorState message={reposQuery.error.message} /> : null}
          {!reposQuery.isLoading && !reposQuery.isError && (reposQuery.data ?? []).length === 0 ? (
            <EmptyState
              title="No repositories registered"
              detail="Use a local path under the configured read-only target roots."
            />
          ) : null}
          {(reposQuery.data ?? []).length > 0 ? (
            <div className="grid gap-4 lg:grid-cols-2 2xl:grid-cols-3">
              {(reposQuery.data ?? []).map((repo) => (
                <RepoCard key={repo.repo_id} repo={repo} latestRun={latestRuns.get(repo.repo_id)} />
              ))}
            </div>
          ) : null}
        </section>
      </div>
    </div>
  );
}

type RepoFormState = {
  upstream_url: string;
  repo_id: string;
  display_name: string;
  local_path: string;
};

function emptyForm(): RepoFormState {
  return { upstream_url: "", repo_id: "", display_name: "", local_path: "" };
}

function toRepoCreatePayload(form: RepoFormState): RepoCreate {
  return {
    upstream_url: form.upstream_url.trim(),
    repo_id: optionalString(form.repo_id),
    display_name: optionalString(form.display_name),
    local_path: optionalString(form.local_path)
  };
}

function optionalString(value: string) {
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

function repoPreview(url: string) {
  const parsed = parseGitHubRepoUrl(url);
  if (!parsed) return null;
  const repoId = parsed.repo
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return {
    repoId,
    displayName: repoId
      .split(/[-_.]+/)
      .filter(Boolean)
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
      .join(" "),
    localPath: `data/repos/${repoId}`
  };
}

function parseGitHubRepoUrl(url: string) {
  const trimmed = url.trim();
  const httpsMatch = /^https:\/\/github\.com\/([^/\s]+)\/([^/\s]+?)(?:\.git)?\/?$/.exec(trimmed);
  const sshMatch = /^git@github\.com:([^/\s]+)\/([^/\s]+?)(?:\.git)?$/.exec(trimmed);
  const match = httpsMatch ?? sshMatch;
  if (!match) return null;
  return { owner: match[1], repo: match[2].replace(/\.git$/, "") };
}

function latestByRepo(runs: AnalysisRunSummary[]) {
  const map = new Map<string, AnalysisRunSummary>();
  for (const run of runs) {
    if (!run.repo_id) continue;
    const current = map.get(run.repo_id);
    if (!current || new Date(run.updated_at).getTime() > new Date(current.updated_at).getTime()) {
      map.set(run.repo_id, run);
    }
  }
  return map;
}
