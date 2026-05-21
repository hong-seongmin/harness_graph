"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  applyNodeChanges,
  Background,
  Controls,
  Panel,
  ReactFlow,
  type EdgeMouseHandler,
  type NodeChange,
  type NodeMouseHandler,
  type NodeTypes,
  type ReactFlowInstance
} from "@xyflow/react";
import { AlertTriangle, ArrowRight, Search } from "lucide-react";

import { CustomFlowNode } from "@/components/domain/CustomFlowNode";
import { FlowInspector, type FlowSelection } from "@/components/domain/FlowEvidenceDrawer";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import type {
  OperationProjectionOperation,
  OperationProjectionRelatedOperation,
  OperationProjectionResponse
} from "@/lib/api";
import {
  type CustomFlowEdge,
  type CustomFlowNode as HarnessFlowNode,
  type FlowLaneId,
  type FlowRelationSummary
} from "@/lib/flow-graph-mapper";
import { mapOperationProjectionToFlow } from "@/lib/operation-projection-flow";
import { cn } from "@/lib/utils";

const nodeTypes = {
  harnessFlow: CustomFlowNode
} satisfies NodeTypes;

const LANE_ORDER: FlowLaneId[] = ["entry", "capability", "runtime", "agent", "state"];

const LANE_COPY: Record<FlowLaneId, { label: string; caption: string }> = {
  entry: { label: "Entry", caption: "command, hook, plugin surface" },
  capability: { label: "Capability", caption: "skill, workflow, phase" },
  runtime: { label: "Runtime", caption: "handler, operation, hook" },
  agent: { label: "Agent", caption: "role or prompt handoff" },
  state: { label: "State", caption: "artifact, memory, config" }
};

type FlowLayoutState =
  | { status: "idle" | "loading"; nodes: HarnessFlowNode[]; edges: CustomFlowEdge[]; error: null }
  | { status: "ready"; nodes: HarnessFlowNode[]; edges: CustomFlowEdge[]; error: null }
  | { status: "error"; nodes: HarnessFlowNode[]; edges: CustomFlowEdge[]; error: string };

export type LaneFlowSelectionRestore = {
  kind: "node" | "edge";
  id: string;
};

export type LaneFlowCanvasProps = {
  operationProjection: OperationProjectionResponse;
  chrome?: "standalone" | "canvas-only";
  selectedOperationId?: string;
  onSelectedOperationChange?: (operationId: string) => void;
  selection?: FlowSelection | null;
  onSelectionChange?: (selection: FlowSelection | null) => void;
  restoreSelection?: LaneFlowSelectionRestore | null;
};

export function LaneFlowCanvas({
  operationProjection,
  chrome = "standalone",
  selectedOperationId,
  onSelectedOperationChange,
  selection,
  onSelectionChange,
  restoreSelection = null
}: LaneFlowCanvasProps) {
  const operations = useMemo(
    () => [...(operationProjection.operations ?? [])].sort((left, right) => right.rank - left.rank),
    [operationProjection.operations]
  );
  const [query, setQuery] = useState("");
  const [internalSelectedOperationId, setInternalSelectedOperationId] = useState(
    operations[0]?.id ?? ""
  );
  const [layout, setLayout] = useState<FlowLayoutState>({
    status: "idle",
    nodes: [],
    edges: [],
    error: null
  });
  const [flowNodes, setFlowNodes] = useState<HarnessFlowNode[]>([]);
  const [internalSelection, setInternalSelection] = useState<FlowSelection | null>(null);
  const [appliedRestoreKey, setAppliedRestoreKey] = useState("");
  const [guideOpen, setGuideOpen] = useState(false);
  const reactFlowInstanceRef = useRef<ReactFlowInstance<HarnessFlowNode, CustomFlowEdge> | null>(
    null
  );
  const selectionControlled = selection !== undefined;
  const operationControlled = selectedOperationId !== undefined;
  const resolvedSelectedOperationId = selectedOperationId ?? internalSelectedOperationId;
  const resolvedSelection = selectionControlled ? selection : internalSelection;
  const standalone = chrome === "standalone";

  const setSelectedOperationIdState = useCallback(
    (operationId: string) => {
      if (!operationControlled) {
        setInternalSelectedOperationId(operationId);
      }
      onSelectedOperationChange?.(operationId);
    },
    [onSelectedOperationChange, operationControlled]
  );

  const setSelectionState = useCallback(
    (nextSelection: FlowSelection | null) => {
      if (!selectionControlled) {
        setInternalSelection(nextSelection);
      }
      onSelectionChange?.(nextSelection);
    },
    [onSelectionChange, selectionControlled]
  );
  const setSelectionStateRef = useRef(setSelectionState);

  useEffect(() => {
    setSelectionStateRef.current = setSelectionState;
  }, [setSelectionState]);

  useEffect(() => {
    if (operations.length === 0) return;
    if (
      !resolvedSelectedOperationId ||
      !operations.some((operation) => operation.id === resolvedSelectedOperationId)
    ) {
      setSelectedOperationIdState(operations[0]?.id ?? "");
    }
  }, [operations, resolvedSelectedOperationId, setSelectedOperationIdState]);

  const selectedOperation = useMemo(
    () =>
      operations.find((operation) => operation.id === resolvedSelectedOperationId) ??
      operations[0] ??
      null,
    [operations, resolvedSelectedOperationId]
  );

  useEffect(() => {
    if (!selectedOperation) {
      setFlowNodes([]);
      setLayout({ status: "ready", nodes: [], edges: [], error: null });
      return;
    }

    let active = true;
    setSelectionStateRef.current(null);
    setFlowNodes([]);
    setLayout({ status: "loading", nodes: [], edges: [], error: null });

    void mapOperationProjectionToFlow(selectedOperation)
      .then((result) => {
        if (!active) return;
        setFlowNodes(result.nodes);
        setLayout({ status: "ready", nodes: result.nodes, edges: result.edges, error: null });
      })
      .catch((error: unknown) => {
        if (!active) return;
        setFlowNodes([]);
        setLayout({
          status: "error",
          nodes: [],
          edges: [],
          error: error instanceof Error ? error.message : "Could not lay out graph."
        });
      });

    return () => {
      active = false;
    };
  }, [selectedOperation]);

  useEffect(() => {
    setFlowNodes(layout.nodes);
  }, [layout.nodes]);

  useEffect(() => {
    const restoreKey = restoreSelection
      ? `${selectedOperation?.id ?? ""}:${restoreSelection.kind}:${restoreSelection.id}`
      : "";
    if (!restoreSelection || !selectedOperation || layout.status !== "ready") return;
    if (resolvedSelection || appliedRestoreKey === restoreKey) return;
    const restored =
      restoreSelection.kind === "node"
        ? layout.nodes
            .filter((node) => node.id === restoreSelection.id)
            .map((node) => selectionFromNode(node, layout.edges, selectedOperation))[0]
        : layout.edges
            .filter((edge) => edge.id === restoreSelection.id)
            .map((edge) => selectionFromEdge(edge))[0];
    setAppliedRestoreKey(restoreKey);
    if (restored) {
      setSelectionState(restored);
    }
  }, [
    appliedRestoreKey,
    layout,
    resolvedSelection,
    restoreSelection,
    selectedOperation,
    setSelectionState
  ]);

  const handleNodesChange = useCallback((changes: NodeChange<HarnessFlowNode>[]) => {
    setFlowNodes((currentNodes) => applyNodeChanges(changes, currentNodes));
  }, []);

  const visibleOperations = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    if (!normalizedQuery) return operations;
    return operations.filter((operation) =>
      [operation.label, operation.summary, operation.completeness]
        .join(" ")
        .toLowerCase()
        .includes(normalizedQuery)
    );
  }, [operations, query]);

  const laneCounts = useMemo(() => countByLane(layout.nodes), [layout.nodes]);
  const operationMetrics = selectedOperation ? summarizeOperation(selectedOperation) : null;
  const selectedOperationRank = selectedOperation
    ? operations.findIndex((operation) => operation.id === selectedOperation.id) + 1
    : 0;
  const fitViewOptions = useMemo(
    () => ({
      padding: flowNodes.length <= 8 ? 0.06 : 0.1,
      maxZoom: flowNodes.length <= 8 ? 1.35 : 1.05
    }),
    [flowNodes.length]
  );

  useEffect(() => {
    if (layout.status !== "ready" || flowNodes.length === 0) return;
    const schedule =
      typeof window.requestAnimationFrame === "function"
        ? window.requestAnimationFrame
        : (callback: FrameRequestCallback) => window.setTimeout(callback, 0);
    const cancel =
      typeof window.cancelAnimationFrame === "function"
        ? window.cancelAnimationFrame
        : (id: number) => window.clearTimeout(id);
    const frameId = schedule(() => {
      void reactFlowInstanceRef.current?.fitView({ ...fitViewOptions, duration: 300 });
    });
    return () => cancel(frameId);
  }, [fitViewOptions, flowNodes.length, layout.status, selectedOperation?.id]);

  const handleNodeClick: NodeMouseHandler<HarnessFlowNode> = (_event, node) => {
    setSelectionState(selectionFromNode(node, layout.edges, selectedOperation));
  };

  const handleEdgeClick: EdgeMouseHandler<CustomFlowEdge> = (_event, edge) => {
    setSelectionState(selectionFromEdge(edge));
  };

  if (operations.length === 0) {
    return (
      <div className="grid h-[calc(100vh-16rem)] min-h-[560px] place-items-center rounded-md border border-border bg-ink px-4 text-center text-sm text-muted-foreground">
        No operation flows were extracted for this repository. Run analysis again after the
        operation-index extractor is enabled.
      </div>
    );
  }

  return (
    <div
      className={cn(
        "overflow-hidden rounded-md border border-border bg-ink",
        standalone
          ? "grid h-[calc(100vh-13rem)] min-h-[620px] grid-rows-[minmax(0,260px)_minmax(420px,1fr)] xl:grid-cols-[300px_minmax(0,1fr)] xl:grid-rows-1"
          : "flex h-full min-h-[560px] flex-col"
      )}
    >
      {standalone ? (
        <aside className="min-h-0 overflow-y-auto border-b border-border bg-card/95 p-3 xl:border-b-0 xl:border-r">
          <OperationFlowGuide open={guideOpen} onToggle={() => setGuideOpen((value) => !value)} />
          {selectedOperation ? (
            <div className="mt-3 space-y-3">
              <div className="space-y-2">
                <Select
                  value={selectedOperation.id}
                  onChange={(event) => setSelectedOperationIdState(event.target.value)}
                  aria-label="Select operation"
                >
                  {operationSelectOptions(selectedOperation, visibleOperations, operations).map(
                    (operation) => (
                      <option key={operation.id} value={operation.id}>
                        {operationOptionLabel(operation)}
                      </option>
                    )
                  )}
                </Select>
                <div className="flex items-center gap-2 rounded-md border border-border bg-ink-soft/80 px-2">
                  <Search className="size-4 text-muted-foreground" />
                  <Input
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder="Filter operations"
                    className="h-9 border-0 bg-transparent px-0 shadow-none focus-visible:ring-0"
                  />
                </div>
              </div>

              <div className="space-y-2 border-t border-border pt-3">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge
                    variant={selectedOperation.completeness === "complete" ? "default" : "muted"}
                  >
                    {selectedOperation.completeness}
                  </Badge>
                  <Badge variant="outline">
                    {Math.round(selectedOperation.confidence * 100)}% confidence
                  </Badge>
                </div>
                <h2 className="text-lg font-semibold leading-6">{selectedOperation.label}</h2>
                <div className="text-xs font-medium leading-5 text-[hsl(var(--signal))]">
                  {operationRankReason(selectedOperation, selectedOperationRank, operations.length)}
                </div>
              </div>

              <OperationInsight operation={selectedOperation} />
              <RouteRail laneCounts={laneCounts} operation={selectedOperation} />
              <ConfidenceDetails operation={selectedOperation} />
              <ProjectionDetails
                operationProjection={operationProjection}
                visibleNodeCount={layout.nodes.length}
                causalEdgeCount={layout.edges.length}
                evidenceCount={operationMetrics?.evidenceCount ?? 0}
                warningCount={selectedOperation.warnings?.length ?? 0}
              />

              <RelatedOperations
                operation={selectedOperation}
                onSelectOperation={setSelectedOperationIdState}
              />
            </div>
          ) : null}

          {selectedOperation?.warnings?.length ? (
            <div className="mt-3 flex items-start gap-2 rounded-md border border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.08)] px-3 py-2 text-xs text-[hsl(var(--warning))]">
              <AlertTriangle className="mt-0.5 size-4 shrink-0" />
              <div>{selectedOperation.warnings[0]}</div>
            </div>
          ) : null}
        </aside>
      ) : null}

      <div
        role="region"
        aria-label="Operation flow canvas"
        className={cn("relative min-h-0", standalone ? "min-h-[420px]" : "flex-1")}
      >
        <div className="absolute inset-0">
          {layout.status === "loading" || layout.status === "idle" ? (
            <div className="absolute inset-0 z-10 grid place-items-center bg-ink text-sm text-muted-foreground">
              Building focused operation layout...
            </div>
          ) : null}
          {layout.status === "error" ? (
            <div className="absolute inset-0 z-10 grid place-items-center bg-[hsl(var(--destructive)/0.08)] px-4 text-sm text-[hsl(var(--destructive))]">
              {layout.error}
            </div>
          ) : null}
          {layout.status === "ready" && layout.nodes.length === 0 ? (
            <div className="absolute inset-0 z-10 grid place-items-center bg-ink px-4 text-center text-sm text-muted-foreground">
              This operation has no semantic execution edges. MENTIONS and SUPPORTED_BY relations
              are hidden by design, so this view stays focused on execution causality.
            </div>
          ) : null}
          <ReactFlow
            key={selectedOperation?.id ?? "empty-operation"}
            nodes={flowNodes}
            edges={layout.edges}
            nodeTypes={nodeTypes}
            fitView
            fitViewOptions={fitViewOptions}
            minZoom={0.25}
            maxZoom={1.8}
            onInit={(instance) => {
              reactFlowInstanceRef.current = instance;
              if (layout.status === "ready" && flowNodes.length > 0) {
                void instance.fitView({ ...fitViewOptions, duration: 300 });
              }
            }}
            onNodeClick={handleNodeClick}
            onNodesChange={handleNodesChange}
            onEdgeClick={handleEdgeClick}
            onPaneClick={() => setSelectionState(null)}
            nodesConnectable={false}
            nodesDraggable
            edgesFocusable
          >
            <Background gap={22} color="#343341" />
            <Controls />
            <Panel position="top-left" className="!m-3">
              <CanvasGuide laneCounts={laneCounts} />
            </Panel>
          </ReactFlow>
        </div>

        {standalone && resolvedSelection ? (
          <div className="absolute inset-x-3 bottom-3 z-20 max-h-[72%] overflow-hidden rounded-md border border-border shadow-[0_18px_50px_rgba(0,0,0,0.42)] xl:inset-x-auto xl:inset-y-0 xl:right-0 xl:max-h-none xl:w-[420px] xl:rounded-none xl:border-y-0 xl:border-r-0">
            <FlowInspector selection={resolvedSelection} onClose={() => setSelectionState(null)} />
          </div>
        ) : null}
      </div>
    </div>
  );
}

function selectionFromNode(
  node: HarnessFlowNode,
  edges: CustomFlowEdge[],
  operation: OperationProjectionOperation | null
): FlowSelection {
  return {
    kind: "node",
    id: node.id,
    label: node.data.label,
    itemType: node.data.entityType,
    confidence: node.data.confidence,
    evidenceIds: node.data.evidenceIds,
    path: node.data.path,
    lineStart: node.data.lineStart,
    lineEnd: node.data.lineEnd,
    operationLabels: node.data.operationLabels,
    lane: node.data.lane,
    laneLabel: node.data.laneLabel,
    groupedTargetLabels: node.data.groupedTargetLabels,
    groupedTargets: node.data.groupedTargets,
    connectedRelations: connectedRelationsForNode(node.id, edges),
    supportingRelations: node.data.supportingRelations,
    relatedOperations: relatedOperationsForNode(node.id, operation)
  };
}

function selectionFromEdge(edge: CustomFlowEdge): FlowSelection {
  const relationLabel = edge.data?.label ?? edge.label?.toString() ?? edge.id;
  return {
    kind: "edge",
    id: edge.id,
    label:
      edge.data?.sourceLabel && edge.data?.targetLabel
        ? `${edge.data.sourceLabel} -> ${edge.data.targetLabel}`
        : relationLabel,
    itemType: edge.data?.edgeType ?? "relation",
    confidence: edge.data?.confidence ?? null,
    evidenceIds: edge.data?.evidenceIds ?? [],
    path: edge.data?.path ?? null,
    lineStart: edge.data?.lineStart ?? null,
    lineEnd: edge.data?.lineEnd ?? null,
    detectorId: edge.data?.detectorId ?? null,
    sourceLabel: edge.data?.sourceLabel,
    targetLabel: edge.data?.targetLabel,
    connectedRelations: visibleRelationForEdge(edge)
  };
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md border border-border bg-secondary/25 px-3 py-2">
      <div className="font-semibold text-foreground">{value}</div>
      <div className="mt-0.5 text-muted-foreground">{label}</div>
    </div>
  );
}

function OperationInsight({ operation }: { operation: OperationProjectionOperation }) {
  const interpretation = operation.interpretation;
  if (!interpretation?.summary) return null;
  const rankSummary = operationRankSignalSummary(operation);
  return (
    <div className="border-t border-border pt-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="outline">{interpretation.shape}</Badge>
        <span className="text-xs font-semibold uppercase text-[hsl(var(--signal))]">
          Operation insight
        </span>
      </div>
      <p className="mt-2 text-sm leading-5 text-foreground">{interpretation.summary}</p>
      {rankSummary ? (
        <div className="mt-2 text-xs leading-5 text-muted-foreground" title={rankSummary.detail}>
          {rankSummary.label}
        </div>
      ) : null}
    </div>
  );
}

function operationRankSignalSummary(operation: OperationProjectionOperation) {
  const signals = operation.interpretation?.signals ?? [];
  const values = signals.slice(0, 3).map((signal) => ({
    label: signal.label.replace(/\s+rank$/i, ""),
    value: compactRankValue(signal.value),
    detail: signal.detail
  }));
  if (values.length === 0) return null;
  return {
    label: `Ranks: ${values.map((item) => `${item.label} ${item.value}`).join(" · ")}`,
    detail: values.map((item) => `${item.label}: ${item.detail}`).join("\n")
  };
}

function ConfidenceDetails({ operation }: { operation: OperationProjectionOperation }) {
  const breakdown = operation.confidence_breakdown;
  if (!breakdown) return null;
  return (
    <details className="rounded-md border border-border bg-secondary/20 p-3 text-sm">
      <summary className="cursor-pointer text-xs font-semibold uppercase text-muted-foreground">
        Confidence details
      </summary>
      <div className="mt-3 grid gap-3">
        <div>
          <div className="text-2xl font-semibold text-foreground">
            {Math.round(breakdown.score * 100)}%
          </div>
          <div className="mt-1 text-xs leading-5 text-muted-foreground">
            Method: {humanizeToken(breakdown.method)}
          </div>
          <div className="mt-1 text-xs leading-5 text-muted-foreground">
            Visible edge average:{" "}
            {breakdown.visible_edge_average === null
              ? "n/a"
              : `${Math.round(breakdown.visible_edge_average * 100)}%`}
          </div>
        </div>
        <div className="space-y-2">
          <div className="grid gap-1.5">
            {breakdown.lanes.map((lane) => (
              <div key={lane.id} className="rounded border border-border bg-background/70 px-2 py-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-foreground">{lane.label}</span>
                  <Badge variant={lane.status === "detected" ? "secondary" : "muted"}>
                    {lane.count}
                  </Badge>
                </div>
                <div className="mt-1 text-[11px] leading-4 text-muted-foreground">
                  {lane.status} · {lane.detail}
                </div>
              </div>
            ))}
          </div>
          {breakdown.low_confidence_edges.length ? (
            <div className="rounded border border-[hsl(var(--warning)/0.30)] bg-[hsl(var(--warning)/0.08)] p-2 text-xs text-[hsl(var(--warning))]">
              Lower-confidence relation: {breakdown.low_confidence_edges[0].source_label} →{" "}
              {breakdown.low_confidence_edges[0].target_label} (
              {Math.round(breakdown.low_confidence_edges[0].confidence * 100)}%)
            </div>
          ) : null}
          <div className="space-y-1 text-xs leading-5 text-muted-foreground">
            {breakdown.notes.map((note) => (
              <p key={note}>{note}</p>
            ))}
            <p>Complete when: {breakdown.complete_when}</p>
          </div>
        </div>
      </div>
    </details>
  );
}

function RelatedOperations({
  operation,
  onSelectOperation
}: {
  operation: OperationProjectionOperation;
  onSelectOperation: (operationId: string) => void;
}) {
  const related = operation.related_operations ?? [];
  if (related.length === 0) return null;
  return (
    <div className="rounded-md border border-border bg-secondary/20 p-3">
      <div className="text-xs font-semibold uppercase text-muted-foreground">
        Related operations
      </div>
      <div className="mt-2 space-y-1.5">
        {related.slice(0, 3).map((item) => (
          <button
            key={item.operation_id}
            type="button"
            className="w-full rounded border border-border bg-background/70 px-2 py-1.5 text-left text-xs hover:border-[hsl(var(--signal)/0.55)]"
            onClick={() => onSelectOperation(item.operation_id)}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="truncate font-medium text-foreground">{item.label}</span>
              <Badge variant="outline">{item.shared_count}</Badge>
            </div>
            <div className="mt-0.5 truncate text-muted-foreground">{item.summary}</div>
          </button>
        ))}
      </div>
    </div>
  );
}

function OperationFlowGuide({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  return (
    <div className="rounded-md border border-border bg-secondary/20 p-3">
      <button
        type="button"
        className="flex w-full items-center justify-between gap-3 text-left"
        onClick={onToggle}
      >
        <span className="text-xs font-semibold uppercase text-[hsl(var(--signal))]">
          How to read this operation flow
        </span>
        <span className="text-xs text-muted-foreground">{open ? "Hide" : "Show"}</span>
      </button>
      {open ? (
        <div className="mt-3 grid gap-2 text-sm leading-6 text-muted-foreground">
          <p>
            Read left to right: ENTRY starts behavior, CAPABILITY names the skill or workflow,
            RUNTIME executes it, AGENT shows delegated workers or prompts, and STATE shows durable
            files or config.
          </p>
          <p>
            Grouped nodes hide repeated fanout such as spawned agents or state access. Click a group
            to inspect hidden targets and source evidence.
          </p>
          <p>
            Every relation is an evidence lead. Open the inspector before turning a graph edge into
            an architectural claim.
          </p>
        </div>
      ) : null}
    </div>
  );
}

function ProjectionDetails({
  operationProjection,
  visibleNodeCount,
  causalEdgeCount,
  evidenceCount,
  warningCount
}: {
  operationProjection: OperationProjectionResponse;
  visibleNodeCount: number;
  causalEdgeCount: number;
  evidenceCount: number;
  warningCount: number;
}) {
  return (
    <details className="rounded-md border border-border bg-secondary/20 p-3 text-sm">
      <summary className="cursor-pointer text-xs font-semibold uppercase text-muted-foreground">
        Projection details
      </summary>
      <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
        <Metric label="visible nodes" value={String(visibleNodeCount)} />
        <Metric label="causal edges" value={String(causalEdgeCount)} />
        <Metric label="evidence refs" value={String(evidenceCount)} />
        <Metric label="warnings" value={String(warningCount)} />
      </div>
      <div className="mt-3 space-y-1 text-[11px] leading-4 text-muted-foreground">
        <div>{operationProjection.source ?? "unknown-source"}</div>
        <div>{operationProjection.policy_version ?? "operation-projection.unknown"}</div>
      </div>
    </details>
  );
}

function RouteRail({
  laneCounts,
  operation
}: {
  laneCounts: Record<FlowLaneId, number>;
  operation: OperationProjectionOperation;
}) {
  const stateRank = operation.interpretation?.signals?.find((signal) => signal.id === "state_rank");
  return (
    <div className="border-t border-border pt-3">
      <div className="text-xs font-semibold uppercase text-muted-foreground">Lane counts</div>
      <div className="mt-2 space-y-1.5">
        {LANE_ORDER.map((lane) => (
          <div
            key={lane}
            className="flex items-center justify-between gap-3 rounded-md border border-border bg-secondary/25 px-2.5 py-1.5"
            title={LANE_COPY[lane].caption}
          >
            <span className="text-[11px] font-semibold uppercase text-muted-foreground">
              {LANE_COPY[lane].label}
            </span>
            <div className="flex items-center gap-2">
              {lane === "state" && stateRank ? (
                <span className="text-[11px] text-muted-foreground">
                  {compactRankValue(stateRank.value)}
                </span>
              ) : null}
              <Badge variant="secondary">{laneCounts[lane] ?? 0}</Badge>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function CanvasGuide({ laneCounts }: { laneCounts: Record<FlowLaneId, number> }) {
  return (
    <div className="max-w-xl rounded-md border border-border bg-card/95 p-2.5 text-[11px] shadow-[0_1px_2px_rgba(0,0,0,0.35)] backdrop-blur">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground">
        <span className="font-semibold uppercase text-foreground">Execution route</span>
        {LANE_ORDER.map((lane, index) => (
          <div key={lane} className="flex items-center gap-2">
            <span>
              {LANE_COPY[lane].label}
              <span className="ml-1 text-foreground">{laneCounts[lane] ?? 0}</span>
            </span>
            {index < LANE_ORDER.length - 1 ? <ArrowRight className="size-3" /> : null}
          </div>
        ))}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-3 text-muted-foreground">
        <span>Drag nodes to untangle a local path.</span>
        <span className="inline-flex items-center gap-1">
          <span className="h-px w-6 bg-primary" /> direct
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-px w-6 border-t border-dashed border-primary" /> grouped
        </span>
      </div>
    </div>
  );
}

function summarizeOperation(operation: OperationProjectionOperation) {
  return {
    edgeCount: (operation.edges ?? []).length + (operation.groups ?? []).length,
    evidenceCount: new Set([
      ...(operation.evidence_ids ?? []),
      ...(operation.nodes ?? []).flatMap((item) => item.evidence_ids ?? []),
      ...(operation.edges ?? []).flatMap((edge) => edge.evidence_ids ?? []),
      ...(operation.groups ?? []).flatMap((group) => group.evidence_ids ?? []),
      ...(operation.recursive_groups ?? []).flatMap((group) => group.evidence_ids ?? [])
    ]).size
  };
}

function operationSelectOptions(
  selectedOperation: OperationProjectionOperation,
  visibleOperations: OperationProjectionOperation[],
  operations: OperationProjectionOperation[]
) {
  const options = visibleOperations.length ? visibleOperations : operations;
  if (options.some((operation) => operation.id === selectedOperation.id)) return options;
  return [selectedOperation, ...options];
}

function operationRankReason(
  operation: OperationProjectionOperation,
  rank: number,
  operationCount: number
) {
  const rankText = rank > 0 ? `rank ${rank} of ${operationCount}` : `one of ${operationCount}`;
  if (rank === 1 && operation.completeness === "complete") {
    return `Showing ${rankText}: highest-ranked complete entry-to-state flow.`;
  }
  return `Showing ${rankText}: ranked by confidence, relation specificity, lane coverage, and evidence.`;
}

function operationOptionLabel(operation: OperationProjectionOperation) {
  return operation.label;
}

function relatedOperationsForNode(
  nodeId: string,
  operation: OperationProjectionOperation | null
): OperationProjectionRelatedOperation[] {
  if (!operation) return [];
  return (operation.related_operations ?? []).filter((related) =>
    related.shared_items.some((item) => item.id === nodeId)
  );
}

function humanizeToken(value: string) {
  return value.replace(/_/g, " ");
}

function compactRankValue(value: string) {
  const match = value.match(/^#(\d+)\s+of\s+(\d+)$/i);
  return match ? `#${match[1]}/${match[2]}` : value;
}

function connectedRelationsForNode(nodeId: string, edges: CustomFlowEdge[]) {
  return edges
    .filter((edge) => edge.source === nodeId || edge.target === nodeId)
    .map((edge) => relationSummaryFromEdge(edge, "Visible relation in the operation canvas."))
    .filter((relation): relation is FlowRelationSummary => Boolean(relation));
}

function visibleRelationForEdge(edge: CustomFlowEdge) {
  const relation = relationSummaryFromEdge(edge, "Visible relation in the operation canvas.");
  return relation ? [relation] : [];
}

function relationSummaryFromEdge(edge: CustomFlowEdge, note: string): FlowRelationSummary | null {
  const data = edge.data;
  if (!data) return null;
  return {
    id: edge.id,
    edgeType: data.edgeType,
    label: data.label,
    sourceLabel: data.sourceLabel ?? edge.source,
    targetLabel: data.targetLabel ?? edge.target,
    confidence: data.confidence,
    detectorId: data.detectorId,
    path: data.path,
    lineStart: data.lineStart,
    lineEnd: data.lineEnd,
    evidenceIds: data.evidenceIds,
    note
  };
}

function countByLane(nodes: HarnessFlowNode[]) {
  return nodes.reduce<Record<FlowLaneId, number>>(
    (counts, node) => {
      if (node.data.layoutRole === "relationHub" || node.data.entityType === "EntrySurfaceGroup") {
        counts[node.data.lane] += Math.max(1, node.data.groupedTargetLabels?.length ?? 1);
      } else {
        counts[node.data.lane] += 1;
      }
      return counts;
    },
    { entry: 0, capability: 0, runtime: 0, agent: 0, state: 0 }
  );
}
