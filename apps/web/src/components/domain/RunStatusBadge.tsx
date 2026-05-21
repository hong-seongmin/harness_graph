import { Badge } from "@/components/ui/badge";
import type { RunStatus } from "@/lib/api";

export function RunStatusBadge({ status }: { status: RunStatus }) {
  const variant =
    status === "succeeded"
      ? "success"
      : status === "failed" || status === "canceled"
        ? "danger"
        : status === "running"
          ? "warning"
          : status === "queued"
            ? "secondary"
            : "muted";

  return <Badge variant={variant}>{status}</Badge>;
}
