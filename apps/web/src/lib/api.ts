import { getDemoUnlockHeaders } from "@/lib/demo-access";

export const API_BASE_URL = stripTrailingSlash(
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8010"
);

export type ApiClientOptions = {
  baseUrl?: string;
  fetcher?: typeof fetch;
};

export type Repo = {
  repo_id: string;
  display_name: string;
  local_path: string;
  upstream_url: string | null;
  read_only: boolean;
  created_at: string;
  updated_at: string;
};

export type RepoCreate = {
  upstream_url: string;
  repo_id?: string | null;
  display_name?: string | null;
  local_path?: string | null;
};

export type RepoLatestRunReadiness = {
  status: "not_started" | "queued" | "running" | "succeeded" | "failed" | "canceled" | "unknown";
  run_id: string | null;
  updated_at: string | null;
};

export type RepoArtifactReadiness = {
  file_index: boolean;
  entity_index: boolean;
  operation_index: boolean;
  operation_projection: boolean;
  evolution_index: boolean;
  document_chunks: boolean;
  report_index: boolean;
  counts: Record<string, number>;
};

export type RepoQdrantReadiness = {
  status: "ready" | "missing" | "unavailable" | "dimension_mismatch";
  collection_name: string;
  point_count: number;
  embedding_dimension: number | null;
  detail: string | null;
};

export type RepoNeo4jReadiness = {
  status: "ready" | "missing" | "unavailable";
  node_count: number;
  edge_count: number;
  detail: string | null;
};

export type RepoSearchModeReadiness = {
  enabled: boolean;
  reason: string | null;
};

export type RepoReadiness = {
  repo_id: string;
  registered: boolean;
  repo_path_exists: boolean;
  analysis: RepoLatestRunReadiness;
  artifacts: RepoArtifactReadiness;
  qdrant: RepoQdrantReadiness;
  neo4j: RepoNeo4jReadiness;
  search_modes: Record<string, RepoSearchModeReadiness>;
};

export type HealthResponse = {
  status: string;
  service: string;
  environment: string;
};

export type DependencyHealth = {
  status: string;
  detail: string | null;
};

export type DependencyHealthResponse = {
  status: string;
  dependencies: Record<string, DependencyHealth>;
};

export type DemoStatusResponse = {
  mode: string;
  read_only: boolean;
  unlocked: boolean;
  daily_openai_usd_cap: number;
  daily_openai_usd_used: number;
  capabilities: Record<string, string>;
};

export type DemoUnlockResponse = {
  unlocked: boolean;
  message: string;
  capabilities: Record<string, string>;
};

export type DashboardSummaryStats = {
  repo_count: number;
  active_run_count: number;
  failed_run_count: number;
  ready_repo_count: number;
  attention_count: number;
  latest_activity_at: string | null;
};

export type DashboardDependencyIssue = {
  id: string;
  name: string;
  status: string;
  severity: string;
  detail: string | null;
};

export type DashboardAttentionItem = {
  id: string;
  severity: string;
  title: string;
  detail: string;
  cta_label: string;
  href: string;
  repo_id: string | null;
  run_id: string | null;
};

export type DashboardReadinessItem = {
  key: string;
  label: string;
  ready: boolean;
};

export type DashboardLatestChange = {
  label: string;
  detail: string;
  track_id: string | null;
  changed_at: string | null;
};

export type DashboardRepoInsight = {
  repo_id: string;
  display_name: string;
  local_path: string;
  read_only: boolean;
  latest_analysis_run_id: string | null;
  latest_analysis_status: string | null;
  latest_analysis_at: string | null;
  freshness_label: string;
  operation_count: number;
  complete_operation_count: number;
  partial_operation_count: number;
  incomplete_operation_count: number;
  evidence_count: number;
  artifact_count: number;
  readiness: DashboardReadinessItem[];
  latest_change: DashboardLatestChange | null;
  primary_href: string;
};

export type DashboardActivityItem = {
  id: string;
  kind: string;
  status: RunStatus;
  label: string;
  detail: string;
  target_label: string;
  href: string;
  repo_ids: string[];
  run_id: string;
  artifact_count: number;
  duration_seconds: number | null;
  updated_at: string;
};

export type DashboardSummary = {
  schema_version: number;
  generated_at: string;
  summary: DashboardSummaryStats;
  dependency_issues: DashboardDependencyIssue[];
  attention_items: DashboardAttentionItem[];
  repos: DashboardRepoInsight[];
  recent_activity: DashboardActivityItem[];
  diagnostics: Record<string, unknown>;
};

export type RunStatus = "queued" | "running" | "succeeded" | "failed" | "canceled" | string;

export type AnalysisRun = {
  run_id: string;
  repo_id: string | null;
  kind: string;
  status: RunStatus;
  metadata_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
};

export type AnalysisRunSummary = {
  run_id: string;
  repo_id: string | null;
  kind: string;
  status: RunStatus;
  artifact_count: number;
  artifact_keys: string[];
  latest_error: string | null;
  report_type: string | null;
  related_repo_ids: string[];
  created_at: string;
  updated_at: string;
};

export type AnalysisEvent = {
  event_id: string;
  run_id: string;
  sequence: number;
  event_type: string;
  message: string;
  payload_json: Record<string, unknown>;
  created_at: string;
};

export type Artifact = {
  artifact_id: string;
  kind: string;
  media_type: string;
  relative_path: string;
  sha256: string;
  size_bytes: number;
  repo_id: string | null;
  run_id: string | null;
  schema_version: number;
  created_at: string;
};

export type ArtifactRead<T = unknown> = {
  artifact: Artifact;
  content: T;
};

export type GraphNode = {
  id: string;
  type: string;
  label: string;
  data: Record<string, unknown>;
};

export type GraphEdge = {
  id: string;
  source: string;
  target: string;
  type: string;
  data: Record<string, unknown>;
};

export type GraphResponse = {
  nodes: GraphNode[];
  edges: GraphEdge[];
  summary?: Record<string, unknown>;
  facets?: {
    node_types?: Record<string, number>;
    edge_types?: Record<string, number>;
  };
  evidence_coverage?: Record<string, unknown>;
  quality_warnings?: string[];
};

export type GraphView = "overview" | "workflow" | "skill_command" | "evolution" | "operation";
export type GraphProjectionView = Exclude<GraphView, "operation">;

export type GraphProjectionItem = {
  id: string;
  type: string;
  label: string;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
  score: number;
  signals: string[];
  metadata: Record<string, unknown>;
};

export type GraphProjectionGroup = {
  id: string;
  type: string;
  label: string;
  description: string;
  rank: number;
  metrics: Record<string, unknown>;
  items: GraphProjectionItem[];
};

export type GraphProjectionLink = {
  source: string;
  target: string;
  type: string;
  label: string;
  count: number;
  strength: number;
  confidence: number;
  relation_source: string;
  evidence_kind: string;
  display_default: boolean;
  evidence_ids: string[];
};

export type GraphProjectionResponse = {
  schema_version: number;
  policy_version?: string | null;
  repo_id: string;
  run_id: string | null;
  view: GraphProjectionView;
  title: string;
  analyst_question: string;
  health: Record<string, unknown>;
  groups: GraphProjectionGroup[];
  links: GraphProjectionLink[];
  focus_items: GraphProjectionItem[];
  warnings: string[];
};

export type OperationMapNode = {
  id: string;
  type: string;
  label: string;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
  commit_sha: string | null;
  metadata: Record<string, unknown>;
};

export type OperationMapEdge = {
  id: string;
  source: string;
  target: string;
  type: string;
  label: string;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
  commit_sha: string | null;
  detector_id: string;
  confidence: number;
  display_default: boolean;
  metadata: Record<string, unknown>;
};

export type OperationMapChain = {
  id: string;
  label: string;
  summary: string;
  node_ids: string[];
  edge_ids: string[];
  evidence_ids: string[];
};

export type OperationMapAlias = {
  id: string;
  type: string;
  label: string;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
};

export type OperationMapFlow = {
  id: string;
  label: string;
  summary: string;
  entry_node_ids: string[];
  capability_node_ids: string[];
  runtime_node_ids: string[];
  agent_state_node_ids: string[];
  node_ids: string[];
  edge_ids: string[];
  activation_aliases: OperationMapAlias[];
  evidence_ids: string[];
  confidence: number;
  rank: number;
  warnings: string[];
};

export type OperationMapOperationItem = {
  id: string;
  type: string;
  label: string;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
  commit_sha: string | null;
  metadata: Record<string, unknown>;
};

export type OperationMapTraceEdge = {
  id: string;
  operation_id: string;
  source: string;
  target: string;
  source_label: string;
  target_label: string;
  source_type: string;
  target_type: string;
  type: string;
  verb: string;
  label: string;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
  confidence: number;
  display_default: boolean;
  detector_id: string;
};

export type OperationMapOperation = {
  id: string;
  label: string;
  summary: string;
  completeness: "complete" | "partial" | "incomplete" | "inferred" | "unsupported" | string;
  confidence: number;
  rank: number;
  entry_surfaces: OperationMapOperationItem[];
  capabilities: OperationMapOperationItem[];
  runtime_handlers: OperationMapOperationItem[];
  delegated_agents: OperationMapOperationItem[];
  prompt_templates: OperationMapOperationItem[];
  state_stores: OperationMapOperationItem[];
  evidence_nodes: OperationMapOperationItem[];
  trace_edges: OperationMapTraceEdge[];
  evidence_ids: string[];
  warnings: string[];
  analyst_questions: string[];
};

export type OperationMapResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  commit_sha: string | null;
  summary: Record<string, unknown>;
  nodes: OperationMapNode[];
  edges: OperationMapEdge[];
  chains: OperationMapChain[];
  flows: OperationMapFlow[];
  operations: OperationMapOperation[];
  quality: Record<string, unknown>;
  warnings: string[];
};

export type OperationProjectionNode = {
  id: string;
  type: string;
  label: string;
  stage: string;
  stage_label: string;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_ids: string[];
  confidence: number | null;
  commit_sha: string | null;
  metadata: Record<string, unknown>;
};

export type OperationProjectionEdge = {
  id: string;
  source: string;
  target: string;
  type: string;
  label: string;
  source_label: string;
  target_label: string;
  source_stage: string;
  target_stage: string;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_ids: string[];
  confidence: number;
  detector_id: string;
  display_role: string;
  metadata: Record<string, unknown>;
};

export type OperationProjectionGroup = {
  id: string;
  source: string;
  target_stage: string;
  type: string;
  label: string;
  source_label: string;
  target_stage_label: string;
  count: number;
  target_labels: string[];
  target_summaries: Array<{
    id: string;
    type: string;
    label: string;
    path: string | null;
    line_start: number | null;
    line_end: number | null;
    evidence_ids: string[];
  }>;
  evidence_ids: string[];
  confidence: number;
  relations: OperationProjectionEdge[];
  display_role: string;
};

export type OperationProjectionRecursiveGroup = {
  id: string;
  label: string;
  stage: string;
  stage_label: string;
  count: number;
  member_ids: string[];
  member_labels: string[];
  member_summaries: Array<{
    id: string;
    type: string;
    label: string;
    path: string | null;
    line_start: number | null;
    line_end: number | null;
    evidence_ids: string[];
  }>;
  relations: OperationProjectionEdge[];
  evidence_ids: string[];
  confidence: number;
  display_role: string;
};

export type OperationProjectionConfidenceLane = {
  id: string;
  label: string;
  status: string;
  count: number;
  detail: string;
};

export type OperationProjectionLowConfidenceEdge = {
  id: string;
  label: string;
  source_label: string;
  target_label: string;
  confidence: number;
};

export type OperationProjectionConfidenceBreakdown = {
  score: number;
  method: string;
  visible_edge_count: number;
  visible_edge_average: number | null;
  completeness: string;
  complete_when: string;
  lanes: OperationProjectionConfidenceLane[];
  low_confidence_edges: OperationProjectionLowConfidenceEdge[];
  notes: string[];
};

export type OperationProjectionInterpretationSignal = {
  id: string;
  label: string;
  value: string;
  detail: string;
};

export type OperationProjectionInterpretation = {
  shape: string;
  summary: string;
  method: string;
  signals: OperationProjectionInterpretationSignal[];
  metrics: Record<string, unknown>;
};

export type OperationProjectionRelatedItem = {
  id: string;
  label: string;
  stage: string;
  relation_type: string;
};

export type OperationProjectionRelatedOperation = {
  operation_id: string;
  label: string;
  shared_count: number;
  relation_types: string[];
  shared_items: OperationProjectionRelatedItem[];
  summary: string;
};

export type OperationProjectionOperation = {
  id: string;
  label: string;
  summary: string;
  completeness: "complete" | "partial" | "incomplete" | "inferred" | "unsupported" | string;
  confidence: number;
  rank: number;
  stage_counts: Record<string, number>;
  nodes: OperationProjectionNode[];
  edges: OperationProjectionEdge[];
  groups: OperationProjectionGroup[];
  recursive_groups?: OperationProjectionRecursiveGroup[];
  supporting_relations: OperationProjectionEdge[];
  evidence_ids: string[];
  warnings: string[];
  analyst_questions: string[];
  projection_quality: Record<string, unknown>;
  confidence_breakdown?: OperationProjectionConfidenceBreakdown;
  interpretation?: OperationProjectionInterpretation;
  related_operations?: OperationProjectionRelatedOperation[];
};

export type OperationProjectionResponse = {
  schema_version: number;
  policy_version: string;
  repo_id: string;
  run_id: string | null;
  commit_sha: string | null;
  source: string;
  summary: Record<string, unknown>;
  operations: OperationProjectionOperation[];
  quality: Record<string, unknown>;
  warnings: string[];
};

export type OperationReference = {
  id: string;
  label: string;
  summary: string;
  completeness: string;
  confidence: number;
};

export type StartMapEntry = {
  id: string;
  type: string;
  label: string;
  operation_id: string;
  operation_label: string;
  summary: string;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
  confidence: number;
  completeness: string;
  aliases: OperationMapAlias[];
  connected_counts: Record<string, number>;
  relation_types: string[];
};

export type StartMapResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  summary: Record<string, unknown>;
  starts: StartMapEntry[];
  operations: OperationReference[];
  warnings: string[];
};

export type SystemMapNode = {
  id: string;
  type: string;
  label: string;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
  operation_ids: string[];
  relation_count: number;
};

export type SystemMapCluster = {
  id: string;
  label: string;
  description: string;
  node_count: number;
  evidence_count: number;
  operation_count: number;
  nodes: SystemMapNode[];
};

export type SystemMapRelation = {
  id: string;
  source_cluster: string;
  target_cluster: string;
  type: string;
  label: string;
  count: number;
  evidence_count: number;
  confidence: number;
};

export type SystemMapResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  summary: Record<string, unknown>;
  clusters: SystemMapCluster[];
  relations: SystemMapRelation[];
  warnings: string[];
};

export type OperationCanvasNode = OperationMapOperationItem & {
  group: string;
  description: string;
  incoming_count: number;
  outgoing_count: number;
  evidence_count: number;
};

export type OperationCanvasEdge = OperationMapTraceEdge & {
  evidence_preview: string | null;
};

export type OperationCanvasResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  operation: OperationMapOperation | null;
  operations: OperationReference[];
  depth: number;
  nodes: OperationCanvasNode[];
  edges: OperationCanvasEdge[];
  groups: Record<string, string>;
  warnings: string[];
};

export type EvidenceTraceStep = {
  id: string;
  order: number;
  source: string;
  target: string;
  source_label: string;
  target_label: string;
  source_type: string;
  target_type: string;
  edge_type: string;
  verb: string;
  detector_id: string;
  confidence: number;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
};

export type EvidenceTraceResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  operation: OperationMapOperation | null;
  operations: OperationReference[];
  steps: EvidenceTraceStep[];
  evidence_ids: string[];
  warnings: string[];
};

export type HarnessSummaryCard = {
  id: string;
  label: string;
  value: string | number;
  detail: string;
};

export type HarnessMapItem = {
  id: string;
  lane_id: string;
  type: string;
  label: string;
  description: string;
  path: string;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
  commit_sha: string | null;
  snippet: string | null;
  metadata: Record<string, unknown>;
};

export type HarnessMapLane = {
  id: string;
  label: string;
  description: string;
  item_count: number;
  items: HarnessMapItem[];
};

export type HarnessMapFlow = {
  id: string;
  source: string;
  target: string;
  type: string;
  label: string;
  evidence_id: string | null;
  relation_source?: string | null;
  evidence_kind?: string | null;
  confidence?: number | null;
  display_default?: boolean;
};

export type HarnessMapResponse = {
  schema_version: number;
  policy_version?: string | null;
  repo_id: string;
  run_id: string | null;
  summary_cards: HarnessSummaryCard[];
  lanes: HarnessMapLane[];
  flows: HarnessMapFlow[];
  evidence_coverage: Record<string, unknown>;
  warnings: string[];
};

export type AnalystSignal = {
  id: string;
  type: string;
  label: string;
  description: string;
  path: string;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
  commit_sha: string | null;
  snippet: string | null;
  metadata: Record<string, unknown>;
  reason: string | null;
  related_item_ids: string[];
};

export type AnalystRelatedItem = {
  id: string;
  type: string;
  label: string;
  path: string;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
};

export type CapabilityCluster = AnalystSignal & {
  capability_type: string;
  related_workflows: AnalystRelatedItem[];
  related_commands: AnalystRelatedItem[];
  related_hooks: AnalystRelatedItem[];
  evidence_ids: string[];
};

export type WorkflowSequenceStep = AnalystSignal & {
  order: number;
  step_kind: string;
  instruction: string;
};

export type WorkflowSequence = AnalystSignal & {
  summary: string;
  trigger: string;
  phases: string[];
  steps: WorkflowSequenceStep[];
  related_capabilities: AnalystRelatedItem[];
  evidence_ids: string[];
};

export type EvolutionEvent = {
  id: string;
  event_type: string;
  label: string;
  summary: string;
  path: string;
  commit_sha: string | null;
  date: string | null;
  status: string | null;
  category: string | null;
  snippet: string | null;
};

export type EvolutionTheme = {
  id: string;
  label: string;
  summary: string;
  event_count: number;
  first_seen_commit: string | null;
  latest_commit: string | null;
  affected_paths: string[];
  representative_events: EvolutionEvent[];
  evidence_refs: string[];
};

export type AnalystBriefResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  title: string;
  overview: string;
  summary_cards: HarnessSummaryCard[];
  control_surfaces: AnalystSignal[];
  primary_capabilities: CapabilityCluster[];
  workflow_sequences: WorkflowSequence[];
  evolution_themes: EvolutionTheme[];
  evidence_coverage: Record<string, unknown>;
  warnings: string[];
};

export type WorkflowSequencesResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  sequences: WorkflowSequence[];
  warnings: string[];
};

export type EvolutionThemesResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  themes: EvolutionTheme[];
  warnings: string[];
};

export type EvolutionStage = {
  id: string;
  label: string;
  summary: string;
  event_count: number;
  theme_count: number;
  affected_paths: string[];
  representative_events: EvolutionEvent[];
  evidence_refs: string[];
};

export type EvolutionStagesResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  stages: EvolutionStage[];
  warnings: string[];
};

export type EvolutionLaneBucket = {
  id: string;
  label: string;
  start_date: string;
  end_date: string;
  count: number;
  magnitude: number;
  commit_count: number;
  event_ids: string[];
  sample_event_ids: string[];
  sample_subjects: string[];
  dominant_event_type: string | null;
};

export type EvolutionLaneTrack = {
  id: string;
  label: string;
  description: string;
  count: number;
  buckets: EvolutionLaneBucket[];
  event_ids: string[];
};

export type EvolutionLaneOperation = {
  id: string;
  label: string;
  summary: string;
  completeness: string;
  confidence: number;
};

export type EvolutionLaneEntity = {
  id: string;
  type: string;
  label: string;
  path: string;
  line_start: number | null;
  line_end: number | null;
  evidence_ids: string[];
  operation_id: string;
  operation_label: string;
};

export type EvolutionLaneRelation = {
  id: string;
  operation_id: string;
  operation_label: string;
  source: string;
  target: string;
  source_label: string;
  target_label: string;
  type: string;
  verb: string;
  path: string;
  line_start: number | null;
  line_end: number | null;
  evidence_ids: string[];
  confidence: number;
};

export type EvolutionLaneImpact = {
  affected_operations: EvolutionLaneOperation[];
  changed_entities: EvolutionLaneEntity[];
  introduced_relations: EvolutionLaneRelation[];
  affected_relations: EvolutionLaneRelation[];
  removed_relations: EvolutionLaneRelation[];
};

export type EvolutionLaneEvent = {
  id: string;
  track_id: string;
  track_label: string;
  stage_id: string;
  event_type: string;
  label: string;
  summary: string;
  path: string;
  commit_sha: string | null;
  date: string | null;
  status: string | null;
  category: string | null;
  snippet: string | null;
  evidence_refs: string[];
  impact: EvolutionLaneImpact;
};

export type EvolutionLaneStage = {
  id: string;
  label: string;
  summary: string;
  event_count: number;
  theme_count: number;
  track_counts: Record<string, number>;
  start_date: string | null;
  end_date: string | null;
  affected_paths: string[];
  representative_event_ids: string[];
  evidence_refs: string[];
};

export type EvolutionLaneCommit = {
  commit_sha: string;
  date: string | null;
  subject: string;
  event_count: number;
  track_counts: Record<string, number>;
  event_ids: string[];
};

export type EvolutionLaneCoverage = {
  source: string;
  artifact_used: boolean;
  artifact_reason: string | null;
  analyzed_commit_count: number;
  total_commit_count: number | null;
  history_truncated: boolean;
  history_limit: number | null;
  oldest_commit: string | null;
  newest_commit: string | null;
};

export type EvolutionLanesResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  granularity: string;
  time_range: { start: string | null; end: string | null };
  coverage: EvolutionLaneCoverage | null;
  tracks: EvolutionLaneTrack[];
  stages: EvolutionLaneStage[];
  events: EvolutionLaneEvent[];
  commits: EvolutionLaneCommit[];
  warnings: string[];
};

export type EvolutionLaneEventsResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  page: number;
  limit: number;
  total: number;
  events: EvolutionLaneEvent[];
  warnings: string[];
};

export type EvolutionLaneCommitsResponse = {
  schema_version: number;
  repo_id: string;
  run_id: string | null;
  page: number;
  limit: number;
  total: number;
  commits: EvolutionLaneCommit[];
  warnings: string[];
};

export type EvolutionSnippetResponse = {
  repo_id: string;
  commit_sha: string;
  path: string;
  status: string | null;
  snippet: string | null;
  warnings: string[];
};

export type SemanticSearchMode = "dense" | "hybrid";

export type SemanticSearchHit = {
  score: number;
  repo_id: string;
  run_id: string | null;
  commit_sha: string | null;
  path: string;
  line_start: number;
  line_end: number;
  heading_path: string[];
  entity_type: string;
  entity_id: string;
  entity_name: string | null;
  chunk_type: string;
  chunk_hash: string;
  text_hash: string;
  evidence_id: string | null;
  evidence_ids?: string[];
  source_path?: string | null;
  line_range?: [number, number] | null;
  rank_reason?: string | null;
  sort_date?: string | null;
  text_preview: string | null;
  payload: Record<string, unknown>;
};

export type SemanticSearchResponse = {
  repo_id: string;
  query: string;
  mode: SemanticSearchMode;
  collection_name: string;
  hits: SemanticSearchHit[];
};

export type SemanticMapFacet = {
  value: string;
  count: number;
};

export type SemanticMapPath = {
  path: string;
  count: number;
  entity_types: Record<string, number>;
  chunk_types: Record<string, number>;
  top_heading_paths: string[];
};

export type SemanticMapSample = {
  path: string;
  line_start: number;
  line_end: number;
  entity_type: string;
  chunk_type: string;
  heading_path: string[];
  evidence_id: string | null;
  harness_signal_score: number;
  text_preview: string | null;
};

export type SemanticMapResponse = {
  repo_id: string;
  collection_name: string;
  point_count: number;
  embedding_dimension: number | null;
  facets: Record<string, SemanticMapFacet[]>;
  paths: SemanticMapPath[];
  samples: SemanticMapSample[];
  warnings: string[];
};

export type SemanticSearchInput = {
  repo_id: string;
  query: string;
  mode?: SemanticSearchMode;
  limit?: number;
  top_k?: number;
  entity_type?: string;
  chunk_type?: string;
};

export type ExactSearchHit = {
  repo_id: string;
  path: string;
  line_start: number;
  line_end: number;
  text: string;
  score: number;
  evidence_id: string | null;
  evidence_ids?: string[];
  source_path?: string | null;
  line_range?: [number, number] | null;
  rank_reason?: string | null;
  sort_date?: string | null;
};

export type ExactSearchResponse = {
  repo_id: string;
  query: string;
  hits: ExactSearchHit[];
};

export type GraphSearchHit = {
  repo_id: string;
  node_id: string;
  node_type: string;
  label: string;
  score: number;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  evidence_id: string | null;
  evidence_ids?: string[];
  source_path?: string | null;
  line_range?: [number | null, number | null] | null;
  rank_reason?: string | null;
  sort_date?: string | null;
  data: Record<string, unknown>;
};

export type GraphSearchResponse = {
  repo_id: string;
  query: string;
  hits: GraphSearchHit[];
};

export type HybridSearchResponse = {
  repo_id: string;
  query: string;
  exact_hits: ExactSearchHit[];
  semantic_hits: SemanticSearchHit[];
  graph_hits: GraphSearchHit[];
  errors: string[];
};

export type InvestigateOutputMode = "find_evidence" | "answer";

export type InvestigateSearchInput = {
  repo_id: string;
  query: string;
  output_mode?: InvestigateOutputMode;
  intent_mode?: "auto" | "find_evidence" | "answer";
  limit?: number;
  force_retrievers?: string[];
};

export type InvestigateSearchResponse = {
  repo_id: string;
  query: string;
  query_type: string;
  retrieval_query: string;
  retrieval_plan: AskRetrievalPlan;
  exact_hits: ExactSearchHit[];
  semantic_hits: SemanticSearchHit[];
  graph_hits: GraphSearchHit[];
  graph_paths: GraphRagPath[];
  evidence_ids: string[];
  errors: string[];
  observability: Record<string, unknown>;
  answer: string | null;
  answer_segments: AskAnswerSegment[];
  answer_blocks: AskAnswerBlock[];
  claims: AskClaim[];
  key_findings: string[];
  confidence: string | null;
  gaps: string[];
  evidence: AskEvidence[];
  retrieval_errors: string[];
  unsupported_claims: string[];
};

export type GraphRagPathNode = {
  id: string;
  type: string;
  label: string;
  evidence_id: string | null;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  data: Record<string, unknown>;
};

export type GraphRagPathEdge = {
  id: string;
  source: string;
  target: string;
  type: string;
  evidence_id: string | null;
  confidence: number | null;
  data: Record<string, unknown>;
};

export type GraphRagPath = {
  id: string;
  seed_id: string;
  nodes: GraphRagPathNode[];
  edges: GraphRagPathEdge[];
  evidence_ids: string[];
  explanation: string;
};

export type GraphRagResponse = {
  repo_id: string;
  query: string;
  semantic_hits: SemanticSearchHit[];
  graph_paths: GraphRagPath[];
  evidence_ids: string[];
  errors: string[];
};

export type GraphRagInput = {
  repo_id: string;
  query: string;
  semantic_mode?: SemanticSearchMode;
  limit?: number;
  entity_type?: string;
  chunk_type?: string;
  path_limit?: number;
};

export type SearchInvestigationResultRef = {
  source: string;
  result_type: string;
  evidence_id?: string | null;
  evidence_ids?: string[];
  repo_id?: string | null;
  path?: string | null;
  line_start?: number | null;
  line_end?: number | null;
  label: string;
  score?: number | null;
  entity_id?: string | null;
};

export type SearchInvestigation = {
  investigation_id: string;
  title: string;
  repo_id: string | null;
  query: string;
  mode: string;
  filters_json: Record<string, unknown>;
  selected_results_json: SearchInvestigationResultRef[];
  created_at: string;
  updated_at: string;
};

export type SearchInvestigationInput = {
  title: string;
  repo_id?: string | null;
  query: string;
  mode: string;
  filters_json?: Record<string, unknown>;
  selected_results_json?: SearchInvestigationResultRef[];
};

export type SearchInvestigationUpdate = Partial<SearchInvestigationInput>;

export type AskEvidence = {
  source: "exact" | "semantic" | "graph" | "graphrag" | "operation" | "evolution";
  repo_id: string;
  label: string;
  path: string | null;
  line_start: number | null;
  line_end: number | null;
  preview: string | null;
  score: number;
  evidence_id: string | null;
  metadata: Record<string, unknown>;
};

export type AskQuestionType =
  | "operation_flow"
  | "definition"
  | "comparison"
  | "evolution"
  | "source_file"
  | "general"
  | string;

export type AskRetrievalPlan = {
  question_type: string;
  classifier: string;
  primary: string[];
  fallback: string[];
  skipped: Array<{ retriever: string; reason: string }>;
};

export type AskAnswerBlock = {
  kind: string;
  title: string;
  text: string | null;
  items: Array<Record<string, unknown>>;
  columns: string[];
  rows: Array<Record<string, unknown>>;
  metadata: Record<string, unknown>;
};

export type AskClaim = {
  text: string;
  evidence_ids: string[];
  supported: boolean;
  unsupported_reason: string | null;
};

export type AskAnswerSegment = {
  text: string;
  evidence_ids: string[];
};

export type AskResponse = {
  run_id: string | null;
  question: string;
  repo_ids: string[];
  question_type: AskQuestionType;
  retrieval_plan: AskRetrievalPlan;
  answer: string;
  answer_segments: AskAnswerSegment[];
  answer_blocks: AskAnswerBlock[];
  claims: AskClaim[];
  key_findings: string[];
  graph_paths: string[];
  confidence: string;
  gaps: string[];
  evidence: AskEvidence[];
  retrieval_errors: string[];
  unsupported_claims: string[];
};

export type EvidenceResponse = {
  evidence_id: string;
  repo_id: string;
  artifact_id: string | null;
  source_path: string;
  path: string;
  start_line: number | null;
  end_line: number | null;
  line_start: number | null;
  line_end: number | null;
  commit_hash: string | null;
  evidence_kind: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
  snippet: string | null;
};

export type ReportType =
  | "repo_teardown"
  | "workflow_map"
  | "evolution_timeline"
  | "comparison"
  | "onboarding_guide";

export type ReportResponse = {
  report_id: string;
  report_type: string;
  status: string;
  artifact_id: string;
  evidence_check_artifact_id: string;
  markdown: string;
  evidence_check: Record<string, unknown>;
};

export type ReportRunResponse = {
  run_id: string;
  kind: string;
  status: RunStatus;
  report_type: string;
  repo_ids: string[];
  events_url: string;
  websocket_url: string;
};

export type ReportListItem = {
  report_id: string;
  title: string;
  status: string;
  report_type: string | null;
  repo_ids: string[];
  run_id: string | null;
  artifact_id: string | null;
  evidence_check_artifact_id: string | null;
  created_at: string;
  updated_at: string;
};

export type PlaceholderResponse = {
  name: string;
  status: string;
  message: string;
};

export type FileIndexEntry = {
  path: string;
  size_bytes?: number;
  size?: number;
  extension?: string;
  likely_category?: string;
  category?: string;
  is_markdown?: boolean;
  is_source?: boolean;
  is_config?: boolean;
};

export type EntityMapEntry = {
  entity_id?: string;
  id?: string;
  entity_type?: string;
  type?: string;
  name?: string;
  path?: string;
  line_start?: number;
  line_end?: number;
  evidence_ref?: string;
  metadata?: Record<string, unknown>;
};

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(message: string, status: number, detail: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export class ApiNetworkError extends Error {
  baseUrl: string;
  path: string;
  originalError: unknown;

  constructor(message: string, baseUrl: string, path: string, originalError: unknown) {
    super(message);
    this.name = "ApiNetworkError";
    this.baseUrl = baseUrl;
    this.path = path;
    this.originalError = originalError;
  }
}

export function createApiClient(options: ApiClientOptions = {}) {
  const baseUrl = stripTrailingSlash(options.baseUrl ?? API_BASE_URL);
  const fetcher = options.fetcher ?? fetch;

  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers = new Headers(init.headers);
    if (!headers.has("accept")) headers.set("accept", "application/json");
    if (init.body && !headers.has("content-type")) headers.set("content-type", "application/json");
    for (const [key, value] of Object.entries(getDemoUnlockHeaders())) {
      if (value && !headers.has(key)) headers.set(key, value);
    }

    let response: Response;
    try {
      response = await fetcher(`${baseUrl}${path}`, { ...init, headers });
    } catch (error) {
      throw new ApiNetworkError(formatNetworkError(baseUrl, path, error), baseUrl, path, error);
    }
    if (!response.ok) {
      const detail = await readErrorBody(response);
      throw new ApiError(formatApiError(response.status, detail), response.status, detail);
    }
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  return {
    baseUrl,
    getHealth: () => request<HealthResponse>("/api/health"),
    getDependencyHealth: () => request<DependencyHealthResponse>("/api/health/dependencies"),
    getDemoStatus: () => request<DemoStatusResponse>("/api/demo/status"),
    unlockDemo: (code: string) =>
      request<DemoUnlockResponse>("/api/demo/unlock", {
        method: "POST",
        body: JSON.stringify({ code })
      }),
    getDashboardSummary: () => request<DashboardSummary>("/api/dashboard/analyst-summary"),
    listRepos: () => request<Repo[]>("/api/repos"),
    createRepo: (repo: RepoCreate) =>
      request<Repo>("/api/repos", { method: "POST", body: JSON.stringify(repo) }),
    getRepo: (repoId: string) => request<Repo>(`/api/repos/${encodeURIComponent(repoId)}`),
    getRepoReadiness: (repoId: string) =>
      request<RepoReadiness>(`/api/repos/${encodeURIComponent(repoId)}/readiness`),
    analyzeRepo: (repoId: string) =>
      request<AnalysisRun>(`/api/repos/${encodeURIComponent(repoId)}/analyze`, {
        method: "POST"
      }),
    indexQdrant: (repoId: string) =>
      request<{
        status: string;
        repo_id: string;
        run_id: string | null;
        collection_name: string;
        chunk_count: number;
      }>(`/api/repos/${encodeURIComponent(repoId)}/index/qdrant`, { method: "POST" }),
    indexNeo4j: (repoId: string) =>
      request<{ status: string; repo_id: string; node_count: number; edge_count: number }>(
        `/api/repos/${encodeURIComponent(repoId)}/index/neo4j`,
        { method: "POST" }
      ),
    listRunSummaries: (input?: { repo_id?: string; limit?: number }) => {
      const params = new URLSearchParams();
      if (input?.repo_id) params.set("repo_id", input.repo_id);
      if (input?.limit) params.set("limit", String(input.limit));
      const suffix = params.toString() ? `?${params.toString()}` : "";
      return request<AnalysisRunSummary[]>(`/api/runs/summary${suffix}`);
    },
    getRun: (runId: string) => request<AnalysisRun>(`/api/runs/${encodeURIComponent(runId)}`),
    getRunEvents: (runId: string) =>
      request<AnalysisEvent[]>(`/api/runs/${encodeURIComponent(runId)}/events`),
    readArtifact: <T = unknown>(artifactId: string) =>
      request<ArtifactRead<T>>(`/api/artifacts/${encodeURIComponent(artifactId)}`),
    getRepoOperationProjection: (repoId: string) =>
      request<OperationProjectionResponse>(
        `/api/repos/${encodeURIComponent(repoId)}/operation-projection`
      ),
    getRepoAnalystBrief: (repoId: string) =>
      request<AnalystBriefResponse>(`/api/repos/${encodeURIComponent(repoId)}/analyst-brief`),
    getRepoEvolutionStages: (repoId: string) =>
      request<EvolutionStagesResponse>(`/api/repos/${encodeURIComponent(repoId)}/evolution-stages`),
    getRepoEvolutionLanes: (repoId: string) =>
      request<EvolutionLanesResponse>(`/api/repos/${encodeURIComponent(repoId)}/evolution-lanes`),
    getRepoEvolutionEvents: (
      repoId: string,
      input?: {
        stage_id?: string | null;
        track_id?: string | null;
        bucket_id?: string | null;
        page?: number;
        limit?: number;
      }
    ) => {
      const params = new URLSearchParams();
      if (input?.stage_id) params.set("stage_id", input.stage_id);
      if (input?.track_id) params.set("track_id", input.track_id);
      if (input?.bucket_id) params.set("bucket_id", input.bucket_id);
      if (input?.page) params.set("page", String(input.page));
      if (input?.limit) params.set("limit", String(input.limit));
      const suffix = params.toString() ? `?${params.toString()}` : "";
      return request<EvolutionLaneEventsResponse>(
        `/api/repos/${encodeURIComponent(repoId)}/evolution-events${suffix}`
      );
    },
    getRepoEvolutionCommits: (
      repoId: string,
      input?: { stage_id?: string | null; page?: number; limit?: number }
    ) => {
      const params = new URLSearchParams();
      if (input?.stage_id) params.set("stage_id", input.stage_id);
      if (input?.page) params.set("page", String(input.page));
      if (input?.limit) params.set("limit", String(input.limit));
      const suffix = params.toString() ? `?${params.toString()}` : "";
      return request<EvolutionLaneCommitsResponse>(
        `/api/repos/${encodeURIComponent(repoId)}/evolution-commits${suffix}`
      );
    },
    getRepoEvolutionSnippet: (
      repoId: string,
      input: { commit_sha: string; path: string; status?: string | null }
    ) => {
      const params = new URLSearchParams({ commit_sha: input.commit_sha, path: input.path });
      if (input.status) params.set("status", input.status);
      return request<EvolutionSnippetResponse>(
        `/api/repos/${encodeURIComponent(repoId)}/evolution-snippet?${params.toString()}`
      );
    },
    investigateSearch: (input: InvestigateSearchInput) =>
      request<InvestigateSearchResponse>("/api/search/investigate", {
        method: "POST",
        body: JSON.stringify(input)
      }),
    listReports: (input?: {
      repo_id?: string;
      kind?: string;
      status?: string;
      run_id?: string;
      limit?: number;
    }) => {
      const params = new URLSearchParams();
      if (input?.repo_id) params.set("repo_id", input.repo_id);
      if (input?.kind) params.set("kind", input.kind);
      if (input?.status) params.set("status", input.status);
      if (input?.run_id) params.set("run_id", input.run_id);
      if (input?.limit) params.set("limit", String(input.limit));
      const suffix = params.toString() ? `?${params.toString()}` : "";
      return request<ReportListItem[]>(`/api/reports${suffix}`);
    },
    getReport: (reportId: string) =>
      request<ReportResponse>(`/api/reports/${encodeURIComponent(reportId)}`),
    getEvidence: (evidenceId: string) =>
      request<EvidenceResponse>(`/api/evidence/${encodeURIComponent(evidenceId)}`),
    compare: (input: { repo_ids: string[]; title?: string | null; prompt?: string | null }) =>
      request<ReportRunResponse>("/api/compare", { method: "POST", body: JSON.stringify(input) })
  };
}

export const apiClient = createApiClient();

async function readErrorBody(response: Response) {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}

function formatApiError(status: number, detail: unknown) {
  if (typeof detail === "object" && detail && "detail" in detail) {
    const value = (detail as { detail: unknown }).detail;
    if (typeof value === "string") return value;
    if (typeof value === "object" && value && "message" in value) {
      const message = (value as { message: unknown }).message;
      return typeof message === "string" ? message : `Request failed with status ${status}`;
    }
    return `Request failed with status ${status}`;
  }
  if (typeof detail === "string") return detail;
  return `Request failed with status ${status}`;
}

function formatNetworkError(baseUrl: string, path: string, error: unknown) {
  const reason = error instanceof Error && error.message ? ` (${error.message})` : "";
  return [
    `Could not reach the harnessGraph API at ${baseUrl}${path}${reason}.`,
    "Check that the FastAPI server is running, NEXT_PUBLIC_API_BASE_URL points at the active API port, and CORS allows this browser origin."
  ].join(" ");
}

function stripTrailingSlash(value: string) {
  return value.endsWith("/") ? value.slice(0, -1) : value;
}
