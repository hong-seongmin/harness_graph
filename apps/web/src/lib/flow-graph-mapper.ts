import { MarkerType, Position, type Edge, type Node } from "@xyflow/react";
import ELK, { type ElkNode } from "elkjs/lib/elk.bundled.js";

import type {
  OperationMapEdge,
  OperationMapNode,
  OperationMapOperation,
  OperationMapOperationItem,
  OperationMapResponse,
  OperationMapTraceEdge
} from "@/lib/api";

export const SEMANTIC_OPERATION_EDGES = [
  "REGISTERS",
  "ROUTES_KEYWORD_TO",
  "ACTIVATES",
  "IMPLEMENTS",
  "LAUNCHES",
  "HANDLES_EVENT",
  "INJECTS_CONTEXT",
  "DISPATCHES",
  "INVOKES_SKILL",
  "HANDOFFS_TO_AGENT",
  "SPAWNS",
  "USES_PROMPT_TEMPLATE",
  "READS_STATE",
  "WRITES_STATE"
] as const;

export type SemanticOperationEdgeType = (typeof SEMANTIC_OPERATION_EDGES)[number];
export type FlowLaneId = "entry" | "capability" | "runtime" | "agent" | "state";
export type FlowEdgeDisplayRole =
  | "primary"
  | "direct_fanout"
  | "fanout"
  | "recursive_group"
  | "supporting";

export type FlowRelationSummary = {
  id: string;
  edgeType: SemanticOperationEdgeType;
  label: string;
  sourceLabel: string;
  targetLabel: string;
  confidence: number | null;
  detectorId: string | null;
  path: string | null;
  lineStart: number | null;
  lineEnd: number | null;
  evidenceIds: string[];
  note: string;
};

export type FlowGroupedTarget = {
  id: string;
  type: string;
  label: string;
  path: string | null;
  lineStart: number | null;
  lineEnd: number | null;
  evidenceIds: string[];
};

export type CustomFlowNodeData = {
  label: string;
  entityType: string;
  lane: FlowLaneId;
  laneLabel: string;
  layoutRole: "entity" | "relationHub";
  groupKind?: "fanout" | "recursive";
  sourceLane?: FlowLaneId;
  targetLane?: FlowLaneId;
  path: string | null;
  lineStart: number | null;
  lineEnd: number | null;
  confidence: number | null;
  evidenceIds: string[];
  operationIds: string[];
  operationLabels: string[];
  incomingCount: number;
  outgoingCount: number;
  relationVerbs: string[];
  groupedTargetLabels?: string[];
  groupedTargets?: FlowGroupedTarget[];
  supportingRelations: FlowRelationSummary[];
};

export type CustomFlowEdgeData = {
  edgeType: SemanticOperationEdgeType;
  label: string;
  displayRole: FlowEdgeDisplayRole;
  confidence: number | null;
  detectorId: string | null;
  path: string | null;
  lineStart: number | null;
  lineEnd: number | null;
  evidenceIds: string[];
  sourceLabel?: string;
  targetLabel?: string;
};

export type CustomFlowNode = Node<CustomFlowNodeData, "harnessFlow">;
export type CustomFlowEdge = Edge<CustomFlowEdgeData, "smoothstep">;

const NODE_WIDTH = 260;
const NODE_HEIGHT = 144;
const FOCUSED_NODE_VERTICAL_GAP = 128;
const MAX_VISIBLE_FOCUSED_NODES: Record<FlowLaneId, number> = {
  entry: 8,
  capability: 8,
  runtime: 8,
  agent: 8,
  state: 3
};
const FOCUSED_LANE_X: Record<FlowLaneId, number> = {
  entry: 0,
  capability: 330,
  runtime: 660,
  agent: 990,
  state: 1320
};

const elk = new ELK();
const SEMANTIC_EDGE_SET = new Set<string>(SEMANTIC_OPERATION_EDGES);

const LANE_LABELS: Record<FlowLaneId, string> = {
  entry: "Entry Surface",
  capability: "Capability",
  runtime: "Runtime / Hook",
  agent: "Agent / Prompt",
  state: "State / Artifact"
};

const NODE_LANES: Record<string, FlowLaneId> = {
  Command: "entry",
  HookEvent: "entry",
  PluginSurface: "entry",
  Skill: "capability",
  Workflow: "capability",
  WorkflowStep: "capability",
  RuntimeOperation: "runtime",
  HookHandler: "runtime",
  AgentRole: "agent",
  PromptTemplate: "agent",
  StateStore: "state",
  Evidence: "state"
};

type OperationMapNodeLike = OperationMapNode | OperationMapOperationItem;
type SemanticTraceEdge = OperationMapTraceEdge & { type: SemanticOperationEdgeType };
type NodeAccumulator = {
  id: string;
  type: string;
  label: string;
  path: string | null;
  lineStart: number | null;
  lineEnd: number | null;
  evidenceIds: Set<string>;
  confidence: number | null;
  operationIds: Set<string>;
  operationLabels: Set<string>;
  incomingCount: number;
  outgoingCount: number;
  relationVerbs: Set<string>;
  firstSeen: number;
};

type FlowNodeInput = {
  id: string;
  label: string;
  entityType: string;
  lane: FlowLaneId;
  path: string | null;
  lineStart: number | null;
  lineEnd: number | null;
  confidence: number | null;
  evidenceIds: string[];
  operationIds: string[];
  operationLabels: string[];
  incomingCount: number;
  outgoingCount: number;
  relationVerbs: string[];
  layoutRole?: "entity" | "relationHub";
  sourceLane?: FlowLaneId;
  targetLane?: FlowLaneId;
  groupedTargetLabels?: string[];
  groupedTargets?: FlowGroupedTarget[];
  supportingRelations?: FlowRelationSummary[];
};

export async function mapOperationMapToFlow(
  operationMap: OperationMapResponse
): Promise<{ nodes: CustomFlowNode[]; edges: CustomFlowEdge[] }> {
  const semanticEdges = operationMap.edges.filter(isSemanticOperationEdge);
  const nodeLookup = new Map(operationMap.nodes.map((node) => [node.id, node]));
  const connectedNodeIds = new Set<string>();
  for (const edge of semanticEdges) {
    if (nodeLookup.has(edge.source) && nodeLookup.has(edge.target)) {
      connectedNodeIds.add(edge.source);
      connectedNodeIds.add(edge.target);
    }
  }

  const nodeEvidence = evidenceByNodeId(operationMap.nodes, semanticEdges);
  const nodeConfidence = confidenceByNodeId(semanticEdges);
  const nodeOperations = operationsByNodeId(operationMap.operations);
  const degrees = degreesByNodeId(semanticEdges);
  const verbs = relationVerbsByNodeId(semanticEdges);

  const baseNodes = [...connectedNodeIds]
    .map((nodeId) => nodeLookup.get(nodeId))
    .filter((node): node is OperationMapNode => Boolean(node))
    .filter((node) => laneForType(node.type) !== null)
    .map<CustomFlowNode>((node) => {
      const lane = laneForType(node.type) ?? "capability";
      const operations = nodeOperations.get(node.id) ?? [];
      return createFlowNode({
        id: node.id,
        label: node.label,
        entityType: node.type,
        lane,
        path: node.path,
        lineStart: node.line_start,
        lineEnd: node.line_end,
        confidence: nodeConfidence.get(node.id) ?? null,
        evidenceIds: nodeEvidence.get(node.id) ?? [],
        operationIds: operations.map((operation) => operation.id),
        operationLabels: operations.map((operation) => operation.label),
        incomingCount: degrees.get(node.id)?.incoming ?? 0,
        outgoingCount: degrees.get(node.id)?.outgoing ?? 0,
        relationVerbs: verbs.get(node.id) ?? []
      });
    });

  const visibleNodeIds = new Set(baseNodes.map((node) => node.id));
  const baseEdges = semanticEdges
    .filter((edge) => visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target))
    .map((edge) =>
      createFlowEdge({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        edgeType: edge.type,
        label: edge.label || humanizeEdge(edge.type),
        confidence: edge.confidence,
        detectorId: edge.detector_id || null,
        path: edge.path,
        lineStart: edge.line_start,
        lineEnd: edge.line_end,
        evidenceIds: evidenceIds(edge.evidence_id),
        sourceLabel: nodeLookup.get(edge.source)?.label,
        targetLabel: nodeLookup.get(edge.target)?.label
      })
    );

  return layoutFlow(baseNodes, baseEdges);
}

export async function mapOperationToFocusedFlow(
  operation: OperationMapOperation
): Promise<{ nodes: CustomFlowNode[]; edges: CustomFlowEdge[] }> {
  const accumulators = new Map<string, NodeAccumulator>();
  let firstSeen = 0;

  for (const item of operationItems(operation)) {
    firstSeen += 1;
    mergeNode(accumulators, item, operation, firstSeen);
  }

  const semanticEdges = operation.trace_edges.filter(isSemanticTraceEdge);
  for (const edge of semanticEdges) {
    firstSeen += 1;
    mergeTraceEndpoint(accumulators, edge, "source", operation, firstSeen);
    firstSeen += 1;
    mergeTraceEndpoint(accumulators, edge, "target", operation, firstSeen);
  }

  const focusPlan = createFocusedVisibilityPlan(operation, accumulators);

  const edgeMap = new Map<string, CustomFlowEdge>();
  for (const edge of semanticEdges) {
    const sourceId = focusPlan.nodeIdFor(edge.source);
    const targetId = focusPlan.nodeIdFor(edge.target);
    if (!sourceId || !targetId || sourceId === targetId) continue;

    const source = accumulators.get(sourceId);
    const target = accumulators.get(targetId);
    if (!source || !target) continue;

    const transformed = sourceId !== edge.source || targetId !== edge.target;
    const edgeId = focusedEdgeId(operation.id, sourceId, targetId, edge.type);
    const edgeLabel = transformed
      ? humanizeEdge(edge.type)
      : edge.label || edge.verb || humanizeEdge(edge.type);

    source.outgoingCount += 1;
    source.relationVerbs.add(edge.verb || humanizeEdge(edge.type));
    addEvidenceId(source.evidenceIds, edge.evidence_id);
    source.confidence = maxConfidence(source.confidence, edge.confidence);

    target.incomingCount += 1;
    target.relationVerbs.add(edge.verb || humanizeEdge(edge.type));
    addEvidenceId(target.evidenceIds, edge.evidence_id);
    target.confidence = maxConfidence(target.confidence, edge.confidence);

    upsertFlowEdge(edgeMap, {
      id: edgeId,
      source: sourceId,
      target: targetId,
      edgeType: edge.type,
      label: edgeLabel,
      confidence: edge.confidence,
      detectorId: edge.detector_id || null,
      path: transformed ? null : edge.path,
      lineStart: transformed ? null : edge.line_start,
      lineEnd: transformed ? null : edge.line_end,
      evidenceIds: evidenceIds(edge.evidence_id),
      sourceLabel: source.label,
      targetLabel: target.label
    });
  }

  const flowEdges = [...edgeMap.values()];
  const flowNodes = [...accumulators.values()]
    .filter((node) => focusPlan.visibleNodeIds.has(node.id))
    .sort(compareFocusedNodes)
    .map((node) =>
      createFlowNode({
        id: node.id,
        label: node.label,
        entityType: node.type,
        lane: laneForType(node.type) ?? "capability",
        path: node.path,
        lineStart: node.lineStart,
        lineEnd: node.lineEnd,
        confidence: node.confidence,
        evidenceIds: [...node.evidenceIds],
        operationIds: [...node.operationIds],
        operationLabels: [...node.operationLabels],
        incomingCount: node.incomingCount,
        outgoingCount: node.outgoingCount,
        relationVerbs: [...node.relationVerbs]
      })
    );

  const [entryCollapsedNodes, entryCollapsedEdges] = collapseEntryAliases(
    operation,
    flowNodes,
    flowEdges
  );
  const [spineNodes, spineEdges] = normalizeCausalSpine(
    operation,
    entryCollapsedNodes,
    entryCollapsedEdges
  );
  const [bundledNodes, bundledEdges] = bundleFanoutEdges(operation, spineNodes, spineEdges);
  return layoutFocusedFlow(recalculateFlowNodeMetadata(bundledNodes, bundledEdges), bundledEdges);
}

function upsertFlowEdge(
  edgeMap: Map<string, CustomFlowEdge>,
  edge: {
    id: string;
    source: string;
    target: string;
    edgeType: SemanticOperationEdgeType;
    label: string;
    confidence: number | null;
    detectorId: string | null;
    path: string | null;
    lineStart: number | null;
    lineEnd: number | null;
    evidenceIds: string[];
    sourceLabel?: string;
    targetLabel?: string;
    displayRole?: FlowEdgeDisplayRole;
  }
) {
  const existing = edgeMap.get(edge.id);
  if (!existing) {
    edgeMap.set(
      edge.id,
      createFlowEdge({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        edgeType: edge.edgeType,
        label: edge.label,
        confidence: edge.confidence,
        detectorId: edge.detectorId,
        path: edge.path,
        lineStart: edge.lineStart,
        lineEnd: edge.lineEnd,
        evidenceIds: edge.evidenceIds,
        sourceLabel: edge.sourceLabel,
        targetLabel: edge.targetLabel,
        displayRole: edge.displayRole
      })
    );
    return;
  }

  const existingData = existing.data;
  if (!existingData) return;

  const mergedLabels = uniqueStrings([existingData.label, edge.label]);
  existing.data = {
    ...existingData,
    label: mergedLabels.join(" / "),
    confidence: maxConfidence(existingData.confidence, edge.confidence),
    evidenceIds: uniqueStrings([...existingData.evidenceIds, ...edge.evidenceIds])
  };
  existing.label = visualEdgeLabel(
    existingData.edgeType,
    existing.data.label,
    existingData.displayRole
  );
}

function focusedEdgeId(
  operationId: string,
  sourceId: string,
  targetId: string,
  edgeType: SemanticOperationEdgeType
) {
  return `${operationId}:${sourceId}:${targetId}:${edgeFamily(edgeType)}`;
}

function edgeFamily(edgeType: SemanticOperationEdgeType) {
  if (edgeType === "READS_STATE" || edgeType === "WRITES_STATE") return "STATE_ACCESS";
  return edgeType;
}

function collapseEntryAliases(
  operation: OperationMapOperation,
  nodes: CustomFlowNode[],
  edges: CustomFlowEdge[]
): [CustomFlowNode[], CustomFlowEdge[]] {
  const entryNodes = nodes.filter(
    (node) => node.data.lane === "entry" && node.data.layoutRole === "entity"
  );
  if (entryNodes.length < 2) return [nodes, edges];

  const entryNodeIds = new Set(entryNodes.map((node) => node.id));
  const nodeLookup = new Map(nodes.map((node) => [node.id, node]));
  const entryEdges = edges.filter((edge) => entryNodeIds.has(edge.source) && edge.data);
  const groupId = `${operation.id}:entry-group`;
  const groupEvidenceIds = uniqueStrings([
    ...entryNodes.flatMap((node) => node.data.evidenceIds),
    ...entryEdges.flatMap((edge) => edge.data?.evidenceIds ?? [])
  ]);
  const groupRelationVerbs = uniqueStrings(entryEdges.map((edge) => edge.data?.label ?? ""));
  const entryGroup = createFlowNode({
    id: groupId,
    label: `${entryNodes.length} entry surfaces`,
    entityType: "EntrySurfaceGroup",
    lane: "entry",
    path: null,
    lineStart: null,
    lineEnd: null,
    confidence: maxValues([
      ...entryNodes.map((node) => node.data.confidence),
      ...entryEdges.map((edge) => edge.data?.confidence ?? null)
    ]),
    evidenceIds: groupEvidenceIds,
    operationIds: [operation.id],
    operationLabels: [operation.label],
    incomingCount: 0,
    outgoingCount: 0,
    relationVerbs: groupRelationVerbs,
    groupedTargetLabels: entryNodes.map((node) => node.data.label)
  });

  const nextNodeIds = new Set(
    nodes.filter((node) => !entryNodeIds.has(node.id)).map((node) => node.id)
  );
  const nextNodes = [entryGroup, ...nodes.filter((node) => !entryNodeIds.has(node.id))];
  const nextEdges = new Map<string, CustomFlowEdge>();

  for (const edge of edges) {
    if (!edge.data) continue;
    if (entryNodeIds.has(edge.target)) continue;

    if (!entryNodeIds.has(edge.source)) {
      if (nextNodeIds.has(edge.source) && nextNodeIds.has(edge.target)) {
        upsertFlowEdge(nextEdges, edgeInputFromExisting(edge));
      }
      continue;
    }

    const target = nodeLookup.get(edge.target);
    if (!target) continue;

    upsertFlowEdge(nextEdges, {
      id: focusedEdgeId(operation.id, groupId, edge.target, edge.data.edgeType),
      source: groupId,
      target: edge.target,
      edgeType: edge.data.edgeType,
      label: edge.data.label,
      confidence: edge.data.confidence,
      detectorId: edge.data.detectorId,
      path: edge.data.path,
      lineStart: edge.data.lineStart,
      lineEnd: edge.data.lineEnd,
      evidenceIds: edge.data.evidenceIds,
      sourceLabel: entryGroup.data.label,
      targetLabel: target.data.label
    });
  }

  return [nextNodes, [...nextEdges.values()]];
}

function normalizeCausalSpine(
  operation: OperationMapOperation,
  nodes: CustomFlowNode[],
  edges: CustomFlowEdge[]
): [CustomFlowNode[], CustomFlowEdge[]] {
  const nextNodes = nodes.map((node) => ({
    ...node,
    data: {
      ...node.data,
      supportingRelations: [...node.data.supportingRelations]
    }
  }));
  const nodeLookup = new Map(nextNodes.map((node) => [node.id, node]));
  const nextEdges = new Map<string, CustomFlowEdge>();

  for (const edge of edges) {
    if (!edge.data) continue;
    const source = nodeLookup.get(edge.source);
    const target = nodeLookup.get(edge.target);
    if (!source || !target) continue;

    const capability = findCapabilityBridge(edge, edges, nodeLookup);
    if (capability) {
      addSupportingRelation(
        nextNodes,
        edge,
        "Hidden shortcut: the readable canvas routes this through the capability."
      );
      upsertFlowEdge(nextEdges, {
        id: focusedEdgeId(operation.id, capability.id, edge.target, edge.data.edgeType),
        source: capability.id,
        target: edge.target,
        edgeType: edge.data.edgeType,
        label: edge.data.label,
        confidence: edge.data.confidence,
        detectorId: edge.data.detectorId,
        path: edge.data.path,
        lineStart: edge.data.lineStart,
        lineEnd: edge.data.lineEnd,
        evidenceIds: edge.data.evidenceIds,
        sourceLabel: capability.data.label,
        targetLabel: target.data.label,
        displayRole: "primary"
      });
      continue;
    }

    upsertFlowEdge(nextEdges, edgeInputFromExisting(edge));
  }

  return [nextNodes, [...nextEdges.values()]];
}

function findCapabilityBridge(
  edge: CustomFlowEdge,
  edges: CustomFlowEdge[],
  nodeLookup: Map<string, CustomFlowNode>
) {
  if (edge.data?.edgeType !== "LAUNCHES") return null;
  const source = nodeLookup.get(edge.source);
  const target = nodeLookup.get(edge.target);
  if (!source || !target) return null;
  if (source.data.lane !== "entry" || target.data.lane !== "runtime") return null;

  const capabilityEdges = edges
    .filter((candidate) => candidate.source === edge.source && candidate.data)
    .filter((candidate) => {
      const candidateTarget = nodeLookup.get(candidate.target);
      return candidateTarget?.data.lane === "capability" && isEntryCapabilityEdge(candidate);
    })
    .sort(compareCapabilityBridgeEdges);
  return nodeLookup.get(capabilityEdges[0]?.target ?? "") ?? null;
}

function isEntryCapabilityEdge(edge: CustomFlowEdge) {
  return (
    edge.data?.edgeType === "ACTIVATES" ||
    edge.data?.edgeType === "ROUTES_KEYWORD_TO" ||
    edge.data?.edgeType === "REGISTERS"
  );
}

function compareCapabilityBridgeEdges(left: CustomFlowEdge, right: CustomFlowEdge) {
  const leftEvidence = left.data?.evidenceIds.length ?? 0;
  const rightEvidence = right.data?.evidenceIds.length ?? 0;
  if (rightEvidence !== leftEvidence) return rightEvidence - leftEvidence;
  return (right.data?.confidence ?? 0) - (left.data?.confidence ?? 0);
}

function addSupportingRelation(nodes: CustomFlowNode[], edge: CustomFlowEdge, note: string) {
  const relation = relationSummaryFromEdge(edge, note);
  for (const node of nodes) {
    if (node.id !== edge.source && node.id !== edge.target) continue;
    const existing = node.data.supportingRelations.some((item) => item.id === relation.id);
    if (!existing) {
      node.data.supportingRelations = [...node.data.supportingRelations, relation];
    }
  }
}

function relationSummaryFromEdge(edge: CustomFlowEdge, note: string): FlowRelationSummary {
  const data = edge.data;
  if (!data) {
    throw new Error(`Flow edge ${edge.id} is missing data.`);
  }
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

function edgeInputFromExisting(edge: CustomFlowEdge) {
  const data = edge.data;
  if (!data) {
    throw new Error(`Flow edge ${edge.id} is missing data.`);
  }
  return {
    id: edge.id,
    source: edge.source,
    target: edge.target,
    edgeType: data.edgeType,
    label: data.label,
    confidence: data.confidence,
    detectorId: data.detectorId,
    path: data.path,
    lineStart: data.lineStart,
    lineEnd: data.lineEnd,
    evidenceIds: data.evidenceIds,
    sourceLabel: data.sourceLabel,
    targetLabel: data.targetLabel,
    displayRole: data.displayRole
  };
}

function recalculateFlowNodeMetadata(nodes: CustomFlowNode[], edges: CustomFlowEdge[]) {
  const incoming = new Map<string, number>();
  const outgoing = new Map<string, number>();
  const verbs = new Map<string, Set<string>>();

  for (const edge of edges) {
    if (!edge.data) continue;
    outgoing.set(edge.source, (outgoing.get(edge.source) ?? 0) + 1);
    incoming.set(edge.target, (incoming.get(edge.target) ?? 0) + 1);
    addVerb(verbs, edge.source, edge.data.label);
    addVerb(verbs, edge.target, edge.data.label);
  }

  return nodes.map((node) => ({
    ...node,
    data: {
      ...node.data,
      incomingCount: incoming.get(node.id) ?? 0,
      outgoingCount: outgoing.get(node.id) ?? 0,
      relationVerbs: uniqueStrings([...(verbs.get(node.id) ?? [])]).slice(0, 4)
    }
  }));
}

function bundleFanoutEdges(
  operation: OperationMapOperation,
  nodes: CustomFlowNode[],
  edges: CustomFlowEdge[]
): [CustomFlowNode[], CustomFlowEdge[]] {
  const nodeLookup = new Map(nodes.map((node) => [node.id, node]));
  const groups = new Map<string, CustomFlowEdge[]>();

  for (const edge of edges) {
    const source = nodeLookup.get(edge.source);
    const target = nodeLookup.get(edge.target);
    if (!source || !target || !edge.data) continue;

    const family = edgeFamily(edge.data.edgeType);
    if (!isBundledFamily(family)) continue;

    const groupKey = `${edge.source}:${family}:${target.data.lane}`;
    const values = groups.get(groupKey) ?? [];
    values.push(edge);
    groups.set(groupKey, values);
  }

  const bundledGroupIds = new Set(
    [...groups.entries()]
      .filter(([, groupEdges]) => groupEdges.length >= 2)
      .map(([groupId]) => groupId)
  );
  if (bundledGroupIds.size === 0) return [nodes, edges];

  const hiddenTargetNodeIds = new Set<string>();
  for (const [groupKey, groupEdges] of groups.entries()) {
    if (!bundledGroupIds.has(groupKey)) continue;
    for (const edge of groupEdges) hiddenTargetNodeIds.add(edge.target);
  }

  const nextNodes = nodes.filter((node) => !hiddenTargetNodeIds.has(node.id));
  const nextEdges: CustomFlowEdge[] = [];

  for (const edge of edges) {
    const source = nodeLookup.get(edge.source);
    const target = nodeLookup.get(edge.target);
    const family = edge.data ? edgeFamily(edge.data.edgeType) : "";
    const groupKey = source && target ? `${edge.source}:${family}:${target.data.lane}` : "";
    if (
      !bundledGroupIds.has(groupKey) &&
      !hiddenTargetNodeIds.has(edge.source) &&
      !hiddenTargetNodeIds.has(edge.target)
    ) {
      nextEdges.push(edge);
    }
  }

  for (const [groupKey, groupEdges] of groups.entries()) {
    if (!bundledGroupIds.has(groupKey)) continue;

    const [sourceId, family, targetLane] = groupKey.split(":") as [string, string, FlowLaneId];
    const source = nodeLookup.get(sourceId);
    if (!source) continue;

    const uniqueTargets = uniqueStrings(groupEdges.map((edge) => edge.target));
    const targetLabels = uniqueStrings(
      uniqueTargets.map((targetId) => nodeLookup.get(targetId)?.data.label ?? targetId)
    );
    const evidenceIdList = uniqueStrings(
      groupEdges.flatMap((edge) => edge.data?.evidenceIds ?? [])
    );
    const relationLabels = uniqueStrings(groupEdges.map((edge) => edge.data?.label ?? ""));
    const edgeType = groupEdges[0]?.data?.edgeType;
    if (!edgeType) continue;

    const hubId = `${operation.id}:hub:${sourceId}:${family}:${targetLane}`;
    const hubLabel = relationHubLabel(family, targetLane, uniqueTargets.length);
    const hubNode = createFlowNode({
      id: hubId,
      label: hubLabel,
      entityType: "RelationGroup",
      lane: targetLane,
      layoutRole: "relationHub",
      sourceLane: source.data.lane,
      targetLane,
      path: null,
      lineStart: null,
      lineEnd: null,
      confidence: groupEdges.reduce<number | null>(
        (current, edge) => maxConfidence(current, edge.data?.confidence ?? null),
        null
      ),
      evidenceIds: evidenceIdList,
      operationIds: [operation.id],
      operationLabels: [operation.label],
      incomingCount: 1,
      outgoingCount: 0,
      relationVerbs: relationLabels,
      groupedTargetLabels: targetLabels
    });
    nextNodes.push(hubNode);

    nextEdges.push(
      createFlowEdge({
        id: `${hubId}:in`,
        source: sourceId,
        target: hubId,
        edgeType,
        label: hubLabel,
        confidence: hubNode.data.confidence,
        detectorId: groupEdges[0]?.data?.detectorId ?? null,
        path: null,
        lineStart: null,
        lineEnd: null,
        evidenceIds: evidenceIdList,
        sourceLabel: source.data.label,
        targetLabel: hubLabel,
        displayRole: "fanout"
      })
    );
  }

  return [nextNodes, nextEdges];
}

function isBundledFamily(family: string) {
  return family === "SPAWNS" || family === "STATE_ACCESS" || family === "USES_PROMPT_TEMPLATE";
}

function relationHubLabel(family: string, targetLane: FlowLaneId, targetCount: number) {
  if (family === "SPAWNS") return `spawns ${targetCount}`;
  if (family === "USES_PROMPT_TEMPLATE") return `prompts ${targetCount}`;
  if (family === "STATE_ACCESS") return `state x${targetCount}`;
  return `${family.toLowerCase()} ${targetCount} ${targetLaneLabel(targetLane, targetCount)}`;
}

function targetLaneLabel(lane: FlowLaneId, count: number) {
  if (lane === "agent") return count === 1 ? "agent" : "agents";
  if (lane === "state") return count === 1 ? "store" : "stores";
  if (lane === "runtime") return count === 1 ? "runtime" : "runtimes";
  if (lane === "capability") return count === 1 ? "capability" : "capabilities";
  return count === 1 ? "entry" : "entries";
}

function createFocusedVisibilityPlan(
  operation: OperationMapOperation,
  accumulators: Map<string, NodeAccumulator>
) {
  const visibleNodeIds = new Set<string>();
  const overflowNodeIds = new Map<string, string>();

  for (const lane of Object.keys(MAX_VISIBLE_FOCUSED_NODES) as FlowLaneId[]) {
    const nodes = [...accumulators.values()]
      .filter((node) => laneForType(node.type) === lane)
      .sort(compareFocusedNodes);
    const maxVisible = MAX_VISIBLE_FOCUSED_NODES[lane];
    const visible = nodes.slice(0, maxVisible);
    const hidden = nodes.slice(maxVisible);
    for (const node of visible) visibleNodeIds.add(node.id);
    if (hidden.length === 0) continue;

    const overflowId = `${operation.id}:overflow:${lane}`;
    const overflow = createOverflowAccumulator(operation, lane, hidden, overflowId);
    accumulators.set(overflowId, overflow);
    visibleNodeIds.add(overflowId);
    for (const node of hidden) {
      overflowNodeIds.set(node.id, overflowId);
    }
  }

  return {
    visibleNodeIds,
    nodeIdFor(nodeId: string) {
      if (visibleNodeIds.has(nodeId)) return nodeId;
      return overflowNodeIds.get(nodeId) ?? null;
    }
  };
}

function createOverflowAccumulator(
  operation: OperationMapOperation,
  lane: FlowLaneId,
  hiddenNodes: NodeAccumulator[],
  overflowId: string
): NodeAccumulator {
  const evidence = new Set<string>();
  const relationVerbs = new Set<string>();
  for (const node of hiddenNodes) {
    for (const evidenceId of node.evidenceIds) evidence.add(evidenceId);
    for (const verb of node.relationVerbs) relationVerbs.add(verb);
  }

  return {
    id: overflowId,
    type: overflowType(lane),
    label: `${hiddenNodes.length} more ${LANE_LABELS[lane].toLowerCase()} nodes`,
    path: null,
    lineStart: null,
    lineEnd: null,
    evidenceIds: evidence,
    confidence: hiddenNodes.reduce<number | null>(
      (current, node) => maxConfidence(current, node.confidence),
      null
    ),
    operationIds: new Set([operation.id]),
    operationLabels: new Set([operation.label]),
    incomingCount: 0,
    outgoingCount: 0,
    relationVerbs,
    firstSeen: Math.min(...hiddenNodes.map((node) => node.firstSeen))
  };
}

function overflowType(lane: FlowLaneId) {
  if (lane === "entry") return "PluginSurface";
  if (lane === "capability") return "Workflow";
  if (lane === "runtime") return "RuntimeOperation";
  if (lane === "agent") return "AgentRole";
  return "StateStore";
}

export function isSemanticOperationEdge(edge: OperationMapEdge): edge is OperationMapEdge & {
  type: SemanticOperationEdgeType;
} {
  return SEMANTIC_EDGE_SET.has(edge.type);
}

export function isSemanticTraceEdge(edge: OperationMapTraceEdge): edge is SemanticTraceEdge {
  return SEMANTIC_EDGE_SET.has(edge.type);
}

function createFlowNode({
  id,
  label,
  entityType,
  lane,
  layoutRole = "entity",
  sourceLane,
  targetLane,
  path,
  lineStart,
  lineEnd,
  confidence,
  evidenceIds: evidenceIdList,
  operationIds,
  operationLabels,
  incomingCount,
  outgoingCount,
  relationVerbs,
  groupedTargetLabels = [],
  groupedTargets = [],
  supportingRelations = []
}: FlowNodeInput): CustomFlowNode {
  return {
    id,
    type: "harnessFlow",
    position: { x: 0, y: 0 },
    sourcePosition: Position.Right,
    targetPosition: Position.Left,
    data: {
      label,
      entityType,
      lane,
      laneLabel: LANE_LABELS[lane],
      layoutRole,
      sourceLane,
      targetLane,
      path,
      lineStart,
      lineEnd,
      confidence,
      evidenceIds: uniqueStrings(evidenceIdList),
      operationIds: uniqueStrings(operationIds),
      operationLabels: uniqueStrings(operationLabels),
      incomingCount,
      outgoingCount,
      relationVerbs: uniqueStrings(relationVerbs).slice(0, 4),
      groupedTargetLabels: uniqueStrings(groupedTargetLabels),
      groupedTargets,
      supportingRelations
    }
  };
}

function createFlowEdge({
  id,
  source,
  target,
  edgeType,
  label,
  confidence,
  detectorId,
  path,
  lineStart,
  lineEnd,
  evidenceIds: evidenceIdList,
  sourceLabel,
  targetLabel,
  displayRole = "primary"
}: {
  id: string;
  source: string;
  target: string;
  edgeType: SemanticOperationEdgeType;
  label: string;
  confidence: number | null;
  detectorId: string | null;
  path: string | null;
  lineStart: number | null;
  lineEnd: number | null;
  evidenceIds: string[];
  sourceLabel?: string;
  targetLabel?: string;
  displayRole?: FlowEdgeDisplayRole;
}): CustomFlowEdge {
  return {
    id,
    type: "smoothstep",
    source,
    target,
    sourceHandle: sourceHandleFor(edgeType),
    targetHandle: targetHandleFor(edgeType),
    label: visualEdgeLabel(edgeType, label, displayRole),
    data: {
      edgeType,
      label,
      displayRole,
      confidence,
      detectorId,
      path,
      lineStart,
      lineEnd,
      evidenceIds: uniqueStrings(evidenceIdList),
      sourceLabel,
      targetLabel
    },
    interactionWidth: 18,
    markerEnd: {
      type: MarkerType.ArrowClosed,
      color: edgeColor(edgeType)
    },
    style: {
      stroke: edgeColor(edgeType),
      strokeWidth: edgeStrokeWidth(edgeType),
      strokeDasharray: edgeDashArray(edgeType)
    },
    labelStyle: {
      fill: "#f8f1ea",
      fontSize: 11,
      fontWeight: 700
    },
    labelBgStyle: {
      fill: "#1f202a",
      fillOpacity: 0.92
    }
  };
}

function evidenceByNodeId(nodes: OperationMapNode[], edges: OperationMapEdge[]) {
  const evidence = new Map<string, Set<string>>();
  for (const node of nodes) {
    for (const evidenceId of evidenceIds(node.evidence_id)) {
      addEvidence(evidence, node.id, evidenceId);
    }
  }
  for (const edge of edges) {
    for (const evidenceId of evidenceIds(edge.evidence_id)) {
      addEvidence(evidence, edge.source, evidenceId);
      addEvidence(evidence, edge.target, evidenceId);
    }
  }
  return new Map([...evidence.entries()].map(([nodeId, ids]) => [nodeId, [...ids]]));
}

function confidenceByNodeId(edges: OperationMapEdge[]) {
  const confidence = new Map<string, number>();
  for (const edge of edges) {
    setMaxConfidence(confidence, edge.source, edge.confidence);
    setMaxConfidence(confidence, edge.target, edge.confidence);
  }
  return confidence;
}

function degreesByNodeId(edges: OperationMapEdge[]) {
  const degrees = new Map<string, { incoming: number; outgoing: number }>();
  for (const edge of edges) {
    const source = degrees.get(edge.source) ?? { incoming: 0, outgoing: 0 };
    source.outgoing += 1;
    degrees.set(edge.source, source);

    const target = degrees.get(edge.target) ?? { incoming: 0, outgoing: 0 };
    target.incoming += 1;
    degrees.set(edge.target, target);
  }
  return degrees;
}

function relationVerbsByNodeId(edges: OperationMapEdge[]) {
  const verbs = new Map<string, Set<string>>();
  for (const edge of edges) {
    addVerb(verbs, edge.source, edge.label || humanizeEdge(edge.type));
    addVerb(verbs, edge.target, edge.label || humanizeEdge(edge.type));
  }
  return new Map([...verbs.entries()].map(([nodeId, values]) => [nodeId, [...values]]));
}

function operationsByNodeId(operations: OperationMapOperation[]) {
  const operationMap = new Map<string, Array<{ id: string; label: string }>>();
  for (const operation of operations) {
    for (const nodeId of operationNodeIds(operation)) {
      const values = operationMap.get(nodeId) ?? [];
      values.push({ id: operation.id, label: operation.label });
      operationMap.set(nodeId, values);
    }
  }
  return operationMap;
}

function operationNodeIds(operation: OperationMapOperation) {
  return new Set(operationItems(operation).map((item) => item.id));
}

function operationItems(operation: OperationMapOperation) {
  return [
    ...operation.entry_surfaces,
    ...operation.capabilities,
    ...operation.runtime_handlers,
    ...operation.delegated_agents,
    ...operation.prompt_templates,
    ...operation.state_stores,
    ...operation.evidence_nodes
  ];
}

function mergeNode(
  accumulators: Map<string, NodeAccumulator>,
  item: OperationMapNodeLike,
  operation: OperationMapOperation,
  firstSeen: number
) {
  const existing = accumulators.get(item.id);
  if (existing) {
    existing.label = existing.label || item.label;
    existing.path = existing.path ?? item.path;
    existing.lineStart = existing.lineStart ?? item.line_start;
    existing.lineEnd = existing.lineEnd ?? item.line_end;
    addEvidenceId(existing.evidenceIds, item.evidence_id);
    existing.operationIds.add(operation.id);
    existing.operationLabels.add(operation.label);
    existing.confidence = maxConfidence(existing.confidence, operation.confidence);
    return existing;
  }

  const accumulator: NodeAccumulator = {
    id: item.id,
    type: item.type,
    label: item.label,
    path: item.path,
    lineStart: item.line_start,
    lineEnd: item.line_end,
    evidenceIds: new Set(evidenceIds(item.evidence_id)),
    confidence: operation.confidence,
    operationIds: new Set([operation.id]),
    operationLabels: new Set([operation.label]),
    incomingCount: 0,
    outgoingCount: 0,
    relationVerbs: new Set(),
    firstSeen
  };
  accumulators.set(item.id, accumulator);
  return accumulator;
}

function mergeTraceEndpoint(
  accumulators: Map<string, NodeAccumulator>,
  edge: OperationMapTraceEdge,
  endpoint: "source" | "target",
  operation: OperationMapOperation,
  firstSeen: number
) {
  const id = endpoint === "source" ? edge.source : edge.target;
  const label = endpoint === "source" ? edge.source_label : edge.target_label;
  const type = endpoint === "source" ? edge.source_type : edge.target_type;
  const existing = accumulators.get(id);
  if (existing) {
    existing.label = existing.label || label;
    existing.type = existing.type || type;
    existing.path = existing.path ?? edge.path;
    existing.lineStart = existing.lineStart ?? edge.line_start;
    existing.lineEnd = existing.lineEnd ?? edge.line_end;
    existing.operationIds.add(operation.id);
    existing.operationLabels.add(operation.label);
    existing.confidence = maxConfidence(existing.confidence, edge.confidence);
    return existing;
  }

  const accumulator: NodeAccumulator = {
    id,
    type,
    label,
    path: edge.path,
    lineStart: edge.line_start,
    lineEnd: edge.line_end,
    evidenceIds: new Set(),
    confidence: edge.confidence,
    operationIds: new Set([operation.id]),
    operationLabels: new Set([operation.label]),
    incomingCount: 0,
    outgoingCount: 0,
    relationVerbs: new Set(),
    firstSeen
  };
  accumulators.set(id, accumulator);
  return accumulator;
}

function compareFocusedNodes(left: NodeAccumulator, right: NodeAccumulator) {
  const leftLane = laneForType(left.type) ?? "capability";
  const rightLane = laneForType(right.type) ?? "capability";
  const laneDelta = laneRank(leftLane) - laneRank(rightLane);
  if (laneDelta !== 0) return laneDelta;

  const leftDegree = left.incomingCount + left.outgoingCount;
  const rightDegree = right.incomingCount + right.outgoingCount;
  if (rightDegree !== leftDegree) return rightDegree - leftDegree;

  return left.firstSeen - right.firstSeen;
}

async function layoutFlow(
  nodes: CustomFlowNode[],
  edges: CustomFlowEdge[]
): Promise<{ nodes: CustomFlowNode[]; edges: CustomFlowEdge[] }> {
  if (nodes.length === 0) return { nodes, edges };

  const graph: ElkNode = {
    id: "harness-flow",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "RIGHT",
      "elk.spacing.nodeNode": "48",
      "elk.layered.spacing.nodeNodeBetweenLayers": "120",
      "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
      "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP"
    },
    children: nodes.map((node) => ({
      id: node.id,
      width: NODE_WIDTH,
      height: NODE_HEIGHT,
      layoutOptions: {
        "elk.layered.layering.layerConstraint": laneConstraint(node.data.lane)
      }
    })),
    edges: edges.map((edge) => ({
      id: edge.id,
      sources: [edge.source],
      targets: [edge.target]
    }))
  };

  const layout = await elk.layout(graph);
  const positions = new Map((layout.children ?? []).map((node) => [node.id, node]));
  return {
    nodes: nodes.map((node) => {
      const position = positions.get(node.id);
      return {
        ...node,
        position: {
          x: position?.x ?? 0,
          y: position?.y ?? 0
        }
      };
    }),
    edges
  };
}

function layoutFocusedFlow(nodes: CustomFlowNode[], edges: CustomFlowEdge[]) {
  const entityNodes = nodes.filter((node) => node.data.layoutRole !== "relationHub");
  const hubNodes = nodes.filter((node) => node.data.layoutRole === "relationHub");
  const laneIndexes: Record<FlowLaneId, number> = {
    entry: 0,
    capability: 0,
    runtime: 0,
    agent: 0,
    state: 0
  };
  const maxLaneCount = Math.max(
    1,
    ...(["entry", "capability", "runtime", "agent", "state"] as const).map(
      (lane) => entityNodes.filter((node) => node.data.lane === lane).length
    )
  );
  const canvasCenter = ((maxLaneCount - 1) * FOCUSED_NODE_VERTICAL_GAP) / 2;

  const positionedEntityNodes = entityNodes.map((node) => {
    const laneIndex = laneIndexes[node.data.lane];
    laneIndexes[node.data.lane] += 1;
    const laneCount = entityNodes.filter(
      (candidate) => candidate.data.lane === node.data.lane
    ).length;
    const laneCenterOffset = ((laneCount - 1) * FOCUSED_NODE_VERTICAL_GAP) / 2;

    return {
      ...node,
      position: {
        x: FOCUSED_LANE_X[node.data.lane],
        y: canvasCenter - laneCenterOffset + laneIndex * FOCUSED_NODE_VERTICAL_GAP
      }
    };
  });
  const positionedEntities = new Map(positionedEntityNodes.map((node) => [node.id, node]));
  const positionedHubNodes = hubNodes.map((node) => {
    const outgoingTargets = edges
      .filter((edge) => edge.source === node.id)
      .map((edge) => positionedEntities.get(edge.target))
      .filter((target): target is CustomFlowNode => Boolean(target));
    const source = edges
      .filter((edge) => edge.target === node.id)
      .map((edge) => positionedEntities.get(edge.source))
      .find((candidate): candidate is CustomFlowNode => Boolean(candidate));
    const targetY =
      outgoingTargets.length > 0
        ? average(outgoingTargets.map((target) => target.position.y))
        : (source?.position.y ?? canvasCenter);
    const targetLane = node.data.targetLane ?? node.data.lane;

    return {
      ...node,
      position: {
        x: FOCUSED_LANE_X[targetLane],
        y: targetY + 18
      }
    };
  });

  return {
    nodes: [...positionedEntityNodes, ...positionedHubNodes],
    edges
  };
}

function average(values: number[]) {
  if (values.length === 0) return 0;
  return values.reduce((total, value) => total + value, 0) / values.length;
}

function laneConstraint(lane: FlowLaneId) {
  if (lane === "entry") return "FIRST";
  if (lane === "state") return "LAST";
  return "NONE";
}

function laneForType(type: string): FlowLaneId | null {
  return NODE_LANES[type] ?? null;
}

function laneRank(lane: FlowLaneId) {
  if (lane === "entry") return 0;
  if (lane === "capability") return 1;
  if (lane === "runtime") return 2;
  if (lane === "agent") return 3;
  return 4;
}

function addEvidence(evidence: Map<string, Set<string>>, nodeId: string, evidenceId: string) {
  const values = evidence.get(nodeId) ?? new Set<string>();
  values.add(evidenceId);
  evidence.set(nodeId, values);
}

function addEvidenceId(evidence: Set<string>, evidenceId: string | null | undefined) {
  if (evidenceId) evidence.add(evidenceId);
}

function addVerb(verbs: Map<string, Set<string>>, nodeId: string, verb: string) {
  const values = verbs.get(nodeId) ?? new Set<string>();
  values.add(verb);
  verbs.set(nodeId, values);
}

function evidenceIds(value: string | null | undefined) {
  return value ? [value] : [];
}

function setMaxConfidence(confidence: Map<string, number>, nodeId: string, value: number) {
  confidence.set(nodeId, Math.max(confidence.get(nodeId) ?? 0, value));
}

function maxConfidence(current: number | null, value: number | null | undefined) {
  if (value === null || value === undefined) return current;
  return Math.max(current ?? 0, value);
}

function maxValues(values: Array<number | null | undefined>) {
  return values.reduce<number | null>((current, value) => maxConfidence(current, value), null);
}

function uniqueStrings(values: string[]) {
  return [...new Set(values.filter(Boolean))];
}

function humanizeEdge(type: string) {
  return type.replaceAll("_", " ").toLowerCase();
}

function edgeColor(type: string) {
  if (type === "REGISTERS") return "#53b6ff";
  if (type === "ROUTES_KEYWORD_TO") return "#47cae8";
  if (type === "ACTIVATES") return "#5ce0b3";
  if (type === "IMPLEMENTS") return "#7dd3fc";
  if (type === "LAUNCHES") return "#ff6b7a";
  if (type === "HANDLES_EVENT") return "#ff8a78";
  if (type === "INJECTS_CONTEXT") return "#ff6b7a";
  if (type === "DISPATCHES") return "#ff7a92";
  if (type === "SPAWNS") return "#b58cff";
  if (type === "USES_PROMPT_TEMPLATE") return "#d59dff";
  if (type === "READS_STATE") return "#e8c766";
  if (type === "WRITES_STATE") return "#f2b84b";
  return "#8b8d9a";
}

function edgeStrokeWidth(type: string) {
  if (type === "ACTIVATES" || type === "IMPLEMENTS" || type === "LAUNCHES" || type === "DISPATCHES")
    return 2.6;
  if (type === "READS_STATE" || type === "WRITES_STATE") return 2.2;
  return 1.9;
}

function sourceHandleFor(edgeType: SemanticOperationEdgeType) {
  if (edgeType === "ACTIVATES" || edgeType === "REGISTERS" || edgeType === "ROUTES_KEYWORD_TO") {
    return "activation-out";
  }
  if (
    edgeType === "IMPLEMENTS" ||
    edgeType === "LAUNCHES" ||
    edgeType === "HANDLES_EVENT" ||
    edgeType === "INJECTS_CONTEXT"
  ) {
    return "launch-out";
  }
  if (edgeType === "READS_STATE" || edgeType === "WRITES_STATE") return "state-out";
  if (edgeType === "USES_PROMPT_TEMPLATE") return "prompt-out";
  return "spawn-out";
}

function targetHandleFor(edgeType: SemanticOperationEdgeType) {
  if (edgeType === "ACTIVATES" || edgeType === "REGISTERS" || edgeType === "ROUTES_KEYWORD_TO") {
    return "activation-in";
  }
  if (
    edgeType === "IMPLEMENTS" ||
    edgeType === "LAUNCHES" ||
    edgeType === "HANDLES_EVENT" ||
    edgeType === "INJECTS_CONTEXT"
  ) {
    return "launch-in";
  }
  if (edgeType === "READS_STATE" || edgeType === "WRITES_STATE") return "state-in";
  if (edgeType === "USES_PROMPT_TEMPLATE") return "prompt-in";
  return "spawn-in";
}

function visualEdgeLabel(
  edgeType: SemanticOperationEdgeType,
  label: string,
  displayRole: FlowEdgeDisplayRole
) {
  if (displayRole === "fanout") return undefined;
  if (edgeType === "SPAWNS") return undefined;
  if (edgeType === "READS_STATE" || edgeType === "WRITES_STATE") return undefined;
  if (edgeType === "USES_PROMPT_TEMPLATE") return undefined;
  return label;
}

function edgeDashArray(type: string) {
  if (type === "READS_STATE") return "6 5";
  if (type === "WRITES_STATE") return "2 4";
  if (type === "USES_PROMPT_TEMPLATE") return "4 4";
  return undefined;
}
