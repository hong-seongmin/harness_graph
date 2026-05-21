"use client";

import { useQuery } from "@tanstack/react-query";
import { Activity, CircleAlert, CircleCheck, CircleHelp } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { apiClient, type DependencyHealth } from "@/lib/api";
import { cn } from "@/lib/utils";

const dependencyOrder = ["api", "postgres", "qdrant", "neo4j", "worker"];

export function DependencyHealthPanel({ compact = false }: { compact?: boolean }) {
  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: apiClient.getHealth,
    staleTime: 60_000,
    refetchInterval: false
  });
  const dependenciesQuery = useQuery({
    queryKey: ["dependency-health"],
    queryFn: apiClient.getDependencyHealth,
    staleTime: 60_000,
    refetchInterval: false
  });

  const dependencies: Record<string, DependencyHealth> = {
    api: healthQuery.isError
      ? { status: "unavailable", detail: healthQuery.error.message }
      : {
          status: healthQuery.data?.status ?? "checking",
          detail: healthQuery.data?.environment ?? null
        },
    ...(dependenciesQuery.data?.dependencies ?? {})
  };

  return (
    <Card className={compact ? "border-border bg-card/75 text-white" : "hg-panel"}>
      <CardHeader className={compact ? "px-3 pb-2 pt-3" : undefined}>
        <CardTitle className="flex items-center gap-2 text-sm">
          <Activity className="size-4 text-[hsl(var(--signal))]" />
          Dependency Health
        </CardTitle>
      </CardHeader>
      <CardContent className={cn(compact ? "space-y-2 px-3 pb-3" : "grid gap-2 md:grid-cols-5")}>
        {dependencyOrder.map((name) => (
          <HealthRow key={name} name={name} dependency={dependencies[name]} />
        ))}
        {dependenciesQuery.isError ? (
          <div className="rounded-md border border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.12)] px-2 py-1.5 text-xs text-[hsl(var(--warning))]">
            {dependenciesQuery.error.message}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function HealthRow({ name, dependency }: { name: string; dependency?: DependencyHealth }) {
  const status = dependency?.status ?? "checking";
  const Icon = status === "ok" ? CircleCheck : status === "checking" ? CircleHelp : CircleAlert;
  return (
    <div className="flex items-start justify-between gap-3 rounded-md border border-border bg-secondary/30 px-2.5 py-2 text-foreground">
      <div className="min-w-0">
        <div className="text-xs font-medium uppercase tracking-normal text-muted-foreground">
          {name}
        </div>
        {dependency?.detail ? (
          <div className="mt-0.5 truncate text-xs text-muted-foreground">{dependency.detail}</div>
        ) : null}
      </div>
      <div className={cn("flex shrink-0 items-center gap-1.5 text-xs", statusClass(status))}>
        <Icon className="size-3.5" />
        {status}
      </div>
    </div>
  );
}

function statusClass(status: string) {
  if (status === "ok") return "text-[hsl(var(--signal))]";
  if (status === "checking") return "text-muted-foreground";
  if (status === "unknown" || status === "stale") return "text-[hsl(var(--warning))]";
  return "text-[hsl(var(--destructive))]";
}
