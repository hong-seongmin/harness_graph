"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Network } from "lucide-react";

import { EvolutionTimelineWorkspace } from "@/components/domain/EvolutionTimelineWorkspace";
import { PageHeader } from "@/components/domain/PageHeader";
import { ErrorState, LoadingPanel } from "@/components/domain/States";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/lib/api";

export default function RepoTimelinePage() {
  const params = useParams<{ repoId: string }>();
  const repoId = decodeURIComponent(params.repoId);
  const evolutionLanesQuery = useQuery({
    queryKey: ["repo-evolution-lanes", repoId],
    queryFn: () => apiClient.getRepoEvolutionLanes(repoId)
  });
  const errorMessage =
    evolutionLanesQuery.error instanceof Error &&
    evolutionLanesQuery.error.message.toLowerCase() === "not found"
      ? "Timeline API route is not available from the running backend. Restart the API with make api-dev so the latest route table is loaded."
      : evolutionLanesQuery.error instanceof Error
        ? evolutionLanesQuery.error.message
        : "Timeline data could not be loaded.";

  return (
    <div>
      <PageHeader
        eyebrow="Evolution"
        title={`${repoId} Timeline`}
        description="Harness changes projected onto time tracks, stages, and source-backed impact details."
        actions={
          <Button asChild variant="outline">
            <Link href={`/repos/${encodeURIComponent(repoId)}/graph`}>
              <Network className="size-4" />
              Graph
            </Link>
          </Button>
        }
      />
      {evolutionLanesQuery.isLoading ? <LoadingPanel rows={5} /> : null}
      {evolutionLanesQuery.isError ? <ErrorState message={errorMessage} /> : null}
      {evolutionLanesQuery.data ? (
        <EvolutionTimelineWorkspace timeline={evolutionLanesQuery.data} />
      ) : null}
    </div>
  );
}
