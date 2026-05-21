"use client";

import Link from "next/link";
import { useQueries } from "@tanstack/react-query";
import { ArrowRight, Copy, ExternalLink, GitBranch, ShieldCheck, X } from "lucide-react";
import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiClient, type EvidenceResponse, type OperationProjectionRelatedOperation } from "@/lib/api";
import type { FlowGroupedTarget, FlowLaneId, FlowRelationSummary } from "@/lib/flow-graph-mapper";

export type FlowSelection = {
  kind: "node" | "edge";
  id: string;
  label: string;
  itemType: string;
  confidence: number | null;
  evidenceIds: string[];
  path: string | null;
  lineStart: number | null;
  lineEnd: number | null;
  detectorId?: string | null;
  operationLabels?: string[];
  lane?: FlowLaneId;
  laneLabel?: string;
  sourceLabel?: string;
  targetLabel?: string;
  groupedTargetLabels?: string[];
  groupedTargets?: FlowGroupedTarget[];
  connectedRelations?: FlowRelationSummary[];
  supportingRelations?: FlowRelationSummary[];
  relatedOperations?: OperationProjectionRelatedOperation[];
};

type FlowInspectorProps = {
  selection: FlowSelection | null;
  onClose: () => void;
};

const MAX_EVIDENCE_FETCHES = 8;

export function FlowInspector({ selection, onClose }: FlowInspectorProps) {
  const evidenceIds = selection?.evidenceIds.slice(0, MAX_EVIDENCE_FETCHES) ?? [];
  const evidenceQueries = useQueries({
    queries: evidenceIds.map((evidenceId) => ({
      queryKey: ["flow-evidence", evidenceId],
      queryFn: () => apiClient.getEvidence(evidenceId),
      enabled: Boolean(selection)
    }))
  });

  if (!selection) {
    return (
      <aside className="hidden border-l border-border bg-card/95 xl:block">
        <div className="p-4 text-sm leading-6 text-muted-foreground">
          Select a node or edge to inspect its role, related behavior, and source-backed evidence.
        </div>
      </aside>
    );
  }

  const fetchedEvidence = dedupeEvidence(
    evidenceQueries
      .map((query) => query.data)
      .filter((evidence): evidence is EvidenceResponse => Boolean(evidence))
  );
  const loading = evidenceQueries.some((query) => query.isLoading);
  const errors = evidenceQueries.filter((query) => query.isError);

  return (
    <aside className="flex h-full min-h-0 flex-col border-t border-border bg-card/95 xl:border-l xl:border-t-0">
      <div className="border-b border-border bg-ink-soft/35 p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="text-[11px] font-semibold uppercase tracking-normal text-muted-foreground">
              Evidence inspector
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={selection.kind === "node" ? "default" : "secondary"}>
                {selection.kind}
              </Badge>
              <Badge variant="muted">{selection.itemType}</Badge>
              {selection.laneLabel ? <Badge variant="outline">{selection.laneLabel}</Badge> : null}
            </div>
            <h2 className="mt-2 text-lg font-semibold leading-6">{selection.label}</h2>
            <div className="mt-2 break-words rounded-md border border-border bg-background px-2 py-1.5 font-mono text-xs leading-5 text-muted-foreground">
              {selection.path
                ? formatLocation(selection.path, selection.lineStart, selection.lineEnd)
                : "This rendered relation is derived from grouped operation evidence."}
            </div>
          </div>
          <Button variant="ghost" size="icon" aria-label="Close inspector" onClick={onClose}>
            <X className="size-4" />
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
        <InspectorSection title="What this is">
          <p className="text-sm leading-6 text-muted-foreground">{whatThisIs(selection)}</p>
        </InspectorSection>

        <InspectorSection title="Role in this operation">
          <p className="text-sm leading-6 text-muted-foreground">{roleInOperation(selection)}</p>
          <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
            {selection.kind === "edge" ? (
              <Metric
                label="Relation confidence"
                value={
                  selection.confidence === null
                    ? "n/a"
                    : `${Math.round(selection.confidence * 100)}%`
                }
              />
            ) : null}
            <Metric label="Selected refs" value={String(selection.evidenceIds.length)} />
          </div>
        </InspectorSection>

        <ConnectedBehavior selection={selection} />

        <InspectorSection title="Evidence">
          {selection.evidenceIds.length === 0 ? (
            <div className="rounded-md border border-[hsl(var(--warning)/0.30)] bg-[hsl(var(--warning)/0.08)] p-3 text-sm text-[hsl(var(--warning))]">
              No evidence reference is attached. Treat this as a graph lead until a source-backed
              record is linked.
            </div>
          ) : null}
          {loading ? (
            <div className="text-sm text-muted-foreground">Loading evidence...</div>
          ) : null}
          {errors.length ? (
            <div className="rounded-md border border-[hsl(var(--destructive)/0.35)] bg-[hsl(var(--destructive)/0.10)] p-3 text-sm text-[hsl(var(--destructive))]">
              {errors.length} evidence record(s) could not be loaded.
            </div>
          ) : null}
          <div className="space-y-2">
            {fetchedEvidence.map((evidence, index) => (
              <EvidenceDisclosure
                key={evidence.evidence_id}
                evidence={evidence}
                initiallyOpen={index === 0}
              />
            ))}
          </div>
          {selection.evidenceIds.length > MAX_EVIDENCE_FETCHES ? (
            <div className="text-xs text-muted-foreground">
              Showing {MAX_EVIDENCE_FETCHES} of {selection.evidenceIds.length} evidence refs.
            </div>
          ) : null}
        </InspectorSection>
      </div>
    </aside>
  );
}

export const FlowEvidenceDrawer = FlowInspector;

function ConnectedBehavior({ selection }: { selection: FlowSelection }) {
  const connected = selection.connectedRelations ?? [];
  const supporting = selection.supportingRelations ?? [];
  const groupedTargets = selection.groupedTargetLabels ?? [];
  const groupedTargetDetails = selection.groupedTargets ?? [];
  const relatedOperations = selection.relatedOperations ?? [];

  return (
    <InspectorSection title="Connected behavior">
      {connected.length === 0 &&
      supporting.length === 0 &&
      groupedTargets.length === 0 &&
      relatedOperations.length === 0 ? (
        <p className="text-sm text-muted-foreground">No connected operation behavior is visible.</p>
      ) : null}
      {relatedOperations.length ? (
        <div className="space-y-2">
          <div className="text-xs font-semibold uppercase text-muted-foreground">
            Also appears in
          </div>
          {relatedOperations.slice(0, 4).map((operation) => (
            <div key={operation.operation_id} className="rounded-md border border-border bg-ink-soft/70 p-2.5">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="truncate text-sm font-medium text-foreground" title={operation.label}>
                    {operation.label}
                  </div>
                  <div className="mt-1 text-xs leading-5 text-muted-foreground">
                    {operation.summary}
                  </div>
                </div>
                <Badge variant="outline" className="shrink-0">
                  {operation.shared_count}
                </Badge>
              </div>
            </div>
          ))}
        </div>
      ) : null}
      {connected.length ? (
        <div className="space-y-2">
          {connected.slice(0, 6).map((relation) => (
            <RelationRow key={relation.id} relation={relation} />
          ))}
        </div>
      ) : null}
      {groupedTargets.length ? (
        <div className="mt-3 rounded-md border border-border bg-ink-soft/70 p-3">
          <div className="text-xs font-semibold uppercase text-muted-foreground">
            Grouped targets
          </div>
          {groupedTargetDetails.length ? (
            <div className="mt-2 space-y-2">
              {groupedTargetDetails.map((target) => (
                <div
                  key={target.id}
                  className="rounded-md border border-border bg-background/70 p-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0 truncate text-sm font-medium" title={target.label}>
                      {target.label}
                    </div>
                    <Badge variant="secondary" className="shrink-0">
                      {target.type}
                    </Badge>
                  </div>
                  {target.path ? (
                    <div className="mt-1 truncate font-mono text-xs text-muted-foreground">
                      {formatLocation(target.path, target.lineStart, target.lineEnd)}
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          ) : (
            <div className="mt-2 flex flex-wrap gap-1">
              {groupedTargets.map((target) => (
                <Badge key={target} variant="secondary">
                  {target}
                </Badge>
              ))}
            </div>
          )}
        </div>
      ) : null}
      {supporting.length ? (
        <div className="mt-3 rounded-md border border-border bg-secondary/25 p-3">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase text-muted-foreground">
            <GitBranch className="size-3.5" />
            Supporting relations
          </div>
          <div className="mt-2 space-y-2">
            {supporting.map((relation) => (
              <RelationRow key={relation.id} relation={relation} muted />
            ))}
          </div>
        </div>
      ) : null}
    </InspectorSection>
  );
}

function RelationRow({
  relation,
  muted = false
}: {
  relation: FlowRelationSummary;
  muted?: boolean;
}) {
  return (
    <div className="rounded-md border border-border bg-ink-soft/70 p-2.5">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 text-sm">
          <div className="flex min-w-0 items-center gap-2 text-foreground">
            <span className="truncate" title={relation.sourceLabel}>
              {relation.sourceLabel}
            </span>
            <ArrowRight className="size-3.5 shrink-0 text-muted-foreground" />
            <span className="truncate" title={relation.targetLabel}>
              {relation.targetLabel}
            </span>
          </div>
          <div className="mt-1 text-xs text-muted-foreground">{relation.label}</div>
        </div>
        <Badge variant={muted ? "muted" : "outline"} className="shrink-0">
          {relation.edgeType.toLowerCase()}
        </Badge>
      </div>
      <div className="mt-1 text-xs leading-5 text-muted-foreground">
        {relation.note}
        {relation.path
          ? ` ${formatLocation(relation.path, relation.lineStart, relation.lineEnd)}`
          : ""}
      </div>
    </div>
  );
}

function EvidenceDisclosure({
  evidence,
  initiallyOpen
}: {
  evidence: EvidenceResponse;
  initiallyOpen: boolean;
}) {
  const evidenceUrl = `/evidence/${encodeURIComponent(evidence.evidence_id)}`;
  return (
    <details
      className="group rounded-md border border-border bg-secondary/25 p-3"
      open={initiallyOpen}
    >
      <summary className="flex cursor-pointer list-none items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase text-muted-foreground">
            <ShieldCheck className="size-3.5 text-[hsl(var(--signal))]" />
            Source excerpt
          </div>
          <div className="mt-1 truncate text-sm font-medium" title={evidence.source_path}>
            {formatLocation(evidence.source_path, evidence.line_start, evidence.line_end)}
          </div>
          {evidence.commit_hash ? (
            <div className="mt-1 text-xs text-muted-foreground">
              commit {evidence.commit_hash.slice(0, 12)}
            </div>
          ) : null}
        </div>
        <div className="flex shrink-0 gap-1">
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label="Copy evidence link"
            onClick={(event) => {
              event.preventDefault();
              void copyEvidenceLink(evidenceUrl);
            }}
          >
            <Copy className="size-4" />
          </Button>
          <Button asChild variant="ghost" size="icon" aria-label="Open evidence">
            <Link href={evidenceUrl}>
              <ExternalLink className="size-4" />
            </Link>
          </Button>
        </div>
      </summary>
      {evidence.snippet ? (
        <pre className="mt-3 max-h-44 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-ink p-3 text-xs leading-5 text-slate-100">
          {evidence.snippet}
        </pre>
      ) : (
        <div className="mt-3 rounded-md border border-border bg-ink-soft/70 p-3 text-xs text-muted-foreground">
          No snippet stored for this evidence record.
        </div>
      )}
    </details>
  );
}

function InspectorSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-md border border-border bg-background/55 p-3">
      <h3 className="text-xs font-semibold uppercase tracking-normal text-muted-foreground">
        {title}
      </h3>
      <div className="mt-2">{children}</div>
    </section>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md border border-border bg-ink-soft/70 px-3 py-2">
      <div className="font-semibold text-foreground">{value}</div>
      <div className="mt-0.5 text-muted-foreground">{label}</div>
    </div>
  );
}

function whatThisIs(selection: FlowSelection) {
  if (selection.kind === "edge") {
    return `${selection.label} is a visible operation relation in the selected harness flow.`;
  }
  if (selection.itemType === "EntrySurfaceGroup") {
    return "This groups equivalent entry surfaces so the operation starts from one readable place.";
  }
  if (selection.itemType === "RelationGroup") {
    return "This groups repeated handoffs or state accesses that would otherwise create edge clutter.";
  }
  if (selection.itemType === "RecursiveGroup") {
    return "This group contains recursive or cyclic agent behavior. The canvas shows the dominant path; inspect grouped relations for the loop.";
  }
  if (selection.lane === "entry")
    return "This is the user-facing or runtime-facing way the harness behavior starts.";
  if (selection.lane === "capability")
    return "This is the harness capability entered by the selected operation.";
  if (selection.lane === "runtime")
    return "This is the runtime handler or hook that carries out the capability.";
  if (selection.lane === "agent")
    return "This is an agent, worker, or prompt handoff used by the runtime.";
  if (selection.lane === "state")
    return "This is a state, artifact, memory, or configuration surface touched by the operation.";
  return "This item participates in the selected harness operation.";
}

function roleInOperation(selection: FlowSelection) {
  if (selection.kind === "edge" && selection.sourceLabel && selection.targetLabel) {
    return `${selection.sourceLabel} ${selection.itemType.toLowerCase()} ${selection.targetLabel}.`;
  }
  const connected = selection.connectedRelations ?? [];
  const incoming = connected.filter((relation) => relation.targetLabel === selection.label);
  const outgoing = connected.filter((relation) => relation.sourceLabel === selection.label);
  if (incoming.length || outgoing.length) {
    const incomingText = incoming[0]
      ? `receives ${incoming[0].label} from ${incoming[0].sourceLabel}`
      : "starts this part of the flow";
    const outgoingText = outgoing[0]
      ? `then ${relationActionText(outgoing[0])}`
      : "with no visible outgoing relation";
    return `${selection.label} ${incomingText}, ${outgoingText}.`;
  }
  if (selection.groupedTargetLabels?.length) {
    return `${selection.label} represents ${selection.groupedTargetLabels.length} grouped targets.`;
  }
  return `${selection.label} is part of the selected operation's evidence-backed graph.`;
}

function relationActionText(relation: FlowRelationSummary) {
  if (relation.label === relation.targetLabel) return relation.label;
  return `${relation.label} ${relation.targetLabel}`;
}

function dedupeEvidence(evidence: EvidenceResponse[]) {
  const seen = new Set<string>();
  return evidence.filter((item) => {
    const key = [item.source_path, item.line_start, item.line_end, item.snippet?.trim() ?? ""].join(
      ":"
    );
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function formatLocation(path: string, lineStart: number | null, lineEnd: number | null) {
  if (!lineStart) return path;
  return `${path}:${lineStart}${lineEnd && lineEnd !== lineStart ? `-${lineEnd}` : ""}`;
}

async function copyEvidenceLink(path: string) {
  if (typeof window === "undefined" || !navigator.clipboard) return;
  await navigator.clipboard.writeText(`${window.location.origin}${path}`);
}
