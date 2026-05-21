"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  Controls,
  ReactFlow,
  type EdgeMouseHandler,
  type NodeMouseHandler,
  type NodeTypes,
  type ReactFlowInstance
} from "@xyflow/react";

import { InvestigateEvidenceNode } from "@/components/domain/InvestigateEvidenceNode";
import { Badge } from "@/components/ui/badge";
import type { InvestigateSearchResponse } from "@/lib/api";
import {
  mapInvestigateResponseToEvidenceFlow,
  type InvestigateEvidenceEdge,
  type InvestigateEvidenceFlow,
  type InvestigateEvidenceNode as InvestigateEvidenceNodeType
} from "@/lib/investigate-evidence-flow";

const nodeTypes = {
  investigateEvidence: InvestigateEvidenceNode
} satisfies NodeTypes;

type EvidenceGraphCanvasProps = {
  response: InvestigateSearchResponse;
  selectedEvidenceId: string | null;
  onEvidenceSelect: (evidenceId: string) => void;
};

export function EvidenceGraphCanvas({
  onEvidenceSelect,
  response,
  selectedEvidenceId
}: EvidenceGraphCanvasProps) {
  const [flow, setFlow] = useState<InvestigateEvidenceFlow>({
    kind: "empty",
    nodes: [],
    edges: [],
    summary: "Building evidence graph..."
  });
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState<string | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const reactFlowInstanceRef = useRef<
    ReactFlowInstance<InvestigateEvidenceNodeType, InvestigateEvidenceEdge> | null
  >(null);

  useEffect(() => {
    let active = true;
    setStatus("loading");
    setError(null);
    setSelectedNodeId(null);
    void mapInvestigateResponseToEvidenceFlow(response)
      .then((nextFlow) => {
        if (!active) return;
        setFlow(nextFlow);
        setStatus("ready");
      })
      .catch((cause: unknown) => {
        if (!active) return;
        setFlow({ kind: "empty", nodes: [], edges: [], summary: "Evidence graph failed." });
        setStatus("error");
        setError(cause instanceof Error ? cause.message : "Could not build evidence graph.");
      });
    return () => {
      active = false;
    };
  }, [response]);

  const nodes = useMemo<InvestigateEvidenceNodeType[]>(
    () =>
      flow.nodes.map((node) => ({
        ...node,
        selected:
          node.id === selectedNodeId ||
          Boolean(selectedEvidenceId && node.data.evidenceIds.includes(selectedEvidenceId))
      })),
    [flow.nodes, selectedEvidenceId, selectedNodeId]
  );

  useEffect(() => {
    if (status !== "ready" || nodes.length === 0) return;
    const frameId = window.requestAnimationFrame(() => {
      void reactFlowInstanceRef.current?.fitView({ duration: 250, padding: 0.14 });
    });
    return () => window.cancelAnimationFrame(frameId);
  }, [nodes.length, response.query, status]);

  const selectedNode = useMemo(
    () =>
      nodes.find((node) => node.id === selectedNodeId) ??
      nodes.find((node) => selectedEvidenceId && node.data.evidenceIds.includes(selectedEvidenceId)) ??
      null,
    [nodes, selectedEvidenceId, selectedNodeId]
  );

  const handleNodeClick: NodeMouseHandler<InvestigateEvidenceNodeType> = (_event, node) => {
    setSelectedNodeId(node.id);
    if (node.data.evidenceId) {
      onEvidenceSelect(node.data.evidenceId);
    }
  };

  const handleEdgeClick: EdgeMouseHandler<InvestigateEvidenceEdge> = (_event, edge) => {
    const evidenceId = edge.data?.evidenceIds[0];
    if (evidenceId) onEvidenceSelect(evidenceId);
  };

  return (
    <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_300px]">
      <div className="relative min-h-[520px] overflow-hidden rounded-md border border-border bg-ink">
        {status === "loading" ? (
          <div className="absolute inset-0 z-10 grid place-items-center bg-ink text-sm text-muted-foreground">
            Building evidence graph...
          </div>
        ) : null}
        {status === "error" ? (
          <div className="absolute inset-0 z-10 grid place-items-center bg-[hsl(var(--destructive)/0.08)] px-4 text-sm text-[hsl(var(--destructive))]">
            {error}
          </div>
        ) : null}
        {status === "ready" && nodes.length === 0 ? (
          <div className="absolute inset-0 z-10 grid place-items-center bg-ink px-4 text-center text-sm text-muted-foreground">
            No graphable evidence relationships were found. Use List view to inspect the raw evidence.
          </div>
        ) : null}
        <ReactFlow
          key={`${response.query}:${flow.kind}`}
          nodes={nodes}
          edges={flow.edges}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.14, maxZoom: 1.25 }}
          minZoom={0.25}
          maxZoom={1.7}
          onEdgeClick={handleEdgeClick}
          onInit={(instance) => {
            reactFlowInstanceRef.current = instance;
            if (nodes.length > 0) {
              void instance.fitView({ duration: 250, padding: 0.14 });
            }
          }}
          onNodeClick={handleNodeClick}
          onPaneClick={() => setSelectedNodeId(null)}
          nodesConnectable={false}
          nodesDraggable
        >
          <Background gap={22} color="#343341" />
          <Controls />
        </ReactFlow>
      </div>
      <div className="rounded-md border border-border bg-secondary/20 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={flow.kind === "relationship_path" ? "success" : "secondary"}>
            {flow.kind === "relationship_path" ? "Path graph" : "Evidence graph"}
          </Badge>
          <Badge variant="muted">
            {flow.nodes.length} nodes · {flow.edges.length} edges
          </Badge>
        </div>
        <p className="mt-3 text-sm leading-6 text-muted-foreground">{flow.summary}</p>
        {selectedNode ? (
          <div className="mt-4 rounded-md border border-border bg-background/40 p-3">
            <div className="text-xs font-semibold uppercase tracking-normal text-muted-foreground">
              Selected node
            </div>
            <div className="mt-1 text-sm font-semibold">{selectedNode.data.label}</div>
            <div className="mt-2 text-xs leading-5 text-muted-foreground">
              {selectedNode.data.caption}
            </div>
            {selectedNode.data.preview ? (
              <p className="mt-2 line-clamp-4 text-xs leading-5">{selectedNode.data.preview}</p>
            ) : null}
            {selectedNode.data.evidenceIds.length ? (
              <div className="mt-3 flex flex-wrap gap-1">
                {selectedNode.data.evidenceIds.slice(0, 6).map((evidenceId) => (
                  <button
                    className="rounded border border-[hsl(var(--signal)/0.45)] px-1.5 py-0.5 text-[11px] text-[hsl(var(--signal))]"
                    key={evidenceId}
                    onClick={() => onEvidenceSelect(evidenceId)}
                    type="button"
                  >
                    {evidenceId.slice(0, 8)}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        ) : (
          <p className="mt-4 text-xs leading-5 text-muted-foreground">
            Select a node to inspect the claim, evidence record, source surface, or GraphRAG path
            entity behind it.
          </p>
        )}
      </div>
    </div>
  );
}
