import { MarkerType, Position, type Edge, type Node } from "@xyflow/react";
import ELK, { type ElkNode } from "elkjs/lib/elk.bundled.js";

import type { InvestigateSearchResponse } from "@/lib/api";

export type InvestigateEvidenceGraphKind = "answer_evidence" | "relationship_path" | "empty";
export type InvestigateEvidenceNodeKind =
  | "query"
  | "claim"
  | "evidence"
  | "source_group"
  | "entity"
  | "overflow";

export type InvestigateEvidenceNodeData = {
  label: string;
  caption: string;
  kind: InvestigateEvidenceNodeKind;
  badge: string;
  evidenceId: string | null;
  evidenceIds: string[];
  path: string | null;
  preview: string | null;
  cited: boolean;
  muted: boolean;
  count: number;
};

export type InvestigateEvidenceEdgeData = {
  label: string;
  evidenceIds: string[];
  relationType: string;
};

export type InvestigateEvidenceNode = Node<
  InvestigateEvidenceNodeData,
  "investigateEvidence"
>;
export type InvestigateEvidenceEdge = Edge<InvestigateEvidenceEdgeData, "smoothstep">;

export type InvestigateEvidenceFlow = {
  kind: InvestigateEvidenceGraphKind;
  nodes: InvestigateEvidenceNode[];
  edges: InvestigateEvidenceEdge[];
  summary: string;
};

type EvidenceItem = InvestigateSearchResponse["evidence"][number];
type AnswerSegment = InvestigateSearchResponse["answer_segments"][number];
type GraphPath = InvestigateSearchResponse["graph_paths"][number];

const elk = new ELK();
const NODE_WIDTH = 220;
const NODE_HEIGHT = 112;
const QUERY_NODE_ID = "query";
const MAX_RETRIEVED_ONLY_EVIDENCE = 6;
const MAX_RELATIONSHIP_PATHS = 3;

const MEANINGFUL_RELATIONSHIP_EDGE_TYPES = new Set([
  "ACTIVATES",
  "IMPLEMENTS",
  "SPAWNS",
  "READS_STATE",
  "WRITES_STATE",
  "LAUNCHES",
  "INJECTS_CONTEXT",
  "REGISTERS",
  "USES_PROMPT_TEMPLATE",
  "INVOKES_SKILL",
  "DISPATCHES",
  "HANDOFFS_TO_AGENT"
]);

export async function mapInvestigateResponseToEvidenceFlow(
  response: InvestigateSearchResponse
): Promise<InvestigateEvidenceFlow> {
  if (response.query_type === "operation_flow" && response.graph_paths.length > 0) {
    const relationshipFlow = await mapRelationshipPaths(response);
    if (relationshipFlow.nodes.length > 0) return relationshipFlow;
  }
  return mapAnswerEvidence(response);
}

function mapAnswerEvidence(response: InvestigateSearchResponse): Promise<InvestigateEvidenceFlow> {
  const segments = answerSegments(response);
  const citedIds = new Set(segments.flatMap((segment) => segment.evidence_ids));
  const citedEvidence = response.evidence.filter(
    (item) => item.evidence_id && citedIds.has(item.evidence_id)
  );
  const retrievedOnlyEvidence = response.evidence
    .filter((item) => !item.evidence_id || !citedIds.has(item.evidence_id))
    .slice(0, MAX_RETRIEVED_ONLY_EVIDENCE);
  const visibleEvidence = [...citedEvidence, ...retrievedOnlyEvidence];

  if (segments.length === 0 && visibleEvidence.length === 0) {
    return Promise.resolve({
      kind: "empty",
      nodes: [],
      edges: [],
      summary: "No answer claims or evidence records were available to graph."
    });
  }

  const nodes: InvestigateEvidenceNode[] = [
    createNode({
      id: QUERY_NODE_ID,
      label: response.query || response.retrieval_query,
      caption: response.query_type.replaceAll("_", " "),
      kind: "query",
      badge: "Query",
      evidenceIds: [],
      column: 0,
      cited: true,
      muted: false
    })
  ];
  const edges: InvestigateEvidenceEdge[] = [];

  for (const [index, segment] of segments.entries()) {
    const claimId = `claim:${index + 1}`;
    nodes.push(
      createNode({
        id: claimId,
        label: segment.text,
        caption: `${segment.evidence_ids.length} cited evidence refs`,
        kind: "claim",
        badge: `Claim ${index + 1}`,
        evidenceIds: segment.evidence_ids,
        column: 1,
        cited: true,
        muted: false
      })
    );
    edges.push(createEdge(QUERY_NODE_ID, claimId, "answers", segment.evidence_ids));
    for (const evidenceId of segment.evidence_ids) {
      if (!visibleEvidence.some((item) => item.evidence_id === evidenceId)) continue;
      edges.push(createEdge(claimId, evidenceNodeId(evidenceId), "cites", [evidenceId]));
    }
  }

  for (const item of visibleEvidence) {
    const id = item.evidence_id ? evidenceNodeId(item.evidence_id) : itemNodeId(item);
    const cited = Boolean(item.evidence_id && citedIds.has(item.evidence_id));
    nodes.push(evidenceNode(item, id, cited));
    const groupId = sourceGroupNodeId(evidenceGroupKey(item));
    edges.push(createEdge(id, groupId, "from", evidenceIdsForItem(item)));
  }

  for (const group of sourceGroups(visibleEvidence, citedIds)) {
    nodes.push(
      createNode({
        id: sourceGroupNodeId(group.key),
        label: group.label,
        caption: `${group.citedCount}/${group.count} cited · ${group.sources.join(" + ")}`,
        kind: "source_group",
        badge: "Surface",
        evidenceIds: group.evidenceIds,
        column: 3,
        cited: group.citedCount > 0,
        muted: group.citedCount === 0,
        count: group.count
      })
    );
  }

  const hiddenCount = Math.max(0, response.evidence.length - visibleEvidence.length);
  if (hiddenCount > 0) {
    const overflowId = "overflow:retrieved";
    nodes.push(
      createNode({
        id: overflowId,
        label: `+${hiddenCount} retrieved records`,
        caption: "Open List view to inspect the remaining evidence.",
        kind: "overflow",
        badge: "More",
        evidenceIds: [],
        column: 2,
        cited: false,
        muted: true,
        count: hiddenCount
      })
    );
    edges.push(createEdge(QUERY_NODE_ID, overflowId, "also found", []));
  }

  return layoutFlow({
    kind: "answer_evidence",
    nodes: dedupeNodes(nodes),
    edges: dedupeEdges(edges),
    summary: `${segments.length} answer claim${segments.length === 1 ? "" : "s"} mapped to ${citedEvidence.length} cited evidence record${citedEvidence.length === 1 ? "" : "s"}.`
  });
}

async function mapRelationshipPaths(
  response: InvestigateSearchResponse
): Promise<InvestigateEvidenceFlow> {
  const visiblePaths = meaningfulRelationshipPaths(response.graph_paths).slice(
    0,
    MAX_RELATIONSHIP_PATHS
  );
  const nodes = new Map<string, InvestigateEvidenceNode>();
  const edges = new Map<string, InvestigateEvidenceEdge>();

  for (const [pathIndex, path] of visiblePaths.entries()) {
    for (const pathNode of path.nodes) {
      const evidenceIds = evidenceIdsForGraphPathNode(pathNode, path);
      nodes.set(
        pathNode.id,
        createNode({
          id: pathNode.id,
          label: pathNode.label,
          caption: pathNode.path
            ? `${pathNode.type} · ${pathNode.path}`
            : pathNode.type,
          kind: "entity",
          badge: pathNode.type,
          evidenceId: pathNode.evidence_id,
          evidenceIds,
          path: pathNode.path,
          column: pathIndex,
          cited: evidenceIds.some((id) => response.evidence_ids.includes(id)),
          muted: false
        })
      );
    }
    for (const edge of path.edges) {
      if (!MEANINGFUL_RELATIONSHIP_EDGE_TYPES.has(edge.type)) continue;
      edges.set(
        edge.id,
        createEdge(edge.source, edge.target, edge.type.replaceAll("_", " "), evidenceIds(edge.evidence_id), edge.type)
      );
    }
  }

  if (nodes.size === 0) {
    return mapAnswerEvidence(response);
  }

  return layoutFlow({
    kind: "relationship_path",
    nodes: [...nodes.values()],
    edges: [...edges.values()],
    summary: `${visiblePaths.length} relationship path${visiblePaths.length === 1 ? "" : "s"} rendered from GraphRAG evidence.`
  });
}

async function layoutFlow(flow: InvestigateEvidenceFlow): Promise<InvestigateEvidenceFlow> {
  if (flow.nodes.length === 0) return flow;
  const graph: ElkNode = {
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "RIGHT",
      "elk.spacing.nodeNode": "56",
      "elk.layered.spacing.nodeNodeBetweenLayers": "80",
      "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX"
    },
    children: flow.nodes.map((node) => ({
      id: node.id,
      width: node.data.kind === "claim" ? 280 : NODE_WIDTH,
      height: node.data.kind === "claim" ? 130 : NODE_HEIGHT
    })),
    edges: flow.edges.map((edge) => ({
      id: edge.id,
      sources: [edge.source],
      targets: [edge.target]
    }))
  };
  const layout = await elk.layout(graph);
  const positions = new Map(
    (layout.children ?? []).map((node) => [node.id, { x: node.x ?? 0, y: node.y ?? 0 }])
  );
  return {
    ...flow,
    nodes: flow.nodes.map((node) => ({
      ...node,
      position: positions.get(node.id) ?? node.position
    }))
  };
}

function answerSegments(response: InvestigateSearchResponse): AnswerSegment[] {
  if (response.answer_segments.length > 0) return response.answer_segments;
  if (response.claims.length > 0) {
    return response.claims.map((claim) => ({
      text: claim.text,
      evidence_ids: claim.evidence_ids
    }));
  }
  return [];
}

function createNode(input: {
  id: string;
  label: string;
  caption: string;
  kind: InvestigateEvidenceNodeKind;
  badge: string;
  evidenceId?: string | null;
  evidenceIds: string[];
  path?: string | null;
  preview?: string | null;
  column: number;
  cited: boolean;
  muted: boolean;
  count?: number;
}): InvestigateEvidenceNode {
  return {
    id: input.id,
    type: "investigateEvidence",
    position: { x: input.column * 320, y: 0 },
    sourcePosition: Position.Right,
    targetPosition: Position.Left,
    data: {
      label: input.label,
      caption: input.caption,
      kind: input.kind,
      badge: input.badge,
      evidenceId: input.evidenceId ?? null,
      evidenceIds: input.evidenceIds,
      path: input.path ?? null,
      preview: input.preview ?? null,
      cited: input.cited,
      muted: input.muted,
      count: input.count ?? 0
    }
  };
}

function evidenceNode(item: EvidenceItem, id: string, cited: boolean): InvestigateEvidenceNode {
  const path = item.path ?? item.label;
  return createNode({
    id,
    label: item.label || item.path || "Evidence",
    caption: path
      ? `${sourceLabel(item.source)} · ${path}${item.line_start ? `:${item.line_start}` : ""}`
      : sourceLabel(item.source),
    kind: "evidence",
    badge: cited ? "Cited" : sourceLabel(item.source),
    evidenceId: item.evidence_id,
    evidenceIds: evidenceIdsForItem(item),
    path: item.path,
    preview: item.preview,
    column: 2,
    cited,
    muted: !cited
  });
}

function createEdge(
  source: string,
  target: string,
  label: string,
  evidenceIds: string[],
  relationType = label
): InvestigateEvidenceEdge {
  return {
    id: `${source}->${target}:${relationType}`,
    source,
    target,
    type: "smoothstep",
    label,
    markerEnd: { type: MarkerType.ArrowClosed },
    style: { strokeWidth: 1.5 },
    data: {
      label,
      evidenceIds,
      relationType
    }
  };
}

function dedupeNodes(nodes: InvestigateEvidenceNode[]) {
  return [...new Map(nodes.map((node) => [node.id, node])).values()];
}

function dedupeEdges(edges: InvestigateEvidenceEdge[]) {
  return [...new Map(edges.map((edge) => [edge.id, edge])).values()];
}

function evidenceNodeId(evidenceId: string) {
  return `evidence:${evidenceId}`;
}

function itemNodeId(item: EvidenceItem) {
  return `evidence:${item.source}:${item.path ?? item.label}`;
}

function sourceGroupNodeId(groupKey: string) {
  return `source:${groupKey}`;
}

function evidenceIdsForItem(item: EvidenceItem) {
  return evidenceIds(item.evidence_id);
}

function evidenceIds(value: string | null | undefined) {
  return value ? [value] : [];
}

function evidenceIdsForGraphPathNode(
  node: GraphPath["nodes"][number],
  path: GraphPath
) {
  return uniqueStrings([...(node.evidence_id ? [node.evidence_id] : []), ...path.evidence_ids]);
}

type SourceGroup = {
  key: string;
  label: string;
  count: number;
  citedCount: number;
  sources: string[];
  evidenceIds: string[];
};

function sourceGroups(items: EvidenceItem[], citedIds: Set<string>): SourceGroup[] {
  const groups = new Map<
    string,
    { key: string; label: string; count: number; citedCount: number; sources: Set<string>; evidenceIds: Set<string> }
  >();
  for (const item of items) {
    const key = evidenceGroupKey(item);
    const current =
      groups.get(key) ??
      {
        key,
        label: evidenceGroupLabel(key),
        count: 0,
        citedCount: 0,
        sources: new Set<string>(),
        evidenceIds: new Set<string>()
      };
    current.count += 1;
    if (item.evidence_id && citedIds.has(item.evidence_id)) current.citedCount += 1;
    current.sources.add(sourceLabel(item.source));
    if (item.evidence_id) current.evidenceIds.add(item.evidence_id);
    groups.set(key, current);
  }
  return [...groups.values()]
    .map((group) => ({
      key: group.key,
      label: group.label,
      count: group.count,
      citedCount: group.citedCount,
      sources: [...group.sources].sort(),
      evidenceIds: [...group.evidenceIds]
    }))
    .sort((left, right) => right.citedCount - left.citedCount || right.count - left.count);
}

export function evidenceGroupKey(item: Pick<EvidenceItem, "path" | "label">) {
  const path = (item.path || item.label || "").toLowerCase();
  if (path.startsWith("agents/")) return "agents";
  if (path.startsWith("src/hooks/") || path.startsWith("dist/hooks/")) return "runtime-hooks";
  if (path.startsWith("skills/")) return "skills";
  if (path.startsWith("docs/") || path.endsWith("readme.md") || path.includes("/readme.md")) {
    return "docs";
  }
  if (path.startsWith(".github/")) return "github";
  if (path.startsWith("src/") || path.startsWith("dist/")) return "runtime-code";
  return "other";
}

export function evidenceGroupLabel(key: string) {
  const labels: Record<string, string> = {
    agents: "Agent definitions",
    "runtime-hooks": "Runtime hooks",
    skills: "Skills",
    docs: "Docs",
    github: "GitHub surfaces",
    "runtime-code": "Runtime code",
    other: "Other surfaces"
  };
  return labels[key] ?? key;
}

function sourceLabel(source: string) {
  if (source === "graph") return "overview graph";
  if (source === "graphrag") return "GraphRAG";
  return source;
}

function meaningfulRelationshipPaths(paths: GraphPath[]) {
  const meaningful = paths.filter((path) =>
    path.edges.some((edge) => MEANINGFUL_RELATIONSHIP_EDGE_TYPES.has(edge.type))
  );
  return meaningful.length ? meaningful : [];
}

function uniqueStrings(values: string[]) {
  return [...new Set(values.filter(Boolean))];
}
