from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class GraphNodeResponse(BaseModel):
    id: str
    type: str
    label: str
    data: dict[str, Any]


class GraphEdgeResponse(BaseModel):
    id: str
    source: str
    target: str
    type: str
    data: dict[str, Any]


class GraphResponse(BaseModel):
    nodes: list[GraphNodeResponse]
    edges: list[GraphEdgeResponse]
    summary: dict[str, Any] = Field(default_factory=dict)
    facets: dict[str, dict[str, int]] = Field(default_factory=dict)
    evidence_coverage: dict[str, Any] = Field(default_factory=dict)
    quality_warnings: list[str] = Field(default_factory=list)


class GraphImportResponse(BaseModel):
    status: str
    repo_id: str
    node_count: int
    edge_count: int


class GraphQueryRequest(BaseModel):
    name: str = Field(min_length=1)
    repo_id: str | None = None


class HarnessSummaryCardResponse(BaseModel):
    id: str
    label: str
    value: int | str
    detail: str


class HarnessMapItemResponse(BaseModel):
    id: str
    lane_id: str
    type: str
    label: str
    description: str
    path: str
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None
    commit_sha: str | None = None
    snippet: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class HarnessMapLaneResponse(BaseModel):
    id: str
    label: str
    description: str
    item_count: int
    items: list[HarnessMapItemResponse]


class HarnessMapFlowResponse(BaseModel):
    id: str
    source: str
    target: str
    type: str
    label: str
    evidence_id: str | None = None
    relation_source: str | None = None
    evidence_kind: str | None = None
    confidence: float | None = None
    display_default: bool = True


class HarnessMapResponse(BaseModel):
    schema_version: int
    policy_version: str | None = None
    repo_id: str
    run_id: str | None = None
    summary_cards: list[HarnessSummaryCardResponse]
    lanes: list[HarnessMapLaneResponse]
    flows: list[HarnessMapFlowResponse]
    evidence_coverage: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class AnalystSignalResponse(BaseModel):
    id: str
    type: str
    label: str
    description: str
    path: str
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None
    commit_sha: str | None = None
    snippet: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None
    related_item_ids: list[str] = Field(default_factory=list)


class AnalystRelatedItemResponse(BaseModel):
    id: str
    type: str
    label: str
    path: str
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None


class CapabilityClusterResponse(AnalystSignalResponse):
    capability_type: str
    related_workflows: list[AnalystRelatedItemResponse] = Field(default_factory=list)
    related_commands: list[AnalystRelatedItemResponse] = Field(default_factory=list)
    related_hooks: list[AnalystRelatedItemResponse] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class WorkflowSequenceStepResponse(AnalystSignalResponse):
    order: int
    step_kind: str
    instruction: str


class WorkflowSequenceResponse(AnalystSignalResponse):
    summary: str
    trigger: str
    phases: list[str] = Field(default_factory=list)
    steps: list[WorkflowSequenceStepResponse] = Field(default_factory=list)
    related_capabilities: list[AnalystRelatedItemResponse] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class EvolutionEventResponse(BaseModel):
    id: str
    event_type: str
    label: str
    summary: str
    path: str
    commit_sha: str | None = None
    date: str | None = None
    status: str | None = None
    category: str | None = None
    snippet: str | None = None


class EvolutionThemeResponse(BaseModel):
    id: str
    label: str
    summary: str
    event_count: int
    first_seen_commit: str | None = None
    latest_commit: str | None = None
    affected_paths: list[str] = Field(default_factory=list)
    representative_events: list[EvolutionEventResponse] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class AnalystBriefResponse(BaseModel):
    schema_version: int
    policy_version: str | None = None
    repo_id: str
    run_id: str | None = None
    title: str
    overview: str
    summary_cards: list[HarnessSummaryCardResponse] = Field(default_factory=list)
    control_surfaces: list[AnalystSignalResponse] = Field(default_factory=list)
    primary_capabilities: list[CapabilityClusterResponse] = Field(default_factory=list)
    workflow_sequences: list[WorkflowSequenceResponse] = Field(default_factory=list)
    evolution_themes: list[EvolutionThemeResponse] = Field(default_factory=list)
    evidence_coverage: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class WorkflowSequencesResponse(BaseModel):
    schema_version: int
    policy_version: str | None = None
    repo_id: str
    run_id: str | None = None
    sequences: list[WorkflowSequenceResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EvolutionThemesResponse(BaseModel):
    schema_version: int
    policy_version: str | None = None
    repo_id: str
    run_id: str | None = None
    themes: list[EvolutionThemeResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class GraphProjectionItemResponse(BaseModel):
    id: str
    type: str
    label: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None
    score: float = 0
    signals: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphProjectionGroupResponse(BaseModel):
    id: str
    type: str
    label: str
    description: str
    rank: float = 0
    metrics: dict[str, Any] = Field(default_factory=dict)
    items: list[GraphProjectionItemResponse] = Field(default_factory=list)


class GraphProjectionLinkResponse(BaseModel):
    source: str
    target: str
    type: str
    label: str
    count: int = 1
    strength: float = 1
    confidence: float = 1
    relation_source: str = "unknown"
    evidence_kind: str = "unknown"
    display_default: bool = True
    evidence_ids: list[str] = Field(default_factory=list)


class GraphProjectionResponse(BaseModel):
    schema_version: int
    policy_version: str | None = None
    repo_id: str
    run_id: str | None = None
    view: str
    title: str
    analyst_question: str
    health: dict[str, Any] = Field(default_factory=dict)
    groups: list[GraphProjectionGroupResponse] = Field(default_factory=list)
    links: list[GraphProjectionLinkResponse] = Field(default_factory=list)
    focus_items: list[GraphProjectionItemResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class OperationMapNodeResponse(BaseModel):
    id: str
    type: str
    label: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None
    commit_sha: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class OperationMapEdgeResponse(BaseModel):
    id: str
    source: str
    target: str
    type: str
    label: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None
    commit_sha: str | None = None
    detector_id: str
    confidence: float = 1
    display_default: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class OperationMapChainResponse(BaseModel):
    id: str
    label: str
    summary: str
    node_ids: list[str] = Field(default_factory=list)
    edge_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class OperationMapAliasResponse(BaseModel):
    id: str
    type: str
    label: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None


class OperationMapFlowResponse(BaseModel):
    id: str
    label: str
    summary: str
    entry_node_ids: list[str] = Field(default_factory=list)
    capability_node_ids: list[str] = Field(default_factory=list)
    runtime_node_ids: list[str] = Field(default_factory=list)
    agent_state_node_ids: list[str] = Field(default_factory=list)
    node_ids: list[str] = Field(default_factory=list)
    edge_ids: list[str] = Field(default_factory=list)
    activation_aliases: list[OperationMapAliasResponse] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: float = 0
    rank: float = 0
    warnings: list[str] = Field(default_factory=list)


class OperationMapOperationItemResponse(BaseModel):
    id: str
    type: str
    label: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None
    commit_sha: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class OperationMapTraceEdgeResponse(BaseModel):
    id: str
    operation_id: str
    source: str
    target: str
    source_label: str
    target_label: str
    source_type: str
    target_type: str
    type: str
    verb: str
    label: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None
    confidence: float = 0
    display_default: bool = True
    detector_id: str = ""


class OperationMapOperationResponse(BaseModel):
    id: str
    label: str
    summary: str
    completeness: str
    confidence: float = 0
    rank: float = 0
    entry_surfaces: list[OperationMapOperationItemResponse] = Field(default_factory=list)
    capabilities: list[OperationMapOperationItemResponse] = Field(default_factory=list)
    runtime_handlers: list[OperationMapOperationItemResponse] = Field(default_factory=list)
    delegated_agents: list[OperationMapOperationItemResponse] = Field(default_factory=list)
    prompt_templates: list[OperationMapOperationItemResponse] = Field(default_factory=list)
    state_stores: list[OperationMapOperationItemResponse] = Field(default_factory=list)
    evidence_nodes: list[OperationMapOperationItemResponse] = Field(default_factory=list)
    trace_edges: list[OperationMapTraceEdgeResponse] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    analyst_questions: list[str] = Field(default_factory=list)


class OperationMapResponse(BaseModel):
    schema_version: int
    repo_id: str
    run_id: str | None = None
    commit_sha: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)
    nodes: list[OperationMapNodeResponse] = Field(default_factory=list)
    edges: list[OperationMapEdgeResponse] = Field(default_factory=list)
    chains: list[OperationMapChainResponse] = Field(default_factory=list)
    flows: list[OperationMapFlowResponse] = Field(default_factory=list)
    operations: list[OperationMapOperationResponse] = Field(default_factory=list)
    quality: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class OperationProjectionNodeResponse(BaseModel):
    id: str
    type: str
    label: str
    stage: str
    stage_label: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: float | None = None
    commit_sha: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class OperationProjectionEdgeResponse(BaseModel):
    id: str
    source: str
    target: str
    type: str
    label: str
    source_label: str
    target_label: str
    source_stage: str
    target_stage: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: float = 0
    detector_id: str = ""
    display_role: str = "primary"
    metadata: dict[str, Any] = Field(default_factory=dict)


class OperationProjectionGroupResponse(BaseModel):
    id: str
    source: str
    target_stage: str
    type: str
    label: str
    source_label: str
    target_stage_label: str
    count: int
    target_labels: list[str] = Field(default_factory=list)
    target_summaries: list[dict[str, Any]] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: float = 0
    relations: list[OperationProjectionEdgeResponse] = Field(default_factory=list)
    display_role: str = "fanout"


class OperationProjectionRecursiveGroupResponse(BaseModel):
    id: str
    label: str
    stage: str
    stage_label: str
    count: int
    member_ids: list[str] = Field(default_factory=list)
    member_labels: list[str] = Field(default_factory=list)
    member_summaries: list[dict[str, Any]] = Field(default_factory=list)
    relations: list[OperationProjectionEdgeResponse] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: float = 0
    display_role: str = "recursive_group"


class OperationProjectionOperationResponse(BaseModel):
    id: str
    label: str
    summary: str
    completeness: str
    confidence: float = 0
    rank: float = 0
    stage_counts: dict[str, int] = Field(default_factory=dict)
    nodes: list[OperationProjectionNodeResponse] = Field(default_factory=list)
    edges: list[OperationProjectionEdgeResponse] = Field(default_factory=list)
    groups: list[OperationProjectionGroupResponse] = Field(default_factory=list)
    recursive_groups: list[OperationProjectionRecursiveGroupResponse] = Field(default_factory=list)
    supporting_relations: list[OperationProjectionEdgeResponse] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    analyst_questions: list[str] = Field(default_factory=list)
    projection_quality: dict[str, Any] = Field(default_factory=dict)
    confidence_breakdown: dict[str, Any] = Field(default_factory=dict)
    interpretation: dict[str, Any] = Field(default_factory=dict)
    related_operations: list[dict[str, Any]] = Field(default_factory=list)


class OperationProjectionResponse(BaseModel):
    schema_version: int
    policy_version: str
    repo_id: str
    run_id: str | None = None
    commit_sha: str | None = None
    source: str
    summary: dict[str, Any] = Field(default_factory=dict)
    operations: list[OperationProjectionOperationResponse] = Field(default_factory=list)
    quality: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class OperationReferenceResponse(BaseModel):
    id: str
    label: str
    summary: str
    completeness: str
    confidence: float = 0


class StartMapEntryResponse(BaseModel):
    id: str
    type: str
    label: str
    operation_id: str
    operation_label: str
    summary: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None
    confidence: float = 0
    completeness: str
    aliases: list[OperationMapAliasResponse] = Field(default_factory=list)
    connected_counts: dict[str, int] = Field(default_factory=dict)
    relation_types: list[str] = Field(default_factory=list)


class StartMapResponse(BaseModel):
    schema_version: int
    repo_id: str
    run_id: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)
    starts: list[StartMapEntryResponse] = Field(default_factory=list)
    operations: list[OperationReferenceResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SystemMapNodeResponse(BaseModel):
    id: str
    type: str
    label: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None
    operation_ids: list[str] = Field(default_factory=list)
    relation_count: int = 0


class SystemMapClusterResponse(BaseModel):
    id: str
    label: str
    description: str
    node_count: int = 0
    evidence_count: int = 0
    operation_count: int = 0
    nodes: list[SystemMapNodeResponse] = Field(default_factory=list)


class SystemMapRelationResponse(BaseModel):
    id: str
    source_cluster: str
    target_cluster: str
    type: str
    label: str
    count: int = 0
    evidence_count: int = 0
    confidence: float = 0


class SystemMapResponse(BaseModel):
    schema_version: int
    repo_id: str
    run_id: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)
    clusters: list[SystemMapClusterResponse] = Field(default_factory=list)
    relations: list[SystemMapRelationResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class OperationCanvasNodeResponse(OperationMapOperationItemResponse):
    group: str
    description: str = ""
    incoming_count: int = 0
    outgoing_count: int = 0
    evidence_count: int = 0


class OperationCanvasEdgeResponse(OperationMapTraceEdgeResponse):
    evidence_preview: str | None = None


class OperationCanvasResponse(BaseModel):
    schema_version: int
    repo_id: str
    run_id: str | None = None
    operation: OperationMapOperationResponse | None = None
    operations: list[OperationReferenceResponse] = Field(default_factory=list)
    depth: int = 1
    nodes: list[OperationCanvasNodeResponse] = Field(default_factory=list)
    edges: list[OperationCanvasEdgeResponse] = Field(default_factory=list)
    groups: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class EvidenceTraceStepResponse(BaseModel):
    id: str
    order: int
    source: str
    target: str
    source_label: str
    target_label: str
    source_type: str
    target_type: str
    edge_type: str
    verb: str
    detector_id: str
    confidence: float = 0
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None


class EvidenceTraceResponse(BaseModel):
    schema_version: int
    repo_id: str
    run_id: str | None = None
    operation: OperationMapOperationResponse | None = None
    operations: list[OperationReferenceResponse] = Field(default_factory=list)
    steps: list[EvidenceTraceStepResponse] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EvolutionStageResponse(BaseModel):
    id: str
    label: str
    summary: str
    event_count: int = 0
    theme_count: int = 0
    affected_paths: list[str] = Field(default_factory=list)
    representative_events: list[EvolutionEventResponse] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class EvolutionStagesResponse(BaseModel):
    schema_version: int
    repo_id: str
    run_id: str | None = None
    stages: list[EvolutionStageResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EvolutionLaneBucketResponse(BaseModel):
    id: str
    label: str
    start_date: str
    end_date: str
    count: int
    magnitude: int
    commit_count: int = 0
    event_ids: list[str] = Field(default_factory=list)
    sample_event_ids: list[str] = Field(default_factory=list)
    sample_subjects: list[str] = Field(default_factory=list)
    dominant_event_type: str | None = None


class EvolutionLaneTrackResponse(BaseModel):
    id: str
    label: str
    description: str
    count: int
    buckets: list[EvolutionLaneBucketResponse] = Field(default_factory=list)
    event_ids: list[str] = Field(default_factory=list)


class EvolutionLaneOperationResponse(BaseModel):
    id: str
    label: str
    summary: str
    completeness: str
    confidence: float = 0


class EvolutionLaneEntityResponse(BaseModel):
    id: str
    type: str
    label: str
    path: str
    line_start: int | None = None
    line_end: int | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    operation_id: str
    operation_label: str


class EvolutionLaneRelationResponse(BaseModel):
    id: str
    operation_id: str
    operation_label: str
    source: str
    target: str
    source_label: str
    target_label: str
    type: str
    verb: str
    path: str
    line_start: int | None = None
    line_end: int | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: float = 0


class EvolutionLaneImpactResponse(BaseModel):
    affected_operations: list[EvolutionLaneOperationResponse] = Field(default_factory=list)
    changed_entities: list[EvolutionLaneEntityResponse] = Field(default_factory=list)
    introduced_relations: list[EvolutionLaneRelationResponse] = Field(default_factory=list)
    affected_relations: list[EvolutionLaneRelationResponse] = Field(default_factory=list)
    removed_relations: list[EvolutionLaneRelationResponse] = Field(default_factory=list)


class EvolutionLaneEventResponse(BaseModel):
    id: str
    track_id: str
    track_label: str
    stage_id: str
    event_type: str
    label: str
    summary: str
    path: str
    commit_sha: str | None = None
    date: str | None = None
    status: str | None = None
    category: str | None = None
    snippet: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    impact: EvolutionLaneImpactResponse


class EvolutionLaneStageResponse(BaseModel):
    id: str
    label: str
    summary: str
    event_count: int
    theme_count: int
    track_counts: dict[str, int] = Field(default_factory=dict)
    start_date: str | None = None
    end_date: str | None = None
    affected_paths: list[str] = Field(default_factory=list)
    representative_event_ids: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class EvolutionLaneCommitResponse(BaseModel):
    commit_sha: str
    date: str | None = None
    subject: str
    event_count: int
    track_counts: dict[str, int] = Field(default_factory=dict)
    event_ids: list[str] = Field(default_factory=list)


class EvolutionLaneCoverageResponse(BaseModel):
    source: str
    artifact_used: bool = False
    artifact_reason: str | None = None
    analyzed_commit_count: int = 0
    total_commit_count: int | None = None
    history_truncated: bool = False
    history_limit: int | None = None
    oldest_commit: str | None = None
    newest_commit: str | None = None


class EvolutionLanesResponse(BaseModel):
    schema_version: int
    repo_id: str
    run_id: str | None = None
    granularity: str
    time_range: dict[str, str | None] = Field(default_factory=dict)
    coverage: EvolutionLaneCoverageResponse | None = None
    tracks: list[EvolutionLaneTrackResponse] = Field(default_factory=list)
    stages: list[EvolutionLaneStageResponse] = Field(default_factory=list)
    events: list[EvolutionLaneEventResponse] = Field(default_factory=list)
    commits: list[EvolutionLaneCommitResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EvolutionLaneEventsResponse(BaseModel):
    schema_version: int
    repo_id: str
    run_id: str | None = None
    page: int
    limit: int
    total: int
    events: list[EvolutionLaneEventResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EvolutionLaneCommitsResponse(BaseModel):
    schema_version: int
    repo_id: str
    run_id: str | None = None
    page: int
    limit: int
    total: int
    commits: list[EvolutionLaneCommitResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EvolutionSnippetResponse(BaseModel):
    repo_id: str
    commit_sha: str
    path: str
    status: str | None = None
    snippet: str | None = None
    warnings: list[str] = Field(default_factory=list)
