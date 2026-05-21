"use client";

import { useEffect, useMemo, useState } from "react";
import { CircleDot, Wifi, WifiOff } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { RunStatusBadge } from "@/components/domain/RunStatusBadge";
import { apiClient, type AnalysisEvent, type AnalysisRun } from "@/lib/api";
import { openRunEventSocket } from "@/lib/run-events";
import { formatDateTime } from "@/lib/utils";

export function RunEventStream({
  runId,
  run
}: {
  runId?: string | null;
  run?: AnalysisRun | null;
}) {
  const [events, setEvents] = useState<AnalysisEvent[]>([]);
  const [loading, setLoading] = useState(Boolean(runId));
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!runId) {
      setEvents([]);
      setLoading(false);
      return;
    }

    let active = true;
    setLoading(true);
    setError(null);

    apiClient
      .getRunEvents(runId)
      .then((initialEvents) => {
        if (!active) return;
        setEvents(initialEvents);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Unable to load run events.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    const socket = openRunEventSocket(runId, {
      onEvent: (event) => {
        setConnected(true);
        setEvents((current) => mergeEvent(current, event));
      },
      onError: () => setError("Run event stream is unavailable."),
      onClose: () => setConnected(false)
    });
    setConnected(true);

    return () => {
      active = false;
      socket.close();
    };
  }, [runId]);

  const orderedEvents = useMemo(
    () => [...events].sort((a, b) => a.sequence - b.sequence),
    [events]
  );
  const latestEvent = orderedEvents.at(-1);
  const runError = runErrorDetail(run);

  return (
    <Card className="hg-panel">
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <div>
          <CardTitle>Run Events</CardTitle>
          {run ? (
            <div className="mt-2 flex items-center gap-2">
              <RunStatusBadge status={run.status} />
              <span className="font-mono text-xs text-muted-foreground">{run.run_id}</span>
            </div>
          ) : null}
        </div>
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          {connected ? (
            <Wifi className="size-4 text-[hsl(var(--signal))]" />
          ) : (
            <WifiOff className="size-4" />
          )}
          {connected ? "Live" : "Idle"}
        </div>
      </CardHeader>
      <CardContent>
        {!runId ? <EmptyLine text="No run selected." /> : null}
        {latestEvent ? (
          <div className="mb-3 rounded-md border border-border bg-secondary/25 px-3 py-2">
            <div className="text-xs font-semibold uppercase tracking-normal text-muted-foreground">
              Latest event
            </div>
            <div className="mt-1 text-sm">{latestEvent.message}</div>
            <div className="mt-1 text-xs text-muted-foreground">
              {latestEvent.event_type} · {formatDateTime(latestEvent.created_at)}
            </div>
          </div>
        ) : null}
        {runError ? (
          <div className="mb-3 rounded-md border border-[hsl(var(--destructive)/0.35)] bg-[hsl(var(--destructive)/0.12)] px-3 py-2 text-sm text-[hsl(var(--destructive))]">
            {runError}
          </div>
        ) : null}
        {loading ? (
          <div className="space-y-2">
            <Skeleton className="h-10" />
            <Skeleton className="h-10" />
            <Skeleton className="h-10" />
          </div>
        ) : null}
        {error ? (
          <div className="rounded-md border border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.12)] px-3 py-2 text-sm text-[hsl(var(--warning))]">
            {error}
          </div>
        ) : null}
        {!loading && !error && runId && orderedEvents.length === 0 ? (
          <EmptyLine text="No events have been emitted." />
        ) : null}
        {orderedEvents.length > 0 ? (
          <div className="hg-scrollbar max-h-96 space-y-3 overflow-auto pr-1">
            {orderedEvents.map((event) => (
              <div
                key={event.event_id}
                className="grid grid-cols-[20px_1fr] gap-3 border-l-2 border-border pb-3 pl-3"
              >
                <CircleDot className="mt-0.5 size-4 text-primary" />
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium">{event.message}</span>
                    <span className="rounded border border-border bg-secondary/25 px-1.5 py-0.5 text-[11px] text-muted-foreground">
                      {event.event_type}
                    </span>
                  </div>
                  <div className="mt-1 text-xs text-muted-foreground">
                    #{event.sequence} · {formatDateTime(event.created_at)}
                  </div>
                  {eventProgressDetail(event) ? (
                    <div className="mt-1 font-mono text-xs text-muted-foreground">
                      {eventProgressDetail(event)}
                    </div>
                  ) : null}
                  {eventErrorDetail(event) ? (
                    <div className="mt-2 rounded border border-[hsl(var(--destructive)/0.35)] bg-[hsl(var(--destructive)/0.12)] px-2 py-1 text-xs text-[hsl(var(--destructive))]">
                      {eventErrorDetail(event)}
                    </div>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function mergeEvent(events: AnalysisEvent[], next: AnalysisEvent) {
  const withoutDuplicate = events.filter((event) => event.event_id !== next.event_id);
  return [...withoutDuplicate, next];
}

function EmptyLine({ text }: { text: string }) {
  return (
    <div className="rounded-md border border-dashed border-border bg-secondary/20 px-3 py-6 text-center text-sm text-muted-foreground">
      {text}
    </div>
  );
}

function runErrorDetail(run: AnalysisRun | null | undefined) {
  if (!run || run.status !== "failed") return null;
  const metadata = run.metadata_json;
  const error = metadata.error;
  if (typeof error === "string") return error;
  const errors = metadata.errors;
  if (Array.isArray(errors)) {
    const text = errors.filter((value): value is string => typeof value === "string").join("\n");
    return text || "Run failed. No structured error details were recorded.";
  }
  return "Run failed. No structured error details were recorded.";
}

function eventProgressDetail(event: AnalysisEvent) {
  const node = stringPayload(event, "node");
  const step = stringPayload(event, "step");
  if (node && step && node !== step) return `node=${node} step=${step}`;
  if (node) return `node=${node}`;
  if (step) return `step=${step}`;
  return null;
}

function eventErrorDetail(event: AnalysisEvent) {
  return stringPayload(event, "error");
}

function stringPayload(event: AnalysisEvent, key: string) {
  const value = event.payload_json[key];
  return typeof value === "string" && value ? value : null;
}
