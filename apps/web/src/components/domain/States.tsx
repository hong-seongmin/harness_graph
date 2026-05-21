import { AlertTriangle, Inbox } from "lucide-react";

import { Skeleton } from "@/components/ui/skeleton";

export function LoadingPanel({ rows = 3 }: { rows?: number }) {
  return (
    <div className="hg-panel space-y-3 rounded-md p-4">
      {Array.from({ length: rows }).map((_, index) => (
        <Skeleton key={index} className="h-12" />
      ))}
    </div>
  );
}

export function EmptyState({ title, detail }: { title: string; detail?: string }) {
  return (
    <div className="grid min-h-48 place-items-center rounded-md border border-dashed border-border bg-secondary/35 px-4 py-8 text-center">
      <div>
        <Inbox className="mx-auto size-8 text-muted-foreground" />
        <div className="mt-3 text-sm font-semibold">{title}</div>
        {detail ? <div className="mt-1 text-sm text-muted-foreground">{detail}</div> : null}
      </div>
    </div>
  );
}

export function ErrorState({ message }: { message: string }) {
  return (
    <div className="flex items-start gap-3 rounded-md border border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.10)] px-4 py-3 text-sm text-[hsl(var(--warning))]">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" />
      <span>{message}</span>
    </div>
  );
}
