"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  CircleDot,
  FileSearch,
  GitCompareArrows,
  GitFork,
  LayoutDashboard,
  Network
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { DependencyHealthPanel } from "@/components/domain/DependencyHealthPanel";
import { DemoAccessPanel } from "@/components/domain/DemoAccessPanel";

const navItems = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/repos", label: "Repos", icon: GitFork },
  { href: "/investigate", label: "Investigate", icon: FileSearch },
  { href: "/compare", label: "Compare", icon: GitCompareArrows }
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();

  return (
    <div className="min-h-screen">
      <aside className="fixed inset-y-0 left-0 z-20 hidden w-72 border-r border-border bg-ink px-4 py-5 text-white lg:block">
        <Link href="/dashboard" className="flex items-center gap-3">
          <div className="grid size-9 place-items-center rounded-md border border-primary/40 bg-primary/[0.10] text-primary">
            <Network className="size-5" />
          </div>
          <div>
            <div className="text-base font-semibold leading-tight">harnessGraph</div>
            <div className="text-xs text-muted-foreground">Evidence investigation console</div>
          </div>
        </Link>
        <div className="mt-5 rounded-md border border-border bg-card/75 px-3 py-2 text-xs leading-5 text-muted-foreground">
          <span className="font-medium text-foreground">Read-only analysis.</span> Every surfaced
          claim must resolve to source evidence.
        </div>
        <nav className="mt-7 space-y-1">
          {navItems.map((item) => {
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "group relative flex h-10 items-center gap-3 rounded-md px-3 text-sm font-medium text-muted-foreground transition-colors hover:bg-secondary/80 hover:text-foreground",
                  active && "bg-secondary text-foreground ring-1 ring-border"
                )}
              >
                {active ? (
                  <span className="absolute left-0 top-1/2 h-5 w-0.5 -translate-y-1/2 rounded-full bg-primary" />
                ) : null}
                <Icon className="size-4" />
                {item.label}
              </Link>
            );
          })}
        </nav>
        <div className="mt-8">
          <DependencyHealthPanel compact />
        </div>
        <div className="mt-4">
          <DemoAccessPanel />
        </div>
      </aside>

      <div className="lg:pl-72">
        <header className="sticky top-0 z-10 border-b border-border bg-background/[0.92] backdrop-blur-xl">
          <div className="flex min-h-14 items-center justify-between gap-3 px-4 sm:px-6 lg:px-8">
            <Link href="/dashboard" className="flex items-center gap-2 font-semibold lg:hidden">
              <Network className="size-5 text-primary" />
              harnessGraph
            </Link>
            <div className="hidden items-center gap-3 text-sm text-muted-foreground lg:flex">
              <span className="inline-flex items-center gap-2 rounded-md border border-[hsl(var(--signal)/0.28)] bg-[hsl(var(--signal)/0.09)] px-2.5 py-1 text-xs text-[hsl(var(--signal))]">
                <CircleDot className="size-3 fill-[hsl(var(--signal))] text-[hsl(var(--signal))]" />
                evidence workspace
              </span>
              <span>Qdrant, Neo4j, LangGraph, and reports are treated as evidence leads.</span>
            </div>
            <Button asChild variant="outline" size="sm">
              <Link href="/repos">Register repo</Link>
            </Button>
          </div>
        </header>
        <main className="px-4 py-6 sm:px-6 lg:px-8">{children}</main>
      </div>
    </div>
  );
}
