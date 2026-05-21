"use client";

import { Handle, Position, type NodeProps } from "@xyflow/react";

import { Badge } from "@/components/ui/badge";
import type { CustomFlowNode as CustomFlowNodeType, FlowLaneId } from "@/lib/flow-graph-mapper";

const LANE_ACCENTS: Record<FlowLaneId, string> = {
  entry: "border-[hsl(var(--lane-entry)/0.42)] bg-[hsl(var(--lane-entry)/0.075)]",
  capability: "border-[hsl(var(--lane-capability)/0.42)] bg-[hsl(var(--lane-capability)/0.075)]",
  runtime: "border-[hsl(var(--lane-runtime)/0.48)] bg-[hsl(var(--lane-runtime)/0.085)]",
  agent: "border-[hsl(var(--lane-agent)/0.42)] bg-[hsl(var(--lane-agent)/0.075)]",
  state: "border-[hsl(var(--lane-state)/0.42)] bg-[hsl(var(--lane-state)/0.075)]"
};

export function CustomFlowNode({ data, selected }: NodeProps<CustomFlowNodeType>) {
  if (data.layoutRole === "relationHub") {
    const isRecursive = data.groupKind === "recursive";
    return (
      <div
        className={`hg-flow-node group relative w-[160px] rounded-md border bg-card/95 px-3 py-2 shadow-[0_1px_2px_rgba(0,0,0,0.35)] transition ${
          selected
            ? "border-primary shadow-[inset_3px_0_0_hsl(var(--primary))]"
            : isRecursive
              ? "border-[hsl(var(--signal)/0.45)]"
              : "border-border"
        }`}
      >
        <NodeHandles compact />
        <div className="text-[10px] font-semibold uppercase tracking-normal text-muted-foreground">
          {isRecursive ? "Recursive" : "Grouped"}
        </div>
        <div className="mt-1 truncate text-sm font-semibold text-foreground">{data.label}</div>
        {data.groupedTargetLabels?.length ? (
          <div className="mt-1 truncate text-[10px] text-muted-foreground">
            {data.groupedTargetLabels.slice(0, 2).join(", ")}
            {data.groupedTargetLabels.length > 2 ? ` +${data.groupedTargetLabels.length - 2}` : ""}
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <div
      className={`hg-flow-node group relative w-[180px] rounded-md border bg-card/95 px-3 py-2.5 shadow-[0_1px_2px_rgba(0,0,0,0.35)] transition ${
        selected
          ? "border-primary shadow-[inset_3px_0_0_hsl(var(--primary))]"
          : LANE_ACCENTS[data.lane]
      }`}
    >
      <NodeHandles />
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-[11px] font-semibold uppercase tracking-normal text-muted-foreground">
            {data.laneLabel}
          </div>
          <div className="mt-1 line-clamp-2 text-sm font-semibold leading-5 text-foreground">
            {data.label}
          </div>
        </div>
        <Badge variant="secondary" className="max-w-[72px] shrink-0 truncate">
          {data.entityType}
        </Badge>
      </div>
      {data.groupedTargetLabels?.length ? (
        <div className="mt-2 truncate text-[11px] text-muted-foreground">
          {data.groupedTargetLabels.join(", ")}
        </div>
      ) : null}

      <div className="mt-2 flex flex-wrap gap-1.5">
        <Badge variant={data.evidenceIds.length ? "success" : "warning"} className="text-[10px]">
          {data.evidenceIds.length} node {data.evidenceIds.length === 1 ? "ref" : "refs"}
        </Badge>
        <Badge variant="muted" className="text-[10px]">
          {data.confidence === null ? "n/a" : `${Math.round(data.confidence * 100)}%`}
        </Badge>
        {data.supportingRelations.length ? (
          <Badge variant="outline" className="text-[10px]">
            +{data.supportingRelations.length} supporting
          </Badge>
        ) : null}
      </div>
    </div>
  );
}

function NodeHandles({ compact = false }: { compact?: boolean }) {
  const targetClass = compact
    ? "!h-2 !w-2 !border !border-border !bg-background opacity-0 transition-opacity group-hover:opacity-70"
    : "!h-2.5 !w-2.5 !border !border-border !bg-background opacity-0 transition-opacity group-hover:opacity-70";
  const sourceClass = compact
    ? "!h-2 !w-2 !border !border-border !bg-primary opacity-0 transition-opacity group-hover:opacity-70"
    : "!h-2.5 !w-2.5 !border !border-border !bg-primary opacity-0 transition-opacity group-hover:opacity-70";
  return (
    <>
      <Handle
        id="activation-in"
        type="target"
        position={Position.Left}
        className={targetClass}
        style={{ top: "30%" }}
      />
      <Handle
        id="launch-in"
        type="target"
        position={Position.Left}
        className={targetClass}
        style={{ top: "50%" }}
      />
      <Handle
        id="spawn-in"
        type="target"
        position={Position.Left}
        className={targetClass}
        style={{ top: "70%" }}
      />
      <Handle
        id="state-in"
        type="target"
        position={Position.Left}
        className={targetClass}
        style={{ top: "84%" }}
      />
      <Handle
        id="prompt-in"
        type="target"
        position={Position.Left}
        className={targetClass}
        style={{ top: "16%" }}
      />
      <Handle
        id="activation-out"
        type="source"
        position={Position.Right}
        className={sourceClass}
        style={{ top: "30%" }}
      />
      <Handle
        id="launch-out"
        type="source"
        position={Position.Right}
        className={sourceClass}
        style={{ top: "50%" }}
      />
      <Handle
        id="spawn-out"
        type="source"
        position={Position.Right}
        className={sourceClass}
        style={{ top: "70%" }}
      />
      <Handle
        id="state-out"
        type="source"
        position={Position.Right}
        className={sourceClass}
        style={{ top: "84%" }}
      />
      <Handle
        id="prompt-out"
        type="source"
        position={Position.Right}
        className={sourceClass}
        style={{ top: "16%" }}
      />
    </>
  );
}
