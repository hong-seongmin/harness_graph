"use client";

import Link from "next/link";
import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Clock, FileText, Network } from "lucide-react";

import { ErrorState, LoadingPanel } from "@/components/domain/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/lib/api";

const LaneFlowCanvas = dynamic(
  () => import("@/components/domain/LaneFlowCanvas").then((module) => module.LaneFlowCanvas),
  {
    ssr: false,
    loading: () => <LoadingPanel rows={6} />
  }
);

export default function RepoGraphPage() {
  const params = useParams<{ repoId: string }>();
  const repoId = decodeURIComponent(params.repoId);
  const operationProjectionQuery = useQuery({
    queryKey: ["repo-operation-projection", repoId],
    queryFn: () => apiClient.getRepoOperationProjection(repoId)
  });

  return (
    <div className="flex min-h-[calc(100vh-5rem)] flex-col">
      <div className="mb-4 flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="default">Operation Flow</Badge>
            <Badge variant="muted">Focused Flow Canvas</Badge>
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-normal text-foreground">{repoId}</h1>
          <p className="mt-1 max-w-4xl text-sm leading-6 text-muted-foreground">
            Inspect a focused operation path. The side panel explains how to read the execution flow
            without pushing the graph canvas out of view.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button asChild variant="outline" size="sm">
            <Link href={`/repos/${encodeURIComponent(repoId)}`}>
              <FileText className="size-4" />
              Dossier
            </Link>
          </Button>
          <Button asChild variant="outline" size="sm">
            <Link href={`/repos/${encodeURIComponent(repoId)}/timeline`}>
              <Clock className="size-4" />
              Timeline
            </Link>
          </Button>
          <Button asChild size="sm">
            <Link href="/search">
              <Network className="size-4" />
              Search
            </Link>
          </Button>
        </div>
      </div>

      <section className="flex-1" aria-label="Harness execution flow graph">
        {operationProjectionQuery.isLoading ? <LoadingPanel rows={6} /> : null}
        {operationProjectionQuery.isError ? (
          <ErrorState message={operationProjectionQuery.error.message} />
        ) : null}
        {operationProjectionQuery.data ? (
          <LaneFlowCanvas operationProjection={operationProjectionQuery.data} />
        ) : null}
      </section>
    </div>
  );
}
