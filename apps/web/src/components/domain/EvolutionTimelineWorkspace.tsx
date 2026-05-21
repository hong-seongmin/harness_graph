"use client";

import { useMemo, useState } from "react";
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  CalendarRange,
  GitCommitHorizontal,
  GitCompareArrows,
  Layers3,
  MousePointer2
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type {
  EvolutionLaneBucket,
  EvolutionLaneEvent,
  EvolutionLaneRelation,
  EvolutionLaneStage,
  EvolutionLaneTrack,
  EvolutionLanesResponse
} from "@/lib/api";
import { apiClient } from "@/lib/api";
import { cn, compactHash, formatDateTime } from "@/lib/utils";

type TimelineSelection =
  | { kind: "event"; id: string }
  | { kind: "bucket"; trackId: string; id: string }
  | { kind: "stage"; id: string }
  | null;

type ZoomMode = "all" | "3m" | "1m" | "stage";

type TimeRange = {
  start: number;
  end: number;
  label: string;
};

type EvolutionTimelineWorkspaceProps = {
  timeline: EvolutionLanesResponse;
};

export function EvolutionTimelineWorkspace({ timeline }: EvolutionTimelineWorkspaceProps) {
  const [selection, setSelection] = useState<TimelineSelection>(null);
  const [zoomMode, setZoomMode] = useState<ZoomMode>("all");
  const eventById = useMemo(
    () => new Map(timeline.events.map((event) => [event.id, event])),
    [timeline.events]
  );
  const selectedEventQuery = useQuery({
    queryKey: ["repo-evolution-events", timeline.repo_id, selection],
    queryFn: () =>
      apiClient.getRepoEvolutionEvents(timeline.repo_id, selectionToEventQuery(selection)),
    enabled: Boolean(selection),
    staleTime: 60_000
  });
  const selectedEvents = useMemo(
    () => selectedEventQuery.data?.events ?? selectedTimelineEvents(timeline, eventById, selection),
    [eventById, selectedEventQuery.data?.events, selection, timeline]
  );
  const selectedLabel = selectionLabel(timeline, eventById, selection);
  const selectedStage = selection?.kind === "stage" ? stageById(timeline, selection.id) : null;
  const visibleRange = useMemo(
    () => rangeForZoom(timeline, zoomMode, selectedStage),
    [selectedStage, timeline, zoomMode]
  );

  return (
    <section className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
      <div className="min-w-0 space-y-4">
        <EvolutionTrackCanvas
          timeline={timeline}
          range={visibleRange}
          selected={selection}
          selectedEvents={selectedEvents}
          zoomMode={zoomMode}
          onSelect={setSelection}
          onZoomChange={setZoomMode}
        />
        <EvolutionStageBand
          stages={timeline.stages}
          range={visibleRange}
          selectedStageId={selection?.kind === "stage" ? selection.id : null}
          onSelect={(stageId) => setSelection({ kind: "stage", id: stageId })}
        />
        <RawCommitAccordion repoId={timeline.repo_id} selectedStageId={selectedStage?.id ?? null} />
      </div>
      <EvolutionEventInspector
        repoId={timeline.repo_id}
        selectedLabel={selectedLabel}
        selectedEvents={selectedEvents}
        loading={selectedEventQuery.isLoading}
        onClear={() => setSelection(null)}
      />
    </section>
  );
}

export function EvolutionTrackCanvas({
  timeline,
  range,
  selected,
  selectedEvents,
  zoomMode,
  onSelect,
  onZoomChange
}: {
  timeline: EvolutionLanesResponse;
  range: TimeRange;
  selected: TimelineSelection;
  selectedEvents: EvolutionLaneEvent[];
  zoomMode: ZoomMode;
  onSelect: (selection: TimelineSelection) => void;
  onZoomChange: (mode: ZoomMode) => void;
}) {
  const columns = useMemo(() => bucketColumns(timeline.tracks, range), [range, timeline.tracks]);
  const maxMagnitude = Math.max(
    1,
    ...timeline.tracks.flatMap((track) => track.buckets.map((bucket) => bucket.magnitude))
  );
  const selectedCounts = useMemo(
    () => new Map(Object.entries(countEventsByTrack(selectedEvents))),
    [selectedEvents]
  );
  const coverage = timeline.coverage;

  return (
    <Card className="hg-panel overflow-hidden">
      <CardHeader className="border-b border-border bg-secondary/20">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Layers3 className="size-4 text-primary" />
              Evolution tracks
            </CardTitle>
            <p className="mt-1 text-sm leading-6 text-muted-foreground">
              Full-history harness changes binned by concern. Dense cells show where changes
              clustered over time.
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5 text-xs text-muted-foreground">
              <Badge variant="outline">{range.label}</Badge>
              {coverage ? (
                <Badge variant={coverage.source === "live_git" ? "secondary" : "muted"}>
                  {coverage.analyzed_commit_count.toLocaleString()} commits ·{" "}
                  {coverage.source === "live_git" ? "live git" : "stored artifact"}
                </Badge>
              ) : null}
              {coverage?.artifact_reason ? (
                <Badge variant="warning">artifact {coverage.artifact_reason}</Badge>
              ) : null}
            </div>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {[
              ["all", "All"],
              ["3m", "Last 3mo"],
              ["1m", "Last 1mo"],
              ["stage", "Stage"]
            ].map(([mode, label]) => (
              <Button
                key={mode}
                type="button"
                variant={zoomMode === mode ? "default" : "outline"}
                size="sm"
                disabled={mode === "stage" && selected?.kind !== "stage"}
                onClick={() => onZoomChange(mode as ZoomMode)}
              >
                {label}
              </Button>
            ))}
          </div>
        </div>
      </CardHeader>
      <CardContent className="p-0">
        <div className="hg-scrollbar overflow-x-auto">
          <div className="min-w-[920px] p-4">
            <div className="grid grid-cols-[190px_minmax(700px,1fr)] gap-3 border-b border-border pb-2 text-xs text-muted-foreground">
              <div>Track</div>
              <div
                className="grid"
                style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(54px, 1fr))` }}
              >
                {columns.map((column) => (
                  <div key={column.id} className="truncate px-1 text-center" title={column.label}>
                    {column.label}
                  </div>
                ))}
              </div>
            </div>
            <div className="space-y-2 pt-3">
              {timeline.tracks.map((track) => (
                <TrackRow
                  key={track.id}
                  track={track}
                  columns={columns}
                  maxMagnitude={maxMagnitude}
                  selected={selected}
                  selectedCount={selectedCounts.get(track.id) ?? 0}
                  hasSelection={selectedEvents.length > 0}
                  onSelect={onSelect}
                />
              ))}
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function TrackRow({
  track,
  columns,
  maxMagnitude,
  selected,
  selectedCount,
  hasSelection,
  onSelect
}: {
  track: EvolutionLaneTrack;
  columns: EvolutionLaneBucket[];
  maxMagnitude: number;
  selected: TimelineSelection;
  selectedCount: number;
  hasSelection: boolean;
  onSelect: (selection: TimelineSelection) => void;
}) {
  const bucketById = new Map(track.buckets.map((bucket) => [bucket.id, bucket]));
  return (
    <div className="grid grid-cols-[190px_minmax(700px,1fr)] items-center gap-3">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <span className="truncate text-sm font-semibold">{track.label}</span>
          <Badge variant={track.count > 0 ? "secondary" : "muted"}>
            {track.count.toLocaleString()}
          </Badge>
          {hasSelection ? <Badge variant="outline">{selectedCount} selected</Badge> : null}
        </div>
        <div className="mt-1 line-clamp-1 text-xs text-muted-foreground" title={track.description}>
          {track.description}
        </div>
      </div>
      <div
        className="grid rounded-md border border-border bg-secondary/15 px-1 py-2"
        style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(54px, 1fr))` }}
      >
        {columns.map((column) => {
          const bucket = bucketById.get(column.id);
          const isSelected =
            selected?.kind === "bucket" &&
            selected.trackId === track.id &&
            selected.id === column.id;
          const intensity = bucket ? Math.max(0.08, bucket.magnitude / maxMagnitude) : 0;
          return (
            <button
              key={column.id}
              type="button"
              className={cn(
                "flex h-11 items-center justify-center rounded px-1 transition",
                bucket ? "hover:bg-primary/[0.10]" : "cursor-default",
                isSelected && "bg-primary/[0.14] ring-1 ring-primary/60"
              )}
              disabled={!bucket}
              title={bucketTitle(track, bucket, column)}
              aria-label={
                bucket
                  ? `${track.label} ${bucket.count} changes in ${bucket.label}`
                  : `${track.label} no changes in ${column.label}`
              }
              onClick={() =>
                bucket && onSelect({ kind: "bucket", trackId: track.id, id: bucket.id })
              }
            >
              <span className="relative h-7 w-full overflow-hidden rounded bg-border/40">
                {bucket ? (
                  <span
                    className={cn(
                      "absolute inset-x-0 bottom-0 rounded bg-primary",
                      stageTintForTrack(track.id)
                    )}
                    style={{
                      height: `${20 + Math.round(intensity * 80)}%`,
                      opacity: 0.45 + intensity * 0.5
                    }}
                  />
                ) : null}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function EvolutionStageBand({
  stages,
  range,
  selectedStageId,
  onSelect
}: {
  stages: EvolutionLaneStage[];
  range: TimeRange;
  selectedStageId: string | null;
  onSelect: (stageId: string) => void;
}) {
  const visibleStages = stages.filter((stage) =>
    overlapsRange(stage.start_date, stage.end_date, range)
  );

  if (stages.length === 0) {
    return (
      <Card className="hg-panel">
        <CardContent className="p-4 text-sm text-muted-foreground">
          No stage bands were detected from the current evolution signals.
        </CardContent>
      </Card>
    );
  }

  return (
    <Card className="hg-panel overflow-hidden">
      <CardHeader className="border-b border-border bg-secondary/20">
        <CardTitle className="flex items-center gap-2">
          <CalendarRange className="size-4 text-primary" />
          Time-aligned stages
        </CardTitle>
      </CardHeader>
      <CardContent className="p-4">
        <div className="relative h-28 rounded-md border border-border bg-secondary/15">
          {visibleStages.length === 0 ? (
            <div className="grid h-full place-items-center text-sm text-muted-foreground">
              No stages overlap the selected zoom range.
            </div>
          ) : null}
          {visibleStages.map((stage) => {
            const position = stagePosition(stage, range);
            const color = stageColor(stage.id);
            const compact = position.width < 10;
            const medium = position.width >= 10 && position.width < 18;
            return (
              <button
                key={stage.id}
                type="button"
                className={cn(
                  "absolute rounded-md border px-3 py-2 text-left shadow-sm transition hover:-translate-y-0.5 hover:shadow-md",
                  color.border,
                  color.bg,
                  selectedStageId === stage.id && "ring-2 ring-primary/70"
                )}
                style={{
                  left: `${position.left}%`,
                  top: 8,
                  width: `${position.width}%`,
                  height: 94
                }}
                title={`${stage.label}: ${stage.event_count} events from ${shortDate(
                  stage.start_date
                )} to ${shortDate(stage.end_date)}`}
                onClick={() => onSelect(stage.id)}
              >
                <div
                  className={cn(
                    "flex items-center gap-2",
                    compact ? "justify-center" : "justify-between"
                  )}
                >
                  <span className="truncate text-xs font-semibold">
                    {compact ? phaseShortLabel(stage.label) : stage.label}
                  </span>
                  <Badge variant="secondary">{stage.event_count}</Badge>
                </div>
                {!compact && !medium ? (
                  <div className="mt-2 line-clamp-2 text-[11px] leading-4 text-muted-foreground">
                    {stage.summary}
                  </div>
                ) : null}
                {!compact ? (
                  <div className="mt-2 flex flex-wrap gap-1">
                    {topTrackCounts(stage.track_counts, stage.id)
                      .slice(0, medium ? 1 : 3)
                      .map(([track, count]) => (
                        <Badge key={track} variant="muted" className="text-[10px]">
                          {trackLabel(track)} {count}
                        </Badge>
                      ))}
                  </div>
                ) : null}
              </button>
            );
          })}
        </div>
      </CardContent>
    </Card>
  );
}

export function EvolutionEventInspector({
  repoId,
  selectedLabel,
  selectedEvents,
  loading,
  onClear
}: {
  repoId: string;
  selectedLabel: string;
  selectedEvents: EvolutionLaneEvent[];
  loading: boolean;
  onClear: () => void;
}) {
  const operations = uniqueBy(
    selectedEvents.flatMap((event) => event.impact.affected_operations),
    (operation) => operation.id
  );
  const entities = uniqueBy(
    selectedEvents.flatMap((event) => event.impact.changed_entities),
    (entity) => entity.id
  );
  const introducedRelations = uniqueBy(
    selectedEvents.flatMap((event) => event.impact.introduced_relations),
    (relation) => relation.id
  );
  const affectedRelations = uniqueBy(
    selectedEvents.flatMap((event) => event.impact.affected_relations),
    (relation) => relation.id
  );
  const evidenceGroups = groupEvidenceRefs(selectedEvents.flatMap((event) => event.evidence_refs));
  const primaryEvent = selectedEvents[0] ?? null;
  const snippetQuery = useQuery({
    queryKey: [
      "repo-evolution-snippet",
      repoId,
      primaryEvent?.commit_sha,
      primaryEvent?.path,
      primaryEvent?.status
    ],
    queryFn: () =>
      apiClient.getRepoEvolutionSnippet(repoId, {
        commit_sha: primaryEvent?.commit_sha ?? "",
        path: primaryEvent?.path ?? "",
        status: primaryEvent?.status
      }),
    enabled: Boolean(primaryEvent?.commit_sha && primaryEvent?.path && !primaryEvent?.snippet),
    staleTime: 10 * 60 * 1000
  });
  const snippet = primaryEvent?.snippet ?? snippetQuery.data?.snippet ?? null;
  const hasImpact =
    operations.length > 0 ||
    entities.length > 0 ||
    introducedRelations.length > 0 ||
    affectedRelations.length > 0;

  return (
    <Card className="hg-panel min-h-[560px] overflow-hidden">
      <CardHeader className="border-b border-border bg-secondary/20">
        <div className="flex items-start justify-between gap-3">
          <div>
            <CardTitle>Evolution detail</CardTitle>
            <p className="mt-1 text-sm leading-6 text-muted-foreground">{selectedLabel}</p>
          </div>
          {selectedEvents.length > 0 ? (
            <Button variant="outline" size="sm" onClick={onClear}>
              Clear
            </Button>
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="hg-scrollbar max-h-[760px] space-y-5 overflow-auto p-4">
        {loading ? (
          <div className="rounded-md border border-border bg-secondary/20 p-4 text-sm text-muted-foreground">
            Loading selected change details...
          </div>
        ) : null}

        {!loading && selectedEvents.length === 0 ? (
          <div className="rounded-md border border-dashed border-border bg-secondary/20 p-4 text-sm leading-6 text-muted-foreground">
            <MousePointer2 className="mb-3 size-5 text-primary" />
            Select a stage, bucket, or event to inspect source-backed change evidence.
          </div>
        ) : null}

        {!loading && selectedEvents.length > 0 ? (
          <>
            <section>
              <div className="mb-2 text-xs font-semibold uppercase text-muted-foreground">
                Selected changes
              </div>
              <div className="space-y-2">
                {selectedEvents.slice(0, 8).map((event) => (
                  <EventCard key={event.id} event={event} />
                ))}
              </div>
              {selectedEvents.length > 8 ? (
                <div className="mt-2 text-xs text-muted-foreground">
                  Showing 8 of {selectedEvents.length.toLocaleString()} selected changes.
                </div>
              ) : null}
            </section>

            {hasImpact ? (
              <>
                <InspectorSection title="Affected operations" empty="No affected operations.">
                  {operations.map((operation) => (
                    <div
                      key={operation.id}
                      className="rounded-md border border-border bg-secondary/20 p-3"
                    >
                      <div className="font-semibold">{operation.label}</div>
                      <div className="mt-1 line-clamp-2 text-xs leading-5 text-muted-foreground">
                        {operation.summary}
                      </div>
                    </div>
                  ))}
                </InspectorSection>
                <InspectorSection title="Changed entities" empty="No changed operation entities.">
                  {entities.slice(0, 8).map((entity) => (
                    <div
                      key={entity.id}
                      className="rounded-md border border-border bg-secondary/20 p-3"
                    >
                      <div className="flex items-center gap-2">
                        <Badge variant="outline">{entity.type}</Badge>
                        <span className="font-semibold">{entity.label}</span>
                      </div>
                      <SourceLine
                        path={entity.path}
                        lineStart={entity.line_start}
                        lineEnd={entity.line_end}
                      />
                    </div>
                  ))}
                </InspectorSection>
                <RelationSection title="Introduced relations" relations={introducedRelations} />
                <RelationSection title="Affected relations" relations={affectedRelations} />
              </>
            ) : (
              <section>
                <div className="mb-2 text-xs font-semibold uppercase text-muted-foreground">
                  Operation graph impact
                </div>
                <EmptyInline text="No operation graph impact detected for this selection; changes are docs, config, or source-level only." />
              </section>
            )}

            {snippet || snippetQuery.isLoading ? (
              <section>
                <div className="mb-2 text-xs font-semibold uppercase text-muted-foreground">
                  Source snippet
                </div>
                <pre className="max-h-52 overflow-y-auto whitespace-pre-wrap break-words rounded-md border border-border bg-black/30 p-3 text-xs leading-5 text-muted-foreground">
                  {snippetQuery.isLoading && !snippet ? "Loading source snippet..." : snippet}
                </pre>
              </section>
            ) : null}

            <InspectorSection title="Evidence refs" empty="No evidence refs available.">
              {evidenceGroups.slice(0, 12).map((group) => (
                <div
                  key={group.key}
                  className="rounded-md border border-border bg-secondary/20 px-2 py-1 font-mono text-xs text-muted-foreground"
                  title={group.refs.join("\n")}
                >
                  <span className="break-all">{group.label}</span>
                  {group.count > 1 ? (
                    <span className="ml-1 text-foreground">({group.count} evidence)</span>
                  ) : null}
                </div>
              ))}
            </InspectorSection>
            <Button variant="outline" className="w-full" disabled>
              <GitCompareArrows className="size-4" />
              Full graph reconstruction requires exact historical diff
            </Button>
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}

function EventCard({ event }: { event: EvolutionLaneEvent }) {
  return (
    <div className="rounded-md border border-border bg-secondary/20 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="outline">{event.track_label}</Badge>
        <Badge
          variant={event.status === "A" ? "success" : event.status === "D" ? "warning" : "muted"}
        >
          {event.status ?? "change"}
        </Badge>
        {event.commit_sha ? (
          <span className="font-mono text-xs text-muted-foreground">
            {compactHash(event.commit_sha)}
          </span>
        ) : null}
      </div>
      <div className="mt-2 text-sm font-semibold">{event.label}</div>
      <div className="mt-1 text-xs leading-5 text-muted-foreground">{event.summary}</div>
      <SourceLine path={event.path} lineStart={null} lineEnd={null} />
      {event.date ? (
        <div className="mt-1 text-xs text-muted-foreground">{formatDateTime(event.date)}</div>
      ) : null}
    </div>
  );
}

function RelationSection({
  title,
  relations
}: {
  title: string;
  relations: EvolutionLaneRelation[];
}) {
  return (
    <InspectorSection title={title} empty={`No ${title.toLowerCase()}.`}>
      {relations.slice(0, 8).map((relation) => (
        <div key={relation.id} className="rounded-md border border-border bg-secondary/20 p-3">
          <div className="text-sm font-semibold">
            {relation.source_label} <span className="text-primary">{relation.verb}</span>{" "}
            {relation.target_label}
          </div>
          <div className="mt-1 flex flex-wrap gap-1.5">
            <Badge variant="outline">{relation.type}</Badge>
            <Badge variant="muted">{relation.operation_label}</Badge>
          </div>
          <SourceLine
            path={relation.path}
            lineStart={relation.line_start}
            lineEnd={relation.line_end}
          />
        </div>
      ))}
    </InspectorSection>
  );
}

function InspectorSection({
  title,
  empty,
  children
}: {
  title: string;
  empty: string;
  children: ReactNode;
}) {
  const childArray = Array.isArray(children)
    ? children.filter(Boolean)
    : children
      ? [children]
      : [];
  return (
    <section>
      <div className="mb-2 text-xs font-semibold uppercase text-muted-foreground">{title}</div>
      {childArray.length > 0 ? (
        <div className="space-y-2">{children}</div>
      ) : (
        <EmptyInline text={empty} />
      )}
    </section>
  );
}

export function RawCommitAccordion({
  repoId,
  selectedStageId
}: {
  repoId: string;
  selectedStageId: string | null;
}) {
  const [open, setOpen] = useState(false);
  const commitsQuery = useQuery({
    queryKey: ["repo-evolution-commits", repoId, selectedStageId],
    queryFn: () =>
      apiClient.getRepoEvolutionCommits(repoId, { stage_id: selectedStageId, page: 1, limit: 50 }),
    enabled: open,
    staleTime: 60_000
  });
  const commits = commitsQuery.data?.commits ?? [];
  const total = commitsQuery.data?.total ?? commits.length;
  return (
    <div className="hg-panel rounded-lg border border-border">
      <button
        type="button"
        className="w-full px-4 py-3 text-left text-sm font-semibold"
        aria-expanded={open}
        onClick={() => setOpen((current) => !current)}
      >
        Raw commits {open ? `(${total.toLocaleString()})` : ""}
      </button>
      {open ? (
        <div className="max-h-96 space-y-2 overflow-auto border-t border-border p-4">
          {commitsQuery.isLoading ? (
            <div className="text-sm text-muted-foreground">Loading commits...</div>
          ) : null}
          {commits.map((commit) => (
            <div
              key={commit.commit_sha}
              className="grid grid-cols-[24px_1fr] gap-3 rounded-md border border-border bg-secondary/15 p-3"
            >
              <GitCommitHorizontal className="mt-1 size-4 text-primary" />
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs">{compactHash(commit.commit_sha)}</span>
                  <Badge variant="muted">{commit.event_count} changes</Badge>
                  {Object.entries(commit.track_counts)
                    .slice(0, 3)
                    .map(([track, count]) => (
                      <Badge key={track} variant="outline">
                        {trackLabel(track)} {count}
                      </Badge>
                    ))}
                </div>
                <div className="mt-1 text-sm font-medium">{commit.subject}</div>
                <div className="mt-1 text-xs text-muted-foreground">
                  {formatDateTime(commit.date ?? undefined)}
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function SourceLine({
  path,
  lineStart,
  lineEnd
}: {
  path: string;
  lineStart: number | null;
  lineEnd: number | null;
}) {
  const lineText = lineStart
    ? `:${lineStart}${lineEnd && lineEnd !== lineStart ? `-${lineEnd}` : ""}`
    : "";
  return (
    <div className="mt-2 break-all font-mono text-xs text-muted-foreground">
      {path}
      {lineText}
    </div>
  );
}

function EmptyInline({ text }: { text: string }) {
  return (
    <div className="rounded-md border border-dashed border-border bg-secondary/15 px-3 py-2 text-sm text-muted-foreground">
      {text}
    </div>
  );
}

function selectedTimelineEvents(
  timeline: EvolutionLanesResponse,
  eventById: Map<string, EvolutionLaneEvent>,
  selection: TimelineSelection
) {
  if (!selection) return [];
  if (selection.kind === "event") {
    const event = eventById.get(selection.id);
    return event ? [event] : [];
  }
  if (selection.kind === "bucket") {
    const track = timeline.tracks.find((candidate) => candidate.id === selection.trackId);
    const bucket = track?.buckets.find((candidate) => candidate.id === selection.id);
    return bucket ? bucket.event_ids.map((eventId) => eventById.get(eventId)).filter(isEvent) : [];
  }
  return timeline.events.filter((event) => event.stage_id === selection.id);
}

function selectionToEventQuery(selection: TimelineSelection) {
  if (!selection) return { page: 1, limit: 50 };
  if (selection.kind === "stage") return { stage_id: selection.id, page: 1, limit: 50 };
  if (selection.kind === "bucket") {
    return {
      track_id: selection.trackId,
      bucket_id: selection.id,
      page: 1,
      limit: 50
    };
  }
  return { page: 1, limit: 50 };
}

function selectionLabel(
  timeline: EvolutionLanesResponse,
  eventById: Map<string, EvolutionLaneEvent>,
  selection: TimelineSelection
) {
  if (!selection) return "Select a track cell or stage to inspect evidence-backed changes.";
  if (selection.kind === "event") return eventById.get(selection.id)?.label ?? "Selected event";
  if (selection.kind === "bucket") {
    const track = timeline.tracks.find((candidate) => candidate.id === selection.trackId);
    const bucket = track?.buckets.find((candidate) => candidate.id === selection.id);
    return bucket && track ? `${track.label} in ${bucket.label}` : "Selected bucket";
  }
  return timeline.stages.find((stage) => stage.id === selection.id)?.label ?? "Selected stage";
}

function bucketColumns(tracks: EvolutionLaneTrack[], range: TimeRange) {
  const buckets = new Map<string, EvolutionLaneBucket>();
  for (const track of tracks) {
    for (const bucket of track.buckets) {
      if (overlapsRange(bucket.start_date, bucket.end_date, range)) buckets.set(bucket.id, bucket);
    }
  }
  return [...buckets.values()].sort((left, right) =>
    left.start_date.localeCompare(right.start_date)
  );
}

function rangeForZoom(
  timeline: EvolutionLanesResponse,
  zoomMode: ZoomMode,
  selectedStage: EvolutionLaneStage | null
): TimeRange {
  const allRange = allTimeRange(timeline);
  if (zoomMode === "stage" && selectedStage) {
    const stageStart = dateMs(selectedStage.start_date) ?? allRange.start;
    const stageEnd = dateMs(selectedStage.end_date) ?? allRange.end;
    return { start: stageStart, end: stageEnd, label: `Stage · ${selectedStage.label}` };
  }
  if (zoomMode === "1m") {
    return { start: subtractMonths(allRange.end, 1), end: allRange.end, label: "Last 1 month" };
  }
  if (zoomMode === "3m") {
    return { start: subtractMonths(allRange.end, 3), end: allRange.end, label: "Last 3 months" };
  }
  return { ...allRange, label: "All time" };
}

function allTimeRange(timeline: EvolutionLanesResponse): TimeRange {
  const dates = [
    dateMs(timeline.time_range.start),
    dateMs(timeline.time_range.end),
    ...timeline.events.map((event) => dateMs(event.date))
  ].filter((value): value is number => typeof value === "number" && Number.isFinite(value));
  if (dates.length === 0) {
    const now = Date.now();
    return { start: now, end: now + 1, label: "All time" };
  }
  const start = Math.min(...dates);
  const end = Math.max(...dates);
  return { start, end: end === start ? start + 1 : end, label: "All time" };
}

function stagePosition(stage: EvolutionLaneStage, range: TimeRange) {
  const domain = Math.max(1, range.end - range.start);
  const rawStart = dateMs(stage.start_date) ?? range.start;
  const rawEnd = dateMs(stage.end_date) ?? rawStart;
  const start = Math.max(range.start, rawStart);
  const end = Math.min(range.end, Math.max(rawEnd, rawStart + 1));
  const left = clamp(((start - range.start) / domain) * 100, 0, 100);
  const right = clamp(((end - range.start) / domain) * 100, 0, 100);
  return { left, width: Math.max(8, right - left) };
}

function overlapsRange(startDate: string | null, endDate: string | null, range: TimeRange) {
  const start = dateMs(startDate);
  const end = dateMs(endDate) ?? start;
  if (start === null) return false;
  return Math.max(start, range.start) <= Math.min(end ?? start, range.end);
}

function dateMs(value: string | null | undefined) {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function subtractMonths(value: number, months: number) {
  const date = new Date(value);
  date.setMonth(date.getMonth() - months);
  return date.getTime();
}

function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(max, value));
}

function bucketTitle(
  track: EvolutionLaneTrack,
  bucket: EvolutionLaneBucket | undefined,
  column: EvolutionLaneBucket
) {
  if (!bucket) return `${track.label}: no changes in ${column.label}`;
  const samples = bucket.sample_subjects.length ? ` · ${bucket.sample_subjects.join(" / ")}` : "";
  const dominant = bucket.dominant_event_type ? ` · ${bucket.dominant_event_type}` : "";
  return `${track.label}: ${bucket.count} changes across ${bucket.commit_count} commits in ${bucket.label}${dominant}${samples}`;
}

function countEventsByTrack(events: EvolutionLaneEvent[]) {
  return events.reduce<Record<string, number>>((counts, event) => {
    counts[event.track_id] = (counts[event.track_id] ?? 0) + 1;
    return counts;
  }, {});
}

function topTrackCounts(counts: Record<string, number>, stageId?: string) {
  const dominant = dominantTrackFromStageId(stageId);
  return Object.entries(counts)
    .sort((left, right) => {
      if (left[0] === dominant) return -1;
      if (right[0] === dominant) return 1;
      return right[1] - left[1];
    })
    .slice(0, 3);
}

function dominantTrackFromStageId(stageId: string | undefined) {
  if (!stageId) return null;
  if (stageId.includes("plugin_surfaces")) return "plugin_surfaces";
  if (stageId.includes("docs_policy")) return "docs_policy";
  if (stageId.includes("workflows")) return "workflows";
  if (stageId.includes("commands")) return "commands";
  if (stageId.includes("skills")) return "skills";
  if (stageId.includes("hooks")) return "hooks";
  return null;
}

function stageById(timeline: EvolutionLanesResponse, stageId: string) {
  return timeline.stages.find((stage) => stage.id === stageId) ?? null;
}

function stageColor(stageId: string) {
  if (stageId.includes("plugin_surfaces")) {
    return { bg: "bg-slate-400/10", border: "border-slate-300/30" };
  }
  if (stageId.includes("skills") || stageId.includes("commands")) {
    return { bg: "bg-violet-400/10", border: "border-violet-300/35" };
  }
  if (stageId.includes("hooks")) return { bg: "bg-teal-400/10", border: "border-teal-300/35" };
  if (stageId.includes("workflows")) return { bg: "bg-rose-400/10", border: "border-rose-300/35" };
  if (stageId.includes("docs_policy")) {
    return { bg: "bg-amber-400/10", border: "border-amber-300/35" };
  }
  return { bg: "bg-secondary/25", border: "border-border" };
}

function stageTintForTrack(trackId: string) {
  if (trackId === "skills") return "bg-violet-300";
  if (trackId === "hooks") return "bg-teal-300";
  if (trackId === "workflows") return "bg-rose-300";
  if (trackId === "commands") return "bg-cyan-300";
  if (trackId === "plugin_surfaces") return "bg-slate-300";
  if (trackId === "docs_policy") return "bg-amber-300";
  return "bg-primary";
}

function shortDate(value: string | null) {
  if (!value) return "unknown";
  return value.slice(0, 10);
}

function phaseShortLabel(label: string) {
  const match = /^Phase\s+(\d+)/.exec(label);
  return match ? `P${match[1]}` : label;
}

function groupEvidenceRefs(refs: string[]) {
  const groups = new Map<string, { key: string; label: string; count: number; refs: string[] }>();
  for (const ref of refs.filter(Boolean)) {
    const match = /^commit:([^:]+):/.exec(ref);
    const key = match ? `commit:${match[1]}` : ref;
    const label = match ? `commit:${compactHash(match[1])}` : ref;
    const current = groups.get(key) ?? { key, label, count: 0, refs: [] };
    current.count += 1;
    current.refs.push(ref);
    groups.set(key, current);
  }
  return [...groups.values()];
}

function uniqueBy<T>(items: T[], key: (item: T) => string) {
  const seen = new Set<string>();
  const output: T[] = [];
  for (const item of items) {
    const value = key(item);
    if (!value || seen.has(value)) continue;
    seen.add(value);
    output.push(item);
  }
  return output;
}

function isEvent(value: EvolutionLaneEvent | undefined): value is EvolutionLaneEvent {
  return Boolean(value);
}

function trackLabel(track: string) {
  return track
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}
