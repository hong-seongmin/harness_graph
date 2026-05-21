"use client";

import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";

import { EvidencePanel } from "@/components/domain/EvidencePanel";
import { PageHeader } from "@/components/domain/PageHeader";
import { ErrorState, LoadingPanel } from "@/components/domain/States";
import { apiClient } from "@/lib/api";

export default function EvidencePage() {
  const params = useParams<{ evidenceId: string }>();
  const evidenceId = decodeURIComponent(params.evidenceId);
  const evidenceQuery = useQuery({
    queryKey: ["evidence", evidenceId],
    queryFn: () => apiClient.getEvidence(evidenceId)
  });

  return (
    <div>
      <PageHeader
        eyebrow="Evidence"
        title={evidenceId}
        description="Source path and line range for a report or retrieval claim."
      />
      {evidenceQuery.isLoading ? <LoadingPanel rows={4} /> : null}
      {evidenceQuery.isError ? <ErrorState message={evidenceQuery.error.message} /> : null}
      {evidenceQuery.data ? <EvidencePanel evidence={evidenceQuery.data} /> : null}
    </div>
  );
}
