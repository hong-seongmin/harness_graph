import { Suspense } from "react";

import { InvestigatePanel } from "@/components/domain/InvestigatePanel";
import { PageHeader } from "@/components/domain/PageHeader";
import { LoadingPanel } from "@/components/domain/States";

export default function InvestigatePage() {
  return (
    <div>
      <PageHeader
        eyebrow="Investigate"
        title="Investigate"
        description="Use one evidence-backed workspace for search-style evidence finding or answer-style synthesis."
      />
      <Suspense fallback={<LoadingPanel rows={4} />}>
        <InvestigatePanel />
      </Suspense>
    </div>
  );
}
