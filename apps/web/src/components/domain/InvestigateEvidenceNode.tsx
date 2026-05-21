"use client";

import { Handle, Position, type NodeProps } from "@xyflow/react";

import { Badge } from "@/components/ui/badge";
import type { InvestigateEvidenceNode as InvestigateEvidenceNodeType } from "@/lib/investigate-evidence-flow";

const KIND_ACCENTS: Record<string, string> = {
  query: "border-[hsl(var(--lane-entry)/0.45)] bg-[hsl(var(--lane-entry)/0.08)]",
  claim: "border-[hsl(var(--signal)/0.45)] bg-[hsl(var(--signal)/0.08)]",
  evidence: "border-[hsl(var(--lane-state)/0.45)] bg-[hsl(var(--lane-state)/0.08)]",
  source_group: "border-[hsl(var(--lane-capability)/0.45)] bg-[hsl(var(--lane-capability)/0.08)]",
  entity: "border-[hsl(var(--lane-agent)/0.45)] bg-[hsl(var(--lane-agent)/0.08)]",
  overflow: "border-border bg-secondary/35"
};

export function InvestigateEvidenceNode({
  data,
  selected
}: NodeProps<InvestigateEvidenceNodeType>) {
  return (
    <div
      className={`group relative w-[210px] rounded-md border px-3 py-2.5 shadow-[0_1px_2px_rgba(0,0,0,0.35)] transition ${
        selected
          ? "border-primary bg-card shadow-[inset_3px_0_0_hsl(var(--primary))]"
          : `${KIND_ACCENTS[data.kind] ?? "border-border bg-card"} ${data.muted ? "opacity-70" : ""}`
      }`}
    >
      <NodeHandles />
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-[10px] font-semibold uppercase tracking-normal text-muted-foreground">
            {data.kind.replaceAll("_", " ")}
          </div>
          <div className="mt-1 line-clamp-2 text-sm font-semibold leading-5 text-foreground">
            {data.label}
          </div>
        </div>
        <Badge
          variant={data.cited ? "success" : data.kind === "overflow" ? "muted" : "secondary"}
          className="max-w-[72px] shrink-0 truncate text-[10px]"
        >
          {data.badge}
        </Badge>
      </div>
      <div className="mt-2 line-clamp-2 text-[11px] leading-4 text-muted-foreground">
        {data.caption}
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {data.evidenceIds.length ? (
          <Badge variant={data.cited ? "success" : "muted"} className="text-[10px]">
            {data.evidenceIds.length} ref{data.evidenceIds.length === 1 ? "" : "s"}
          </Badge>
        ) : null}
        {data.count > 0 ? (
          <Badge variant="outline" className="text-[10px]">
            {data.count} item{data.count === 1 ? "" : "s"}
          </Badge>
        ) : null}
      </div>
    </div>
  );
}

function NodeHandles() {
  const targetClass =
    "!h-2 !w-2 !border !border-border !bg-background opacity-0 transition-opacity group-hover:opacity-70";
  const sourceClass =
    "!h-2 !w-2 !border !border-border !bg-primary opacity-0 transition-opacity group-hover:opacity-70";
  return (
    <>
      <Handle type="target" position={Position.Left} className={targetClass} />
      <Handle type="source" position={Position.Right} className={sourceClass} />
    </>
  );
}
