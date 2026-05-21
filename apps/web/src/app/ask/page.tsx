import { Suspense } from "react";

import { InvestigatePanel } from "@/components/domain/InvestigatePanel";
import { PageHeader } from "@/components/domain/PageHeader";
import { LoadingPanel } from "@/components/domain/States";

export default function AskPage() {
  return (
    <div>
      <PageHeader
        eyebrow="Q&A"
        title="Ask"
        description="Ask evidence-backed questions using the same adaptive retrieval planner as search."
      />
      <Suspense fallback={<LoadingPanel rows={3} />}>
        <InvestigatePanel initialMode="answer" />
      </Suspense>
    </div>
  );
}
