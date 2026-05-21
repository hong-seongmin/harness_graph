import { Boxes } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow
} from "@/components/ui/table";
import type { EntityMapEntry } from "@/lib/api";
import { pluralize } from "@/lib/utils";

export function EntityMapTable({ entities }: { entities: EntityMapEntry[] }) {
  if (entities.length === 0) {
    return (
      <div className="rounded-md border border-dashed border-border bg-secondary/20 px-3 py-8 text-center text-sm text-muted-foreground">
        No entity-map artifact found.
      </div>
    );
  }

  return (
    <div className="hg-panel rounded-lg">
      <div className="flex items-center justify-between border-b border-border px-4 py-3">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <Boxes className="size-4 text-primary" />
          Entity Map
        </div>
        <span className="text-xs text-muted-foreground">
          {pluralize(entities.length, "entity", "entities")}
        </span>
      </div>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Name</TableHead>
            <TableHead>Type</TableHead>
            <TableHead>Source</TableHead>
            <TableHead>Evidence</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {entities.slice(0, 200).map((entity, index) => (
            <TableRow key={entity.entity_id ?? entity.id ?? `${entity.path}-${index}`}>
              <TableCell className="font-medium">
                {entity.name ?? entity.entity_id ?? entity.id ?? "Unnamed"}
              </TableCell>
              <TableCell>
                <Badge variant="outline">{entity.entity_type ?? entity.type ?? "entity"}</Badge>
              </TableCell>
              <TableCell className="max-w-[360px] truncate font-mono text-xs text-muted-foreground">
                {entity.path ?? "unknown"}
                {entity.line_start
                  ? `:${entity.line_start}${entity.line_end ? `-${entity.line_end}` : ""}`
                  : ""}
              </TableCell>
              <TableCell className="font-mono text-xs text-muted-foreground">
                {entity.evidence_ref ?? "pending"}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
