"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Lock, Unlock } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { apiClient, ApiError } from "@/lib/api";
import { clearDemoUnlockCode, setDemoUnlockCode } from "@/lib/demo-access";
import { cn } from "@/lib/utils";

export function DemoAccessPanel() {
  const [code, setCode] = useState("");
  const [optimisticUnlocked, setOptimisticUnlocked] = useState(false);
  const [editingCode, setEditingCode] = useState(false);
  const queryClient = useQueryClient();
  const statusQuery = useQuery({
    queryKey: ["demo-status"],
    queryFn: apiClient.getDemoStatus,
    refetchInterval: 30_000
  });
  const unlockMutation = useMutation({
    mutationFn: async (value: string) => {
      setDemoUnlockCode(value);
      return apiClient.unlockDemo(value);
    },
    onSuccess: async () => {
      setOptimisticUnlocked(true);
      setEditingCode(false);
      setCode("");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["demo-status"] }),
        queryClient.invalidateQueries({ queryKey: ["dependency-health"] }),
        queryClient.invalidateQueries({ queryKey: ["repo-readiness"] })
      ]);
    },
    onError: () => {
      clearDemoUnlockCode();
      setOptimisticUnlocked(false);
    }
  });

  const status = statusQuery.data;
  const budgetUsed = status
    ? Math.min(
        100,
        (status.daily_openai_usd_used / Math.max(status.daily_openai_usd_cap, 0.01)) * 100
      )
    : 0;
  const unlocked = !editingCode && (optimisticUnlocked || Boolean(status?.unlocked));
  const locked = !unlocked;
  const error = unlockMutation.error;

  return (
    <section className="rounded-md border border-border bg-card/75 p-3 text-xs text-muted-foreground">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-medium text-foreground">
          {locked ? (
            <Lock className="size-3.5" />
          ) : (
            <Unlock className="size-3.5 text-[hsl(var(--signal))]" />
          )}
          Demo access
        </div>
        <span
          className={cn(
            "rounded-md border px-2 py-0.5",
            locked
              ? "border-border text-muted-foreground"
              : "border-[hsl(var(--signal)/0.35)] text-[hsl(var(--signal))]"
          )}
        >
          {locked ? "Read-only" : "Unlocked"}
        </span>
      </div>
      {unlocked && !editingCode ? (
        <div className="mt-3 flex items-center justify-between gap-2 rounded-md border border-[hsl(var(--signal)/0.25)] bg-[hsl(var(--signal)/0.08)] px-2 py-2">
          <span className="text-[11px] text-[hsl(var(--signal))]">
            Quota {Math.round(budgetUsed)}% used today
          </span>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="h-7 px-2 text-xs"
            onClick={() => {
              clearDemoUnlockCode();
              setOptimisticUnlocked(false);
              setEditingCode(true);
              void queryClient.invalidateQueries({ queryKey: ["demo-status"] });
            }}
          >
            Change code
          </Button>
        </div>
      ) : (
        <>
          <p className="mt-2 leading-5">
            Graph, timeline, evidence, and saved reports are always readable. Ask, live semantic
            search, and report regeneration require a demo code.
          </p>
          <div className="mt-3 h-1.5 rounded-full bg-secondary">
            <div className="h-full rounded-full bg-primary" style={{ width: `${budgetUsed}%` }} />
          </div>
          <div className="mt-1 flex justify-between text-[11px]">
            <span>Daily AI quota</span>
            <span>{Math.round(budgetUsed)}% used today</span>
          </div>
          <form
            className="mt-3 flex gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (code.trim()) unlockMutation.mutate(code.trim());
            }}
          >
            <div className="relative min-w-0 flex-1">
              <KeyRound className="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
              <input
                value={code}
                onChange={(event) => setCode(event.target.value)}
                placeholder="Demo code"
                type="password"
                autoComplete="off"
                className="h-8 w-full rounded-md border border-border bg-background pl-7 pr-2 text-xs text-foreground outline-none transition focus:border-primary"
              />
            </div>
            <Button
              size="sm"
              variant="outline"
              className="h-8 px-2 text-xs"
              disabled={!code.trim() || unlockMutation.isPending}
            >
              Unlock
            </Button>
          </form>
        </>
      )}
      {error ? (
        <p className="mt-2 text-[11px] text-destructive">
          {error instanceof ApiError ? error.message : "Could not unlock demo access."}
        </p>
      ) : null}
    </section>
  );
}
