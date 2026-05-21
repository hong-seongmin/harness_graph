import { Suspense } from "react";

import { InvestigatePanel } from "@/components/domain/InvestigatePanel";
import { PageHeader } from "@/components/domain/PageHeader";
import { LoadingPanel } from "@/components/domain/States";

export default function SearchPage() {
  return (
    <div>
      <PageHeader
        eyebrow="Investigate"
        title="Search"
        description="Find source evidence with the same adaptive retrieval planner used for answer synthesis."
      />
      <Suspense fallback={<LoadingPanel rows={5} />}>
        <InvestigatePanel initialMode="find_evidence" />
      </Suspense>
    </div>
  );
}
