"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Filter, MousePointer2 } from "lucide-react";

import { LaneFlowCanvas, type LaneFlowSelectionRestore } from "@/components/domain/LaneFlowCanvas";
import { FlowInspector, type FlowSelection } from "@/components/domain/FlowEvidenceDrawer";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type { OperationProjectionOperation, OperationProjectionResponse } from "@/lib/api";
import { cn } from "@/lib/utils";

type OperationWorkspaceProps = {
  repoId: string;
  operationProjection: OperationProjectionResponse;
};

const STAGE_LABELS: Record<string, string> = {
  trigger: "Entry",
  resolver: "Runtime",
  capability: "Capability",
  runtime: "Runtime",
  delegation: "Agent",
  state: "State"
};

export function OperationWorkspace({ repoId, operationProjection }: OperationWorkspaceProps) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const operations = useMemo(
    () => [...(operationProjection.operations ?? [])].sort((left, right) => right.rank - left.rank),
    [operationProjection.operations]
  );
  const [filter, setFilter] = useState("");
  const [selectedOperationId, setSelectedOperationId] = useState("");
  const [selection, setSelection] = useState<FlowSelection | null>(null);
  const opFromUrl = searchParams.get("op");
  const restoreSelection = parseSelection(searchParams.get("sel"));

  useEffect(() => {
    if (operations.length === 0) return;
    const urlOperation = operations.find((operation) => operation.id === opFromUrl);
    const nextOperationId = urlOperation?.id ?? operations[0]?.id ?? "";
    setSelectedOperationId((current) => (current === nextOperationId ? current : nextOperationId));
  }, [opFromUrl, operations]);

  const selectedOperation =
    operations.find((operation) => operation.id === selectedOperationId) ?? operations[0] ?? null;

  const visibleOperations = useMemo(() => {
    const normalized = filter.trim().toLowerCase();
    if (!normalized) return operations;
    return operations.filter((operation) =>
      [operation.label, operation.summary, operation.completeness]
        .join(" ")
        .toLowerCase()
        .includes(normalized)
    );
  }, [filter, operations]);

  const replaceWorkspaceUrl = useCallback(
    (operationId: string, nextSelection: FlowSelection | null) => {
      const params = new URLSearchParams(searchParams.toString());
      if (operationId) params.set("op", operationId);
      else params.delete("op");
      if (nextSelection) params.set("sel", `${nextSelection.kind}:${nextSelection.id}`);
      else params.delete("sel");
      const queryString = params.toString();
      router.replace(queryString ? `${pathname}?${queryString}` : pathname, { scroll: false });
    },
    [pathname, router, searchParams]
  );

  const selectOperation = useCallback(
    (operationId: string) => {
      setSelectedOperationId(operationId);
      setSelection(null);
      replaceWorkspaceUrl(operationId, null);
    },
    [replaceWorkspaceUrl]
  );

  const selectCanvasItem = useCallback(
    (nextSelection: FlowSelection | null) => {
      setSelection(nextSelection);
      replaceWorkspaceUrl(selectedOperationId, nextSelection);
    },
    [replaceWorkspaceUrl, selectedOperationId]
  );

  if (operations.length === 0) {
    return (
      <Card className="hg-panel">
        <CardHeader>
          <CardTitle>Operation Workspace</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="rounded-md border border-dashed border-border bg-secondary/20 px-4 py-8 text-sm text-muted-foreground">
            No operation flows were extracted for this repository. Start a new analysis run after
            the operation-index extractor is available.
          </div>
        </CardContent>
      </Card>
    );
  }

  return (
    <section
      className="grid min-h-[640px] gap-3 xl:h-[680px] xl:grid-cols-[240px_minmax(0,1fr)_280px]"
      aria-label={`${repoId} operation workspace`}
    >
      <OperationRail
        operations={visibleOperations}
        totalCount={operations.length}
        selectedOperationId={selectedOperation?.id ?? ""}
        filter={filter}
        onFilterChange={setFilter}
        onSelectOperation={selectOperation}
      />
      <div className="min-h-[560px] min-w-0">
        <LaneFlowCanvas
          operationProjection={operationProjection}
          chrome="canvas-only"
          selectedOperationId={selectedOperation?.id}
          onSelectedOperationChange={selectOperation}
          selection={selection}
          onSelectionChange={selectCanvasItem}
          restoreSelection={restoreSelection}
        />
      </div>
      <SelectionEvidencePanel
        operation={selectedOperation}
        selection={selection}
        onClearSelection={() => selectCanvasItem(null)}
      />
    </section>
  );
}

function OperationRail({
  operations,
  totalCount,
  selectedOperationId,
  filter,
  onFilterChange,
  onSelectOperation
}: {
  operations: OperationProjectionOperation[];
  totalCount: number;
  selectedOperationId: string;
  filter: string;
  onFilterChange: (value: string) => void;
  onSelectOperation: (operationId: string) => void;
}) {
  return (
    <Card className="hg-panel flex min-h-0 flex-col overflow-hidden">
      <CardHeader className="border-b border-border bg-secondary/20 pb-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <CardTitle>Operations</CardTitle>
            <div className="mt-1 text-sm text-muted-foreground">
              Choose one behavior. Details appear in the canvas and evidence panel only.
            </div>
          </div>
          <Badge variant="secondary">{totalCount}</Badge>
        </div>
        <div className="mt-3 flex items-center gap-2 rounded-md border border-border bg-background/70 px-2">
          <Filter className="size-4 text-muted-foreground" />
          <Input
            value={filter}
            onChange={(event) => onFilterChange(event.target.value)}
            placeholder="Filter operations"
            className="h-9 border-0 bg-transparent px-0 shadow-none focus-visible:ring-0"
          />
        </div>
      </CardHeader>
      <CardContent className="hg-scrollbar min-h-0 flex-1 space-y-2 overflow-auto p-3">
        {operations.length === 0 ? (
          <div className="rounded-md border border-dashed border-border bg-secondary/20 p-3 text-sm text-muted-foreground">
            No operations match this filter.
          </div>
        ) : null}
        {operations.map((operation) => (
          <button
            key={operation.id}
            type="button"
            className={cn(
              "w-full rounded-md border border-border bg-secondary/20 p-3 text-left transition hover:border-primary/55 hover:bg-secondary/35",
              selectedOperationId === operation.id && "border-primary/80 bg-primary/[0.10]"
            )}
            onClick={() => onSelectOperation(operation.id)}
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="truncate text-sm font-semibold">{operation.label}</div>
                {selectedOperationId === operation.id ? (
                  <div
                    className="mt-1 line-clamp-1 text-xs leading-5 text-muted-foreground"
                    title={operation.summary}
                  >
                    {operation.summary}
                  </div>
                ) : null}
              </div>
              <StatusBadge status={operation.completeness} />
            </div>
            <div className="mt-2 truncate text-[11px] leading-5 text-muted-foreground">
              {operationRouteLine(operation)}
            </div>
          </button>
        ))}
      </CardContent>
    </Card>
  );
}

function SelectionEvidencePanel({
  operation,
  selection,
  onClearSelection
}: {
  operation: OperationProjectionOperation | null;
  selection: FlowSelection | null;
  onClearSelection: () => void;
}) {
  if (selection) {
    return (
      <Card className="hg-panel min-h-0 overflow-hidden">
        <FlowInspector selection={selection} onClose={onClearSelection} />
      </Card>
    );
  }

  return (
    <Card className="hg-panel flex min-h-0 flex-col overflow-hidden">
      <CardHeader className="border-b border-border bg-secondary/20">
        <div className="flex items-center gap-2">
          <MousePointer2 className="size-4 text-primary" />
          <CardTitle>Operation summary</CardTitle>
        </div>
      </CardHeader>
      <CardContent className="min-h-0 flex-1 space-y-3 overflow-auto p-4">
        {operation ? (
          <>
            <div>
              <h2 className="text-lg font-semibold">{operation.label}</h2>
              <p className="mt-2 line-clamp-3 text-sm leading-6 text-muted-foreground">
                {operation.summary}
              </p>
            </div>
            <div className="rounded-md border border-dashed border-border bg-secondary/20 p-3 text-sm leading-6 text-muted-foreground">
              Click a card or labeled edge to inspect source evidence.
            </div>
          </>
        ) : (
          <div className="rounded-md border border-dashed border-border bg-secondary/20 p-3 text-sm text-muted-foreground">
            Select an operation to inspect its flow.
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function StatusBadge({ status }: { status: string }) {
  const variant = status === "complete" ? "success" : status === "partial" ? "warning" : "muted";
  return (
    <Badge variant={variant} className="shrink-0">
      {status}
    </Badge>
  );
}

function stageBadges(operation: OperationProjectionOperation) {
  return Object.entries(operation.stage_counts ?? {})
    .filter(([, count]) => Number(count) > 0)
    .sort(([left], [right]) => stageOrder(left) - stageOrder(right))
    .slice(0, 5);
}

function operationRouteLine(operation: OperationProjectionOperation) {
  const stages = stageBadges(operation);
  if (stages.length === 0) return "No lane counts extracted yet";
  return stages.map(([stage, count]) => `${STAGE_LABELS[stage] ?? stage} ${count}`).join(" → ");
}

function stageOrder(stage: string) {
  return ["trigger", "capability", "runtime", "resolver", "delegation", "state"].indexOf(stage);
}

function parseSelection(value: string | null): LaneFlowSelectionRestore | null {
  if (!value) return null;
  const [kind, ...idParts] = value.split(":");
  const id = idParts.join(":");
  if ((kind === "node" || kind === "edge") && id) return { kind, id };
  return null;
}
