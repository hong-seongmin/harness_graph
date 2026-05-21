"use client";

import { Copy, Link2 } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export type EvidenceDisplay = {
  evidence_id: string;
  path: string;
  line_start?: number | null;
  line_end?: number | null;
  snippet?: string | null;
  url?: string | null;
};

export function EvidencePanel({ evidence }: { evidence: EvidenceDisplay }) {
  const [copied, setCopied] = useState(false);
  const link = evidence.url ?? `/evidence/${encodeURIComponent(evidence.evidence_id)}`;
  const range = evidence.line_start
    ? `${evidence.line_start}${evidence.line_end ? `-${evidence.line_end}` : ""}`
    : "line pending";

  async function copyLink() {
    await navigator.clipboard.writeText(link);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1200);
  }

  return (
    <Card className="hg-panel">
      <CardHeader className="flex-row items-start justify-between gap-3 space-y-0">
        <div>
          <CardTitle>Evidence</CardTitle>
          <div className="mt-2 flex items-center gap-2 break-all text-xs text-muted-foreground">
            <Link2 className="size-3.5 shrink-0" />
            <span>{evidence.path}</span>
            <span>· {range}</span>
          </div>
        </div>
        <Button type="button" variant="outline" size="sm" onClick={copyLink}>
          <Copy className="size-4" />
          {copied ? "Copied" : "Copy"}
        </Button>
      </CardHeader>
      <CardContent>
        {evidence.snippet ? (
          <pre className="hg-code hg-scrollbar max-h-80 overflow-auto rounded-md p-3 text-xs leading-5">
            <code>{evidence.snippet}</code>
          </pre>
        ) : (
          <div className="rounded-md border border-dashed border-border bg-secondary/20 px-3 py-8 text-center text-sm text-muted-foreground">
            No snippet is attached to this evidence record.
          </div>
        )}
      </CardContent>
    </Card>
  );
}
