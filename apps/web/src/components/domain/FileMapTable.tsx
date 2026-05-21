import { FileCode2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow
} from "@/components/ui/table";
import type { FileIndexEntry } from "@/lib/api";
import { pluralize } from "@/lib/utils";

export function FileMapTable({ files }: { files: FileIndexEntry[] }) {
  if (files.length === 0) {
    return (
      <div className="rounded-md border border-dashed border-border bg-secondary/20 px-3 py-8 text-center text-sm text-muted-foreground">
        No file-map artifact found.
      </div>
    );
  }

  return (
    <div className="hg-panel rounded-lg">
      <div className="flex items-center justify-between border-b border-border px-4 py-3">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <FileCode2 className="size-4 text-primary" />
          File Map
        </div>
        <span className="text-xs text-muted-foreground">{pluralize(files.length, "file")}</span>
      </div>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Path</TableHead>
            <TableHead>Category</TableHead>
            <TableHead>Ext</TableHead>
            <TableHead className="text-right">Size</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {files.slice(0, 200).map((file) => (
            <TableRow key={file.path}>
              <TableCell className="max-w-[440px] truncate font-mono text-xs">
                {file.path}
              </TableCell>
              <TableCell>
                <Badge variant="outline">{file.likely_category ?? file.category ?? "other"}</Badge>
              </TableCell>
              <TableCell className="text-xs text-muted-foreground">
                {file.extension || "none"}
              </TableCell>
              <TableCell className="text-right text-xs text-muted-foreground">
                {(file.size_bytes ?? file.size ?? 0).toLocaleString()}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
