"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { GitCommitHorizontal, Route, ShieldCheck, Sparkles } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type {
  AnalystBriefResponse,
  AnalystRelatedItem,
  AnalystSignal,
  CapabilityCluster,
  EvolutionTheme,
  WorkflowSequence
} from "@/lib/api";
import { compactHash } from "@/lib/utils";

export function AnalystBrief({ brief }: { brief: AnalystBriefResponse }) {
  return (
    <div className="space-y-4">
      <Card className="hg-panel overflow-hidden">
        <CardHeader className="border-b border-border bg-secondary/20">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="max-w-5xl">
              <div className="flex items-center gap-2 text-xs font-semibold uppercase text-muted-foreground">
                <Sparkles className="size-3.5 text-[hsl(var(--signal))]" />
                Analyst Brief
              </div>
              <CardTitle className="mt-2 text-xl">{brief.title}</CardTitle>
              <p className="mt-2 text-sm leading-6 text-muted-foreground">{brief.overview}</p>
            </div>
            <Button asChild variant="outline" size="sm">
              <Link href={`/repos/${encodeURIComponent(brief.repo_id)}/graph`}>
                Open investigation map
              </Link>
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
            {brief.summary_cards.map((card) => (
              <div key={card.id} className="hg-metric">
                <div className="text-[11px] font-semibold uppercase text-muted-foreground">
                  {card.label}
                </div>
                <div className="mt-2 text-2xl font-semibold text-foreground">{card.value}</div>
                <div className="mt-1 text-xs text-muted-foreground">{card.detail}</div>
              </div>
            ))}
          </div>

          {brief.warnings.length > 0 ? (
            <div className="rounded-md border border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.12)] px-3 py-2 text-sm text-[hsl(var(--warning))]">
              {brief.warnings.join(" ")}
            </div>
          ) : null}

          <div className="grid gap-4 xl:grid-cols-[0.95fr_1.05fr]">
            <SectionPanel
              title="1. Control Surfaces"
              detail="Start here to understand agent authority and runtime entry points."
            >
              <SignalList
                items={brief.control_surfaces}
                repoId={brief.repo_id}
                empty="No entry or instruction surfaces detected."
              />
            </SectionPanel>

            <SectionPanel
              title="2. Workflow Paths"
              detail="Follow ordered behavior before reading individual nodes."
            >
              <div className="space-y-3">
                {brief.workflow_sequences.length === 0 ? (
                  <EmptyInline text="No workflow sequences detected." />
                ) : (
                  brief.workflow_sequences
                    .slice(0, 4)
                    .map((sequence) => (
                      <WorkflowSequenceSummary
                        key={sequence.id}
                        sequence={sequence}
                        repoId={brief.repo_id}
                      />
                    ))
                )}
              </div>
            </SectionPanel>
          </div>

          <div className="grid gap-4 xl:grid-cols-[1.05fr_0.95fr]">
            <SectionPanel
              title="3. Capability Clusters"
              detail="Skills, commands, hooks, and concepts grouped by evidence-backed relations."
            >
              <CapabilityList capabilities={brief.primary_capabilities} repoId={brief.repo_id} />
            </SectionPanel>

            <SectionPanel
              title="4. Evolution Themes"
              detail="Git-backed change groups that reveal where the harness has been moving."
            >
              <EvolutionThemeList themes={brief.evolution_themes} />
            </SectionPanel>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

function SectionPanel({
  title,
  detail,
  children
}: {
  title: string;
  detail: string;
  children: ReactNode;
}) {
  return (
    <section className="rounded-lg border border-border bg-secondary/25 p-4">
      <div className="mb-3">
        <h2 className="text-sm font-semibold">{title}</h2>
        <p className="mt-1 text-xs leading-5 text-muted-foreground">{detail}</p>
      </div>
      {children}
    </section>
  );
}

function SignalList({
  items,
  repoId,
  empty
}: {
  items: AnalystSignal[];
  repoId: string;
  empty: string;
}) {
  if (items.length === 0) return <EmptyInline text={empty} />;
  return (
    <div className="space-y-2">
      {items.slice(0, 8).map((item) => (
        <SignalRow key={item.id} item={item} repoId={repoId} />
      ))}
    </div>
  );
}

function SignalRow({ item, repoId }: { item: AnalystSignal; repoId: string }) {
  return (
    <div className="rounded-md border border-border bg-card/80 px-3 py-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <Badge variant="muted">{item.type}</Badge>
          <span className="truncate text-sm font-semibold">{item.label}</span>
        </div>
        {item.evidence_id ? <ShieldCheck className="size-3.5 text-[hsl(var(--signal))]" /> : null}
      </div>
      <div className="mt-1 font-mono text-[11px] text-muted-foreground">{locationText(item)}</div>
      {item.reason ? (
        <p className="mt-2 text-xs leading-5 text-muted-foreground">{item.reason}</p>
      ) : null}
      <div className="mt-2 flex flex-wrap gap-2">
        {item.evidence_id ? (
          <Button asChild variant="outline" size="sm">
            <Link href={`/evidence/${encodeURIComponent(item.evidence_id)}`}>Evidence</Link>
          </Button>
        ) : null}
        <Button asChild variant="outline" size="sm">
          <Link href={`/ask?repo=${encodeURIComponent(repoId)}`}>Ask</Link>
        </Button>
      </div>
    </div>
  );
}

function WorkflowSequenceSummary({
  sequence,
  repoId
}: {
  sequence: WorkflowSequence;
  repoId: string;
}) {
  return (
    <div className="rounded-md border border-[hsl(var(--accent)/0.28)] bg-[hsl(var(--accent)/0.075)] p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Route className="size-4 text-primary" />
            <h3 className="break-words text-sm font-semibold">{sequence.label}</h3>
          </div>
          <div className="mt-1 font-mono text-[11px] text-muted-foreground">
            {locationText(sequence)}
          </div>
        </div>
        {sequence.evidence_id ? <Badge variant="success">evidence</Badge> : null}
      </div>
      <p className="mt-2 text-xs leading-5 text-muted-foreground">{sequence.summary}</p>
      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        {sequence.phases.length === 0 ? <Badge variant="muted">no ordered phases</Badge> : null}
        {sequence.phases.slice(0, 6).map((phase) => (
          <Badge key={phase} variant="outline">
            {phase.replace("_", " ")}
          </Badge>
        ))}
      </div>
      {sequence.steps.length > 0 ? (
        <div className="mt-3 space-y-1.5">
          {sequence.steps.slice(0, 4).map((step, index) => (
            <div key={step.id} className="flex gap-2 text-xs leading-5">
              <span className="grid size-5 shrink-0 place-items-center rounded-full border border-border bg-secondary/35 font-mono">
                {index + 1}
              </span>
              <span className="min-w-0">
                <span className="font-medium">{step.step_kind.replace("_", " ")}</span>
                <span className="text-muted-foreground"> · {step.instruction}</span>
              </span>
            </div>
          ))}
        </div>
      ) : null}
      <div className="mt-3 flex flex-wrap gap-2">
        {sequence.evidence_id ? (
          <Button asChild variant="outline" size="sm">
            <Link href={`/evidence/${encodeURIComponent(sequence.evidence_id)}`}>Evidence</Link>
          </Button>
        ) : null}
        <Button asChild variant="outline" size="sm">
          <Link href={`/repos/${encodeURIComponent(repoId)}/graph`}>Map</Link>
        </Button>
      </div>
    </div>
  );
}

function CapabilityList({
  capabilities,
  repoId
}: {
  capabilities: CapabilityCluster[];
  repoId: string;
}) {
  if (capabilities.length === 0) return <EmptyInline text="No capability clusters detected." />;
  return (
    <div className="grid gap-2 lg:grid-cols-2">
      {capabilities.slice(0, 10).map((capability) => (
        <div
          key={capability.id}
          className="rounded-md border border-[hsl(var(--lane-capability)/0.28)] bg-[hsl(var(--lane-capability)/0.065)] px-3 py-2.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0">
              <Badge variant="muted">{capability.capability_type}</Badge>
              <div className="mt-1 break-words text-sm font-semibold">{capability.label}</div>
            </div>
            {capability.evidence_id ? (
              <ShieldCheck className="size-3.5 text-[hsl(var(--signal))]" />
            ) : null}
          </div>
          <div className="mt-1 truncate font-mono text-[11px] text-muted-foreground">
            {locationText(capability)}
          </div>
          <p className="mt-2 text-xs leading-5 text-muted-foreground">{capability.reason}</p>
          <RelatedItems label="workflows" items={capability.related_workflows} />
          <RelatedItems label="commands" items={capability.related_commands} />
          <RelatedItems label="hooks" items={capability.related_hooks} />
          <div className="mt-3 flex flex-wrap gap-2">
            {capability.evidence_id ? (
              <Button asChild variant="outline" size="sm">
                <Link href={`/evidence/${encodeURIComponent(capability.evidence_id)}`}>
                  Evidence
                </Link>
              </Button>
            ) : null}
            <Button asChild variant="outline" size="sm">
              <Link href={`/ask?repo=${encodeURIComponent(repoId)}`}>Ask</Link>
            </Button>
          </div>
        </div>
      ))}
    </div>
  );
}

function RelatedItems({ label, items }: { label: string; items: AnalystRelatedItem[] }) {
  if (items.length === 0) return null;
  return (
    <div className="mt-2 text-xs">
      <span className="text-muted-foreground">{label}: </span>
      <span className="text-foreground">
        {items
          .slice(0, 3)
          .map((item) => item.label)
          .join(", ")}
      </span>
    </div>
  );
}

function EvolutionThemeList({ themes }: { themes: EvolutionTheme[] }) {
  if (themes.length === 0) return <EmptyInline text="No git-backed evolution themes detected." />;
  return (
    <div className="space-y-2">
      {themes.slice(0, 6).map((theme) => (
        <div
          key={theme.id}
          className="rounded-md border border-[hsl(var(--lane-state)/0.28)] bg-[hsl(var(--lane-state)/0.075)] p-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">{theme.label}</h3>
            <Badge variant="warning">{theme.event_count} events</Badge>
          </div>
          <p className="mt-2 text-xs leading-5 text-muted-foreground">{theme.summary}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {theme.affected_paths.slice(0, 4).map((path) => (
              <Badge key={path} variant="muted">
                {path}
              </Badge>
            ))}
          </div>
          <div className="mt-3 space-y-1.5">
            {theme.representative_events.slice(0, 3).map((event) => (
              <div key={event.id} className="flex items-start gap-2 text-xs leading-5">
                <GitCommitHorizontal className="mt-0.5 size-3.5 shrink-0 text-[hsl(var(--warning))]" />
                <span className="min-w-0">
                  <span className="font-medium">{event.label}</span>
                  <span className="text-muted-foreground">
                    {" "}
                    · {event.path || "path pending"}
                    {event.commit_sha ? ` @ ${compactHash(event.commit_sha)}` : ""}
                  </span>
                </span>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

function EmptyInline({ text }: { text: string }) {
  return (
    <div className="rounded-md border border-dashed border-border bg-secondary/20 px-3 py-8 text-center text-sm text-muted-foreground">
      {text}
    </div>
  );
}

function locationText(
  item: Pick<AnalystSignal, "path" | "line_start" | "line_end" | "commit_sha">
) {
  if (item.path) {
    return item.line_start
      ? `${item.path}:${item.line_start}-${item.line_end ?? item.line_start}`
      : item.path;
  }
  return item.commit_sha ? `commit ${compactHash(item.commit_sha)}` : "source pending";
}
