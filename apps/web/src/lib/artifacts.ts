import type { AnalysisRun, EntityMapEntry, FileIndexEntry } from "@/lib/api";

export function artifactRef(run: AnalysisRun | null | undefined, name: string) {
  const metadata = run?.metadata_json;
  const artifactIds = metadata && typeof metadata === "object" ? metadata.artifact_ids : undefined;
  if (artifactIds && typeof artifactIds === "object" && name in artifactIds) {
    const value = (artifactIds as Record<string, unknown>)[name];
    return typeof value === "string" ? value : undefined;
  }
  const workflowState =
    metadata && typeof metadata === "object" ? metadata.workflow_state : undefined;
  if (workflowState && typeof workflowState === "object" && "artifact_refs" in workflowState) {
    const refs = (workflowState as { artifact_refs?: unknown }).artifact_refs;
    if (refs && typeof refs === "object" && name in refs) {
      const value = (refs as Record<string, unknown>)[name];
      return typeof value === "string" ? value : undefined;
    }
  }
  return undefined;
}

export function normalizeFileIndex(content: unknown): FileIndexEntry[] {
  if (Array.isArray(content)) return content.filter(isFileEntry);
  if (content && typeof content === "object" && "files" in content) {
    const files = (content as { files?: unknown }).files;
    if (Array.isArray(files)) return files.filter(isFileEntry);
  }
  return [];
}

export function normalizeEntityIndex(content: unknown): EntityMapEntry[] {
  if (Array.isArray(content)) return content.filter(isEntityEntry);
  if (content && typeof content === "object" && "entities" in content) {
    const entities = (content as { entities?: unknown }).entities;
    if (Array.isArray(entities)) return entities.filter(isEntityEntry);
  }
  return [];
}

function isFileEntry(value: unknown): value is FileIndexEntry {
  return Boolean(
    value && typeof value === "object" && typeof (value as { path?: unknown }).path === "string"
  );
}

function isEntityEntry(value: unknown): value is EntityMapEntry {
  return Boolean(value && typeof value === "object");
}
