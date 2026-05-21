import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { AlertTriangle, Copy, ExternalLink, Link2 } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { apiClient, type EvidenceResponse, type ReportResponse } from "@/lib/api";

export function ReportViewer({ report }: { report: ReportResponse }) {
  const searchParams = useSearchParams();
  const debug = searchParams?.get("debug") === "1";
  const evidenceRefs = useMemo(
    () => extractEvidenceRefs(report.markdown, report.evidence_check),
    [report.evidence_check, report.markdown]
  );
  const evidenceIds = evidenceRefs.map((ref) => ref.evidenceId);
  const evidenceAppendixMarkdown = useMemo(
    () => extractMarkdownSection(report.markdown, "Evidence Appendix"),
    [report.markdown]
  );
  const mainMarkdown = useMemo(
    () =>
      removeMarkdownSection(
        removeMarkdownSection(report.markdown, "Evidence Appendix"),
        "Source Appendix"
      ),
    [report.markdown]
  );
  const tableOfContents = useMemo(() => extractTableOfContents(mainMarkdown), [mainMarkdown]);
  const [activeSection, setActiveSection] = useState<string | null>(
    tableOfContents[0]?.anchor ?? null
  );
  const unsupportedCount = unsupportedClaimsCount(report.evidence_check);
  const evidenceCheckStats = useMemo(
    () => evidenceCheckCounts(report.evidence_check),
    [report.evidence_check]
  );
  const [selectedEvidenceId, setSelectedEvidenceId] = useState<string | null>(null);
  const [selectedEvidenceGroupIds, setSelectedEvidenceGroupIds] = useState<string[]>([]);
  const [copiedEvidenceId, setCopiedEvidenceId] = useState<string | null>(null);
  const [evidenceDetails, setEvidenceDetails] = useState<Record<string, EvidenceResponse | null>>(
    {}
  );
  const [evidenceDetailErrors, setEvidenceDetailErrors] = useState<Record<string, string>>({});
  const [sourceExpanded, setSourceExpanded] = useState(false);
  const [sidePanelExpanded, setSidePanelExpanded] = useState(false);
  const evidenceNumberMap = useMemo(() => assignEvidenceNumbers(evidenceIds), [evidenceIds]);
  const selectedEvidence = selectedEvidenceId
    ? (evidenceRefs.find((ref) => ref.evidenceId === selectedEvidenceId) ?? null)
    : null;
  const selectedEvidenceDetail = selectedEvidenceId ? evidenceDetails[selectedEvidenceId] : null;
  const selectedGroupRefs = selectedEvidenceGroupIds
    .map((evidenceId) => evidenceRefs.find((ref) => ref.evidenceId === evidenceId))
    .filter((ref): ref is ReportEvidenceRef => Boolean(ref));
  const linkedMarkdown = useMemo(
    () => linkEvidenceMarkers(mainMarkdown, evidenceNumberMap),
    [mainMarkdown, evidenceNumberMap]
  );
  const reportQuality = useMemo(() => reportQualitySummary(report.evidence_check), [report.evidence_check]);
  const sectionGenerationStatus = reportQuality?.sectionGenerationStatus ?? {};

  useEffect(() => {
    if (
      !selectedEvidenceId ||
      selectedEvidenceId in evidenceDetails ||
      selectedEvidenceId in evidenceDetailErrors
    ) {
      return;
    }
    let canceled = false;
    apiClient
      .getEvidence(selectedEvidenceId)
      .then((detail) => {
        if (!canceled) {
          setEvidenceDetails((current) => ({ ...current, [selectedEvidenceId]: detail }));
        }
      })
      .catch((error: unknown) => {
        if (!canceled) {
          const message =
            error instanceof Error ? error.message : "Failed to load evidence snippet.";
          setEvidenceDetailErrors((current) => ({ ...current, [selectedEvidenceId]: message }));
          setEvidenceDetails((current) => ({ ...current, [selectedEvidenceId]: null }));
        }
      });
    return () => {
      canceled = true;
    };
  }, [evidenceDetailErrors, evidenceDetails, selectedEvidenceId]);

  function selectEvidence(evidenceId: string, groupIds: string[] = [evidenceId]) {
    setSelectedEvidenceId(evidenceId);
    setSelectedEvidenceGroupIds(groupIds);
    window.requestAnimationFrame(() => {
      document.getElementById(`evidence-ref-${evidenceId}`)?.scrollIntoView?.({ block: "nearest" });
    });
  }

  async function copyEvidenceLink(evidenceId: string) {
    const path = `/evidence/${encodeURIComponent(evidenceId)}`;
    const link = typeof window === "undefined" ? path : `${window.location.origin}${path}`;
    await navigator.clipboard.writeText(link);
    setCopiedEvidenceId(evidenceId);
    window.setTimeout(() => setCopiedEvidenceId(null), 1200);
  }

  const markdownComponents: Components = {
    a: ({ href, children }) => {
      const evidenceIds = parseEvidenceHref(href);
      if (evidenceIds.length > 0) {
        return (
          <button
            type="button"
            className="inline-flex translate-y-[-0.1em] items-center rounded border border-[hsl(var(--signal)/0.35)] bg-[hsl(var(--signal)/0.12)] px-1 py-0.5 font-mono text-[10px] font-semibold leading-none text-[hsl(var(--signal))] hover:bg-[hsl(var(--signal)/0.18)]"
            title={evidenceIds.map((id) => `evidence:${id}`).join(", ")}
            onClick={() => selectEvidence(evidenceIds[0], evidenceIds)}
          >
            {children}
          </button>
        );
      }
      return <a href={href}>{children}</a>;
    },
    h1: ({ children }) => <h1 id={slugify(textFromChildren(children))}>{children}</h1>,
    h2: ({ children }) => {
      const title = textFromChildren(children);
      const status = sectionGenerationStatus[title];
      return (
        <h2 id={slugify(title)} className="flex flex-wrap items-center gap-2">
          <span>{children}</span>
          {status ? <SectionStatusBadge status={status} /> : null}
        </h2>
      );
    }
  };

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
      <Card className="hg-panel">
        <CardHeader className="border-b border-border bg-secondary/20">
          <CardTitle>{report.report_id}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <EvidenceTrustStrip
            stats={evidenceCheckStats}
            evidenceCheck={report.evidence_check}
            reportType={report.report_type}
          />
          {unsupportedCount > 0 ? <UnsupportedClaimsBanner count={unsupportedCount} /> : null}
          {tableOfContents.length > 0 ? (
            <ReportToc
              sections={tableOfContents}
              activeAnchor={activeSection}
              onSelect={setActiveSection}
            />
          ) : null}
          <article className="prose prose-invert max-w-none prose-headings:tracking-normal prose-a:text-primary prose-strong:text-white prose-pre:rounded-md prose-pre:border prose-pre:border-border prose-pre:bg-ink">
            <ReactMarkdown components={markdownComponents} urlTransform={(url) => url}>
              {linkedMarkdown || "No report markdown available."}
            </ReactMarkdown>
          </article>
          <MarkdownAppendix title="Evidence Appendix" markdown={evidenceAppendixMarkdown} />
          <SourceAppendix
            evidenceRefs={evidenceRefs}
            evidenceNumberMap={evidenceNumberMap}
            expanded={sourceExpanded}
            onToggle={() => setSourceExpanded((value) => !value)}
            onSelectEvidence={selectEvidence}
          />
        </CardContent>
      </Card>
      <Card className="hg-panel overflow-hidden xl:sticky xl:top-20">
        <CardHeader className="border-b border-border bg-secondary/20">
          <CardTitle>Evidence Side Panel</CardTitle>
        </CardHeader>
        <CardContent className="hg-scrollbar max-h-[calc(100vh-8rem)] space-y-4 overflow-auto p-4">
          {selectedEvidence ? (
            <div
              id={`evidence-ref-${selectedEvidence.evidenceId}`}
              className="rounded-md border border-[hsl(var(--signal)/0.35)] bg-[hsl(var(--signal)/0.10)] p-3 text-sm"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="font-mono text-xs font-semibold text-[hsl(var(--signal))]">
                    {evidenceNumberLabel(selectedEvidence.evidenceId, evidenceNumberMap)} evidence:
                    {selectedEvidence.evidenceId}
                  </div>
                  <div className="mt-2 space-y-1 text-xs text-muted-foreground">
                    {selectedEvidence.repo ? <div>repo: {selectedEvidence.repo}</div> : null}
                    {selectedEvidence.location ? (
                      <div className="break-all">source: {selectedEvidence.location}</div>
                    ) : null}
                    {selectedEvidence.commit ? <div>commit: {selectedEvidence.commit}</div> : null}
                    {selectedEvidence.kind ? <div>kind: {selectedEvidence.kind}</div> : null}
                  </div>
                </div>
                <Link2 className="size-4 shrink-0 text-muted-foreground" />
              </div>
              <EvidenceSnippet
                detail={selectedEvidenceDetail}
                error={selectedEvidenceId ? evidenceDetailErrors[selectedEvidenceId] : undefined}
              />
              <div className="mt-3 flex flex-wrap gap-2">
                <Button asChild variant="outline" size="sm">
                  <Link href={`/evidence/${encodeURIComponent(selectedEvidence.evidenceId)}`}>
                    <ExternalLink className="size-4" />
                    Open in evidence viewer
                  </Link>
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => copyEvidenceLink(selectedEvidence.evidenceId)}
                >
                  <Copy className="size-4" />
                  {copiedEvidenceId === selectedEvidence.evidenceId ? "Copied" : "Copy link"}
                </Button>
              </div>
              {selectedGroupRefs.length > 1 ? (
                <div className="mt-4 rounded-md border border-border bg-background/55 p-2">
                  <div className="text-xs font-semibold text-foreground">
                    Evidence group · {selectedGroupRefs.length} refs
                  </div>
                  <div className="mt-2 space-y-1">
                    {selectedGroupRefs.slice(0, 8).map((ref) => (
                      <button
                        key={ref.evidenceId}
                        type="button"
                        onClick={() => selectEvidence(ref.evidenceId, selectedEvidenceGroupIds)}
                        className={`block w-full rounded px-2 py-1 text-left text-xs ${
                          selectedEvidence.evidenceId === ref.evidenceId
                            ? "bg-[hsl(var(--signal)/0.14)] text-foreground"
                            : "text-muted-foreground hover:bg-secondary/40"
                        }`}
                      >
                        <span className="font-mono">
                          {evidenceNumberLabel(ref.evidenceId, evidenceNumberMap)}
                        </span>{" "}
                        <span className="truncate">
                          {ref.location ?? ref.repo ?? ref.evidenceId}
                        </span>
                      </button>
                    ))}
                    {selectedGroupRefs.length > 8 ? (
                      <div className="px-2 text-xs text-muted-foreground">
                        +{selectedGroupRefs.length - 8} more in this evidence group
                      </div>
                    ) : null}
                  </div>
                </div>
              ) : null}
            </div>
          ) : evidenceIds.length > 0 ? (
            <div className="rounded-md border border-dashed border-border bg-secondary/20 px-3 py-8 text-center text-sm text-muted-foreground">
              Click any evidence marker or source row to inspect its repo, path, line range, and
              commit details here.
            </div>
          ) : null}
          {evidenceIds.length > 0 ? (
            <div className="space-y-2">
              {(sidePanelExpanded ? evidenceRefs : evidenceRefs.slice(0, 10)).map((evidenceRef) => (
                <div
                  id={`evidence-list-${evidenceRef.evidenceId}`}
                  key={evidenceRef.evidenceId}
                  className={`flex items-center gap-2 rounded-md border p-2 ${
                    selectedEvidence?.evidenceId === evidenceRef.evidenceId
                      ? "border-[hsl(var(--signal)/0.45)] bg-[hsl(var(--signal)/0.10)]"
                      : "border-border bg-secondary/25"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => selectEvidence(evidenceRef.evidenceId)}
                    className="min-w-0 flex-1 text-left text-xs"
                  >
                    <span className="block truncate font-mono font-medium text-primary">
                      {evidenceNumberLabel(evidenceRef.evidenceId, evidenceNumberMap)} evidence:
                      {evidenceRef.evidenceId}
                    </span>
                    <span className="mt-1 block truncate text-muted-foreground">
                      {evidenceRef.location ?? evidenceRef.repo ?? "source details pending"}
                    </span>
                  </button>
                  <span className="shrink-0 text-muted-foreground">
                    {selectedEvidence?.evidenceId === evidenceRef.evidenceId ? "selected" : "view"}
                  </span>
                  <Button
                    type="button"
                    variant="outline"
                    size="icon"
                    onClick={() => copyEvidenceLink(evidenceRef.evidenceId)}
                    aria-label={`copy evidence:${evidenceRef.evidenceId}`}
                  >
                    <Copy className="size-4" />
                  </Button>
                  <Button asChild variant="outline" size="icon">
                    <Link
                      href={`/evidence/${encodeURIComponent(evidenceRef.evidenceId)}`}
                      aria-label={`evidence:${evidenceRef.evidenceId}`}
                    >
                      <ExternalLink className="size-4" />
                    </Link>
                  </Button>
                </div>
              ))}
              {evidenceRefs.length > 10 ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="w-full"
                  onClick={() => setSidePanelExpanded((value) => !value)}
                >
                  {sidePanelExpanded
                    ? "Show 10 evidence refs"
                    : `Show all ${evidenceRefs.length} evidence refs`}
                </Button>
              ) : null}
            </div>
          ) : (
            <div className="rounded-md border border-dashed border-border bg-secondary/20 px-3 py-8 text-center text-sm text-muted-foreground">
              No evidence ids were found in this report.
            </div>
          )}
          <EvidenceCheckSummary evidenceCheck={report.evidence_check} reportType={report.report_type} />
          {debug ? (
            <pre className="hg-code hg-scrollbar max-h-[520px] overflow-auto rounded-md p-3 text-xs leading-5">
              <code>{JSON.stringify(report.evidence_check, null, 2)}</code>
            </pre>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}

function EvidenceTrustStrip({
  stats,
  evidenceCheck,
  reportType
}: {
  stats: { supported: number; unsupported: number; missing: number; status: string };
  evidenceCheck: Record<string, unknown>;
  reportType: string;
}) {
  const verified = stats.unsupported === 0 && stats.missing === 0;
  const agent = reportAgentSummary(evidenceCheck);
  const fallback = reportFallbackSummary(evidenceCheck);
  const quality = reportQualitySummary(evidenceCheck);
  const isComparison = reportType === "comparison";
  const claimLabel = isComparison ? "comparative claim" : "evidence-backed claim";
  const sectionCoverage = quality?.sectionCoverage ?? null;
  const coverageLabel =
    isComparison && sectionCoverage
      ? ` · sections with claims ${sectionCoverage.covered}/${sectionCoverage.required}`
      : "";
  const headingMissingLabel =
    stats.missing > 0
      ? ` · ${stats.missing} required heading${stats.missing === 1 ? "" : "s"} missing`
      : "";
  const sectionStatusLabel =
    isComparison && quality?.sectionGenerationStatus
      ? ` · analyzed sections ${quality.analyzedSectionCount}/${quality.sectionStatusCount}`
      : "";
  const scaffoldLabel =
    isComparison && quality?.scaffoldedSectionCount
      ? ` · scaffolded ${quality.scaffoldedSectionCount}`
      : "";
  return (
    <div
      className={`rounded-md border px-4 py-3 text-sm ${
        verified
          ? "border-[hsl(var(--signal)/0.35)] bg-[hsl(var(--signal)/0.10)]"
          : "border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.10)]"
      }`}
    >
      <div className="font-semibold">
        {verified ? "Evidence verified" : "Evidence review needed"}
      </div>
      <div className="mt-1 text-xs text-muted-foreground">
        {stats.supported} {claimLabel}
        {stats.supported === 1 ? "" : "s"} · {stats.unsupported} unsupported
        {coverageLabel}
        {sectionStatusLabel}
        {scaffoldLabel}
        {headingMissingLabel} · status:{stats.status}
      </div>
      <div className="mt-3 flex flex-wrap gap-2 text-xs">
        {agent ? (
          <span className="rounded border border-border bg-background/70 px-2 py-1">{agent}</span>
        ) : null}
        {quality ? (
          <span
            className={`rounded border px-2 py-1 ${
              quality.warningCount > 0
                ? "border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.10)] text-[hsl(var(--warning))]"
                : "border-border bg-background/70 text-muted-foreground"
            }`}
          >
            quality {quality.score}/100
            {quality.warningCount > 0
              ? ` · ${quality.warningCount} warning${quality.warningCount === 1 ? "" : "s"}`
              : quality.notes.length > 0
                ? ` · ${quality.notes.length} note${quality.notes.length === 1 ? "" : "s"}`
                : ""}
          </span>
        ) : null}
      </div>
      {fallback ? (
        <div className="mt-3 rounded-md border border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.12)] px-3 py-2 text-xs text-[hsl(var(--warning))]">
          <div className="font-semibold text-foreground">DeepAgents analysis fell back</div>
          <div className="mt-1 text-muted-foreground">
            Showing deterministic evidence-backed comparison because the live agent did not finish.
            {fallback.reason ? ` ${fallback.reason}` : ""}
          </div>
        </div>
      ) : null}
      {quality &&
      (quality.warnings.length > 0 ||
        quality.notes.length > 0 ||
        quality.decisions.length > 0 ||
        quality.implicationDiversity) ? (
        <QualityWarningDetails quality={quality} />
      ) : null}
    </div>
  );
}

function QualityWarningDetails({
  quality
}: {
  quality: {
    score: number;
    warningCount: number;
    warnings: string[];
    notes: string[];
    decisions: QualityDecision[];
    issueCounts: QualityIssueCounts | null;
    sectionCoverage: QualitySectionCoverage | null;
    implicationDiversity: QualityImplicationDiversity | null;
    sectionGenerationStatus: Record<string, QualitySectionGenerationStatus>;
    sectionStatusCount: number;
    analyzedSectionCount: number;
    scaffoldedSectionCount: number;
    claimFlow: QualityClaimFlow | null;
    claimRepairAttempts: ClaimRepairAttempt[];
    hardFailDiagnostics: HardFailDiagnostic[];
  };
}) {
  const [expanded, setExpanded] = useState(false);
  return (
    <div className="mt-3 rounded-md border border-border bg-background/50 p-2 text-xs">
      <button
        type="button"
        className="flex w-full items-center justify-between gap-3 text-left font-medium text-foreground"
        onClick={() => setExpanded((value) => !value)}
      >
          <span>
          Quality details
          {quality.warnings.length > 0
            ? ` · ${quality.warnings.length} warning${quality.warnings.length === 1 ? "" : "s"}`
            : ""}
          {quality.notes.length > 0
            ? ` · ${quality.notes.length} note${quality.notes.length === 1 ? "" : "s"}`
            : ""}{" "}
          · {quality.decisions.length} section decision
          {quality.decisions.length === 1 ? "" : "s"}
        </span>
        <span className="text-muted-foreground">{expanded ? "Hide" : "Show"}</span>
      </button>
      {expanded ? (
        <div className="mt-2 space-y-2 text-muted-foreground">
          {quality.warnings.map((warning) => (
            <div key={warning} className="rounded border border-border bg-secondary/25 px-2 py-1">
              {warning}
            </div>
          ))}
          {quality.notes.map((note) => (
            <div key={note} className="rounded border border-border bg-background/70 px-2 py-1">
              {note}
            </div>
          ))}
          {quality.issueCounts ? (
            <div className="rounded border border-border bg-secondary/25 px-2 py-1">
              Claim checks: {quality.issueCounts.hard_fail} hard fail ·{" "}
              {quality.issueCounts.soft_warn} needs review · {quality.issueCounts.info} info
            </div>
          ) : null}
          {quality.implicationDiversity ? (
            <div className="rounded border border-border bg-secondary/25 px-2 py-2">
              <div className="font-medium text-foreground">
                Implication diversity: {quality.implicationDiversity.distinct_kind_count}/
                {quality.implicationDiversity.required_distinct_kind_count || "n/a"}
              </div>
              <div className="mt-2 space-y-1">
                {IMPLICATION_KIND_ORDER.map((kind) => {
                  const count = quality.implicationDiversity?.kind_distribution[kind] ?? 0;
                  const maxCount = Math.max(
                    1,
                    ...Object.values(quality.implicationDiversity?.kind_distribution ?? {})
                  );
                  const width = Math.max(4, Math.round((count / maxCount) * 100));
                  return (
                    <div key={kind} className="grid grid-cols-[120px_1fr_24px] items-center gap-2">
                      <span className="font-mono text-[10px] text-muted-foreground">{kind}</span>
                      <span className="h-1.5 overflow-hidden rounded-full bg-secondary">
                        <span
                          className="block h-full rounded-full bg-[hsl(var(--signal))]"
                          style={{ width: `${count > 0 ? width : 0}%` }}
                        />
                      </span>
                      <span className="text-right font-mono text-[10px] text-muted-foreground">
                        {count}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : null}
          {quality.sectionCoverage ? (
            <div className="rounded border border-border bg-secondary/25 px-2 py-1">
              <div className="font-medium text-foreground">
                Sections with claims: {quality.sectionCoverage.covered}/{quality.sectionCoverage.required}
              </div>
              {quality.sectionCoverage.missing_sections.length > 0 ? (
                <div className="mt-0.5">
                  No comparative claims: {quality.sectionCoverage.missing_sections.join(", ")}
                </div>
              ) : null}
              {quality.sectionCoverage.total_claims != null &&
              quality.sectionCoverage.total_claim_target != null ? (
                <div className="mt-0.5">
                  Claim target: {quality.sectionCoverage.total_claims}/
                  {quality.sectionCoverage.total_claim_target}
                </div>
              ) : null}
              {quality.sectionCoverage.sections_below_target.length > 0 ? (
                <div className="mt-0.5">
                  Below target: {quality.sectionCoverage.sections_below_target.join(", ")}
                </div>
              ) : null}
            </div>
          ) : null}
          {quality.claimFlow ? (
            <div className="rounded border border-border bg-secondary/25 px-2 py-1">
              <div className="font-medium text-foreground">
                Claim flow: {quality.claimFlow.final_narrative_claims ?? "n/a"} narrative /{" "}
                {quality.claimFlow.deepagents_structured_claims_total ?? "n/a"} structured total
                {quality.claimFlow.deepagents_structured_non_rendered_claims
                  ? ` · ${quality.claimFlow.deepagents_structured_non_rendered_claims} non-rendered`
                  : ""}
                {quality.claimFlow.soft_warning_repairs_accepted
                  ? ` · ${quality.claimFlow.soft_warning_repairs_accepted} soft repaired`
                  : ""}
              </div>
              <div className="mt-0.5">
                Structured total includes non-rendered appendix/unsupported claims; narrative claims are
                rendered comparison body claims.
              </div>
              {Object.keys(quality.claimFlow.deepagents_structured_non_rendered_claims_by_section).length >
              0 ? (
                <div className="mt-0.5">
                  Non-rendered:{" "}
                  {Object.entries(quality.claimFlow.deepagents_structured_non_rendered_claims_by_section)
                    .map(([section, count]) => `${section} ${count}`)
                    .join(", ")}
                </div>
              ) : null}
            </div>
          ) : null}
          {quality.sectionStatusCount > 0 ? (
            <div className="rounded border border-border bg-secondary/25 px-2 py-1">
              <div className="font-medium text-foreground">
                Section generation: {quality.analyzedSectionCount}/{quality.sectionStatusCount} analyzed
                {quality.scaffoldedSectionCount ? ` · ${quality.scaffoldedSectionCount} scaffolded` : ""}
              </div>
              <div className="mt-1 space-y-1">
                {Object.entries(quality.sectionGenerationStatus).map(([section, status]) => (
                  <div key={section} className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-foreground">{section}</span>
                    <SectionStatusBadge status={status} compact />
                    {status.repaired_claims ? (
                      <span>{status.repaired_claims} repaired</span>
                    ) : null}
                    {status.dropped_hard_failed_claims ? (
                      <span>{status.dropped_hard_failed_claims} dropped</span>
                    ) : null}
                  </div>
                ))}
              </div>
            </div>
          ) : null}
          {quality.hardFailDiagnostics.length > 0 ? (
            <div className="rounded border border-border bg-secondary/25 px-2 py-1">
              <div className="font-medium text-foreground">
                Hard-fail diagnostics: {quality.hardFailDiagnostics.length}
              </div>
              <div className="mt-1 space-y-1">
                {quality.hardFailDiagnostics.slice(0, 4).map((diagnostic) => (
                  <div key={`${diagnostic.claim_index}-${diagnostic.section}`} className="text-muted-foreground">
                    {diagnostic.section} claim {diagnostic.claim_index}:{" "}
                    {diagnostic.issues.join("; ") || "no reason recorded"}
                  </div>
                ))}
              </div>
            </div>
          ) : null}
          {quality.claimRepairAttempts.length > 0 ? (
            <div className="rounded border border-border bg-secondary/25 px-2 py-1">
              <div className="font-medium text-foreground">
                Claim repair attempts: {quality.claimRepairAttempts.length}
              </div>
              <div className="mt-1 space-y-1">
                {quality.claimRepairAttempts.slice(0, 4).map((attempt, index) => (
                  <div key={`${attempt.claim_index}-${attempt.status}-${index}`}>
                    {attempt.section ?? "Unknown section"} claim {attempt.claim_index}: {attempt.status}
                    {attempt.repair_severity ? ` · ${attempt.repair_severity}` : ""}
                    {attempt.reason ? ` · ${attempt.reason}` : ""}
                  </div>
                ))}
              </div>
            </div>
          ) : null}
          {quality.decisions.map((decision, index) => (
            <div
              key={`${decision.section}-${decision.action}-${index}`}
              className="rounded border border-border bg-secondary/25 px-2 py-1"
            >
              <div className="font-medium text-foreground">
                {decision.section}: {decision.action}
              </div>
              <div className="mt-0.5">
                {decision.reason}
                {typeof decision.claim_count_before === "number" &&
                typeof decision.claim_count_after === "number"
                  ? ` · claims ${decision.claim_count_before}→${decision.claim_count_after}`
                  : ""}
              </div>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function SectionStatusBadge({
  status,
  compact = false
}: {
  status: QualitySectionGenerationStatus;
  compact?: boolean;
}) {
  const label =
    status.status === "scaffolded"
      ? "Scaffolded"
      : status.status === "repaired"
        ? "Repaired"
        : "Analyzed";
  const className =
    status.status === "scaffolded"
      ? "border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.10)] text-[hsl(var(--warning))]"
      : status.status === "repaired"
        ? "border-[hsl(var(--signal)/0.35)] bg-[hsl(var(--signal)/0.10)] text-[hsl(var(--signal))]"
        : "border-border bg-secondary/40 text-muted-foreground";
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 font-mono ${
        compact ? "text-[10px]" : "text-xs"
      } ${className}`}
      title={status.reason ?? status.action ?? label}
    >
      {label}
    </span>
  );
}

function UnsupportedClaimsBanner({ count }: { count: number }) {
  return (
    <div className="flex items-start gap-3 rounded-md border border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.10)] px-4 py-3 text-sm text-[hsl(var(--warning))]">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" />
      <div>
        <div className="font-semibold">
          Evidence check found {count} unsupported claim{count === 1 ? "" : "s"}.
        </div>
        <div className="mt-1 text-xs">
          Review the Unsupported Claims section before treating this report as fully verified.
        </div>
      </div>
    </div>
  );
}

function ReportToc({
  sections,
  activeAnchor,
  onSelect
}: {
  sections: ReportSection[];
  activeAnchor: string | null;
  onSelect: (anchor: string) => void;
}) {
  return (
    <nav className="sticky top-16 z-10 -mx-1 flex gap-2 overflow-x-auto rounded-md border border-border bg-background/90 p-2 backdrop-blur">
      {sections.map((section) => (
        <a
          key={section.anchor}
          href={`#${section.anchor}`}
          onClick={() => onSelect(section.anchor)}
          className={`shrink-0 rounded-md border px-2.5 py-1 text-xs font-medium transition ${
            activeAnchor === section.anchor
              ? "border-primary/60 bg-primary/10 text-foreground"
              : "border-border bg-secondary/35 text-muted-foreground hover:border-primary/60 hover:text-foreground"
          }`}
        >
          {section.title}
        </a>
      ))}
    </nav>
  );
}

function MarkdownAppendix({ title, markdown }: { title: string; markdown: string }) {
  const [expanded, setExpanded] = useState(false);
  if (!markdown.trim()) return null;
  return (
    <section className="rounded-md border border-border bg-secondary/15 p-4">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 id={slugify(title)} className="text-sm font-semibold">
            {title}
          </h2>
          <p className="mt-1 text-xs text-muted-foreground">
            Appendix details are collapsed so the report body stays focused on narrative claims.
          </p>
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => setExpanded((value) => !value)}
        >
          {expanded ? "Hide" : "Show"}
        </Button>
      </div>
      {expanded ? (
        <div className="prose prose-invert mt-3 max-w-none text-xs prose-a:text-primary">
          <ReactMarkdown urlTransform={(url) => url}>{markdown}</ReactMarkdown>
        </div>
      ) : null}
    </section>
  );
}

function SourceAppendix({
  evidenceRefs,
  evidenceNumberMap,
  expanded,
  onToggle,
  onSelectEvidence
}: {
  evidenceRefs: ReportEvidenceRef[];
  evidenceNumberMap: Map<string, number>;
  expanded: boolean;
  onToggle: () => void;
  onSelectEvidence: (evidenceId: string) => void;
}) {
  if (evidenceRefs.length === 0) return null;
  const visibleRefs = expanded ? evidenceRefs : evidenceRefs.slice(0, 5);
  return (
    <section className="rounded-md border border-border bg-secondary/15 p-4">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 id="source-appendix" className="text-sm font-semibold">
            Source Appendix
          </h2>
          <p className="mt-1 text-xs text-muted-foreground">
            Showing {visibleRefs.length} of {evidenceRefs.length} source refs.
          </p>
        </div>
        {evidenceRefs.length > 5 ? (
          <Button type="button" variant="outline" size="sm" onClick={onToggle}>
            {expanded ? "Show 5" : `Show all ${evidenceRefs.length}`}
          </Button>
        ) : null}
      </div>
      <div className="mt-3 space-y-2">
        {visibleRefs.map((ref) => (
          <button
            key={ref.evidenceId}
            type="button"
            onClick={() => onSelectEvidence(ref.evidenceId)}
            className="block w-full rounded-md border border-border bg-background/50 p-2 text-left text-xs transition hover:border-primary/60"
          >
            <span className="block font-mono font-medium text-primary">
              {evidenceNumberLabel(ref.evidenceId, evidenceNumberMap)} evidence:{ref.evidenceId}
            </span>
            <span className="mt-1 block text-muted-foreground">
              {[ref.repo, ref.location, ref.commit ? `commit:${ref.commit}` : null, ref.kind]
                .filter(Boolean)
                .join(" · ") || "source details pending"}
            </span>
          </button>
        ))}
      </div>
    </section>
  );
}

function EvidenceSnippet({
  detail,
  error
}: {
  detail: EvidenceResponse | null | undefined;
  error: string | undefined;
}) {
  if (error) {
    return (
      <div className="mt-3 rounded-md border border-[hsl(var(--warning)/0.35)] bg-[hsl(var(--warning)/0.10)] p-2 text-xs text-[hsl(var(--warning))]">
        {error}
      </div>
    );
  }
  if (detail === undefined) {
    return (
      <div className="mt-3 rounded-md border border-border bg-background/45 p-2 text-xs text-muted-foreground">
        Loading source snippet...
      </div>
    );
  }
  if (!detail?.snippet) {
    return (
      <div className="mt-3 rounded-md border border-border bg-background/45 p-2 text-xs text-muted-foreground">
        No source snippet is available for this evidence record.
      </div>
    );
  }
  const lineRange = [detail.start_line ?? detail.line_start, detail.end_line ?? detail.line_end]
    .filter((value) => typeof value === "number")
    .join("-");
  return (
    <div className="mt-3 rounded-md border border-border bg-background/65 p-2">
      <div className="mb-2 text-xs text-muted-foreground">
        {detail.source_path}
        {lineRange ? `:${lineRange}` : ""}
      </div>
      <pre className="hg-code whitespace-pre-wrap rounded p-2 text-xs leading-5">
        <code>{detail.snippet}</code>
      </pre>
    </div>
  );
}

function EvidenceCheckSummary({
  evidenceCheck,
  reportType
}: {
  evidenceCheck: Record<string, unknown>;
  reportType: string;
}) {
  const { status, supported, unsupported, missing } = evidenceCheckCounts(evidenceCheck);
  const missingLabel = reportType === "comparison" ? "headings missing" : "missing";
  return (
    <div className="rounded-md border border-border bg-secondary/20 p-3 text-sm">
      <div className="font-semibold">Evidence Check</div>
      <div className="mt-2 grid grid-cols-3 gap-2 text-xs">
        <div className="rounded border border-border bg-background/65 px-2 py-1">
          <div className="font-medium text-foreground">{supported}</div>
          <div className="text-muted-foreground">supported</div>
        </div>
        <div className="rounded border border-border bg-background/65 px-2 py-1">
          <div className="font-medium text-foreground">{unsupported}</div>
          <div className="text-muted-foreground">unsupported</div>
        </div>
        <div className="rounded border border-border bg-background/65 px-2 py-1">
          <div className="font-medium text-foreground">{missing}</div>
          <div className="text-muted-foreground">{missingLabel}</div>
        </div>
      </div>
      <div className="mt-2 text-xs text-muted-foreground">status: {status}</div>
    </div>
  );
}

export function extractEvidenceIds(markdown: string, evidenceCheck: Record<string, unknown>) {
  return extractEvidenceRefs(markdown, evidenceCheck).map((ref) => ref.evidenceId);
}

export type ReportEvidenceRef = {
  evidenceId: string;
  repo: string | null;
  location: string | null;
  commit: string | null;
  kind: string | null;
};

type ReportSection = {
  title: string;
  anchor: string;
};

type QualityDecision = {
  section?: string;
  action?: string;
  reason?: string;
  claim_count_before?: number;
  claim_count_after?: number;
};

type QualityIssueCounts = {
  hard_fail: number;
  soft_warn: number;
  info: number;
};

type QualitySectionGenerationStatus = {
  status: "analyzed" | "repaired" | "scaffolded" | string;
  action?: string;
  reason?: string;
  claim_count_before?: number;
  claim_count_after?: number;
  dropped_hard_failed_claims?: number;
  repaired_claims?: number;
};

type ClaimRepairAttempt = {
  claim_index: number | string;
  section?: string;
  status: string;
  reason?: string;
  repair_severity?: string;
};

type HardFailDiagnostic = {
  claim_index: number | string;
  section?: string;
  issues: string[];
};

type QualitySectionCoverage = {
  covered: number;
  required: number;
  missing_sections: string[];
  claims_by_section: Record<string, number>;
  sections_below_target: string[];
  min_claims_per_section: number | null;
  total_claims: number | null;
  total_claim_target: number | null;
};

type QualityClaimFlow = {
  deepagents_structured_claims_total: number | null;
  deepagents_structured_core_claims: number | null;
  deepagents_structured_render_eligible_claims: number | null;
  deepagents_structured_non_rendered_claims: number | null;
  deepagents_structured_non_rendered_claims_by_section: Record<string, number>;
  final_narrative_claims: number | null;
  soft_warning_repairs_accepted: number | null;
};

type QualityImplicationDiversity = {
  kind_distribution: Record<string, number>;
  distinct_kind_count: number;
  required_distinct_kind_count: number;
  passed: boolean;
};

const IMPLICATION_KIND_ORDER = [
  "design_intent",
  "behavioral_diff",
  "audience_diff",
  "trade_off",
  "discoverability"
];

export function extractEvidenceRefs(
  markdown: string,
  evidenceCheck: Record<string, unknown>
): ReportEvidenceRef[] {
  const text = `${markdown}\n${JSON.stringify(evidenceCheck)}`;
  const ids = Array.from(
    new Set(Array.from(text.matchAll(/evidence:([A-Za-z0-9._:-]+)/g), (match) => match[1]))
  );
  const sourceRows = new Map<string, ReportEvidenceRef>();
  for (const line of markdown.split("\n")) {
    const evidenceMatch = line.match(/evidence:([A-Za-z0-9._:-]+)/);
    if (!evidenceMatch) continue;
    const evidenceId = evidenceMatch[1];
    const repo = line.match(/repo:`?([^`|]+)`?/)?.[1]?.trim() ?? null;
    const location = line.match(/`\s*([^`]+?:\d+(?:-\d+)?)\s*`/)?.[1]?.trim() ?? null;
    const commit = line.match(/commit:([^|]+)/)?.[1]?.trim() ?? null;
    const kind = line.match(/kind:`?([^`|]+)`?/)?.[1]?.trim() ?? null;
    sourceRows.set(evidenceId, { evidenceId, repo, location, commit, kind });
  }
  return ids.map(
    (evidenceId) =>
      sourceRows.get(evidenceId) ?? {
        evidenceId,
        repo: null,
        location: null,
        commit: null,
        kind: null
      }
  );
}

export function assignEvidenceNumbers(evidenceIds: string[]) {
  const numbers = new Map<string, number>();
  for (const evidenceId of evidenceIds) {
    if (!numbers.has(evidenceId)) {
      numbers.set(evidenceId, numbers.size + 1);
    }
  }
  return numbers;
}

export function evidenceNumberLabel(evidenceId: string, evidenceNumberMap: Map<string, number>) {
  const number = evidenceNumberMap.get(evidenceId);
  return number ? `(${number})` : "(?)";
}

function evidenceGroupLabel(evidenceIds: string[], evidenceNumberMap: Map<string, number>) {
  const numbers = evidenceIds
    .map((evidenceId) => evidenceNumberMap.get(evidenceId))
    .filter((value): value is number => typeof value === "number");
  if (numbers.length === 0) return `${evidenceIds.length} evidence`;
  if (numbers.length === 1) return `(${numbers[0]})`;
  const sorted = [...numbers].sort((left, right) => left - right);
  const consecutive = sorted.every(
    (value, index) => index === 0 || value === sorted[index - 1] + 1
  );
  if (consecutive) return `(${sorted[0]}-${sorted[sorted.length - 1]})`;
  return `${numbers.length} evidence`;
}

export function linkEvidenceMarkers(
  markdown: string,
  evidenceNumberMap: Map<string, number> = new Map()
) {
  const collapsedGroups = markdown.replace(/\(([^)]*evidence:[^)]+)\)/g, (match, group: string) => {
    const evidenceIds = Array.from(
      new Set(Array.from(group.matchAll(/evidence:([A-Za-z0-9._:-]+)/g), (item) => item[1]))
    );
    if (evidenceIds.length === 0) return match;
    return `([${evidenceGroupLabel(evidenceIds, evidenceNumberMap)}](harnessgraph-evidence-group://${evidenceIds.join(",")}))`;
  });
  return collapsedGroups.replace(
    /(^|[\s([|])evidence:([A-Za-z0-9._:-]+)/g,
    (_match, prefix: string, evidenceId: string) =>
      `${prefix}[${evidenceNumberLabel(evidenceId, evidenceNumberMap)}](harnessgraph-evidence://${evidenceId})`
  );
}

export function removeMarkdownSection(markdown: string, heading: string) {
  const lines = markdown.split("\n");
  const output: string[] = [];
  let skipping = false;
  const target = `## ${heading}`.toLowerCase();
  for (const line of lines) {
    if (line.trim().toLowerCase() === target) {
      skipping = true;
      continue;
    }
    if (skipping && /^##\s+/.test(line)) {
      skipping = false;
    }
    if (!skipping) output.push(line);
  }
  return output.join("\n").trim();
}

export function extractMarkdownSection(markdown: string, heading: string) {
  const lines = markdown.split("\n");
  const output: string[] = [];
  let collecting = false;
  const target = `## ${heading}`.toLowerCase();
  for (const line of lines) {
    if (line.trim().toLowerCase() === target) {
      collecting = true;
      continue;
    }
    if (collecting && /^##\s+/.test(line)) {
      break;
    }
    if (collecting) output.push(line);
  }
  return output.join("\n").trim();
}

export function extractTableOfContents(markdown: string): ReportSection[] {
  const sections = Array.from(markdown.matchAll(/^##\s+(.+)$/gm), (match) => {
    const title = match[1].trim();
    return { title, anchor: slugify(title) };
  });
  return sections.filter((section) => section.title.toLowerCase() !== "source appendix");
}

function unsupportedClaimsCount(evidenceCheck: Record<string, unknown>) {
  return Array.isArray(evidenceCheck.unsupported_claims)
    ? evidenceCheck.unsupported_claims.length
    : 0;
}

function evidenceCheckCounts(evidenceCheck: Record<string, unknown>) {
  const narrativeClaimCount =
    typeof evidenceCheck.narrative_claim_count === "number"
      ? evidenceCheck.narrative_claim_count
      : null;
  return {
    status: typeof evidenceCheck.status === "string" ? evidenceCheck.status : "unknown",
    supported:
      narrativeClaimCount ??
      (Array.isArray(evidenceCheck.supported_claims) ? evidenceCheck.supported_claims.length : 0),
    unsupported: Array.isArray(evidenceCheck.unsupported_claims)
      ? evidenceCheck.unsupported_claims.length
      : 0,
    missing: Array.isArray(evidenceCheck.missing_sections)
      ? evidenceCheck.missing_sections.length
      : 0
  };
}

function reportAgentSummary(evidenceCheck: Record<string, unknown>) {
  const deepagents = evidenceCheck.deepagents;
  const fallback = evidenceCheck.generator_fallback;
  if (fallback && typeof fallback === "object" && "to" in fallback) {
    const target = typeof fallback.to === "string" ? fallback.to : "fallback";
    return `fallback: ${target}`;
  }
  if (!deepagents || typeof deepagents !== "object") return null;
  const mode =
    "mode" in deepagents && typeof deepagents.mode === "string" ? deepagents.mode : "deepagents";
  const model =
    "model" in deepagents && typeof deepagents.model === "string"
      ? deepagents.model
      : "model unset";
  const refinement =
    "refinement_count" in deepagents && typeof deepagents.refinement_count === "number"
      ? ` · ${deepagents.refinement_count} refinement${deepagents.refinement_count === 1 ? "" : "s"}`
      : "";
  const routing =
    "model_routing" in deepagents && deepagents.model_routing && typeof deepagents.model_routing === "object"
      ? modelRoutingSummary(deepagents.model_routing as Record<string, unknown>, model)
      : "";
  const cost =
    "estimated_model_cost_usd" in deepagents && typeof deepagents.estimated_model_cost_usd === "number"
      ? ` · est $${deepagents.estimated_model_cost_usd.toFixed(2)}`
      : "";
  return `${mode} · ${model}${routing}${refinement}${cost}`;
}

function reportFallbackSummary(evidenceCheck: Record<string, unknown>) {
  const fallback = evidenceCheck.generator_fallback;
  if (!fallback || typeof fallback !== "object") return null;
  const from = "from" in fallback && typeof fallback.from === "string" ? fallback.from : "DeepAgents";
  const to = "to" in fallback && typeof fallback.to === "string" ? fallback.to : "deterministic";
  const reason = "reason" in fallback && typeof fallback.reason === "string" ? fallback.reason : "";
  return { from, to, reason };
}

function modelRoutingSummary(modelRouting: Record<string, unknown>, baseModel: string) {
  const routedModels = Object.values(modelRouting)
    .filter((value): value is string => typeof value === "string" && value !== baseModel && value !== "unset")
    .filter((value, index, values) => values.indexOf(value) === index);
  return routedModels.length > 0 ? ` · routed:${routedModels.join(",")}` : "";
}

function reportQualitySummary(evidenceCheck: Record<string, unknown>) {
  const rawScore = evidenceCheck.quality_score;
  const score = typeof rawScore === "number" ? rawScore : null;
  const warnings = Array.isArray(evidenceCheck.quality_warnings)
    ? evidenceCheck.quality_warnings.filter((warning): warning is string => typeof warning === "string")
    : [];
  const notes = Array.isArray(evidenceCheck.quality_notes)
    ? evidenceCheck.quality_notes.filter((note): note is string => typeof note === "string")
    : [];
  const decisions = Array.isArray(evidenceCheck.quality_decisions)
    ? evidenceCheck.quality_decisions
        .filter((decision): decision is Record<string, unknown> => Boolean(decision) && typeof decision === "object")
        .map((decision) => ({
          section: typeof decision.section === "string" ? decision.section : "Unknown section",
          action: typeof decision.action === "string" ? decision.action : "recorded",
          reason: typeof decision.reason === "string" ? decision.reason : "No reason recorded.",
          claim_count_before:
            typeof decision.claim_count_before === "number"
              ? decision.claim_count_before
              : undefined,
          claim_count_after:
            typeof decision.claim_count_after === "number" ? decision.claim_count_after : undefined
        }))
    : [];
  const issueCounts = parseQualityIssueCounts(evidenceCheck.quality_issue_counts);
  const sectionCoverage = parseSectionCoverage(evidenceCheck.section_coverage);
  const implicationDiversity = parseImplicationDiversity(evidenceCheck.implication_diversity);
  const sectionGenerationStatus = parseSectionGenerationStatus(evidenceCheck.section_generation_status);
  const sectionStatusValues = Object.values(sectionGenerationStatus);
  const sectionStatusCount = sectionStatusValues.length;
  const scaffoldedSectionCount = sectionStatusValues.filter((status) => status.status === "scaffolded").length;
  const analyzedSectionCount = sectionStatusValues.filter((status) => status.status !== "scaffolded").length;
  const claimFlow = parseClaimFlow(evidenceCheck.claim_flow);
  const claimRepairAttempts = parseClaimRepairAttempts(evidenceCheck.claim_repair_attempts);
  const hardFailDiagnostics = parseHardFailDiagnostics(evidenceCheck.hard_fail_claim_diagnostics);
  if (
    score == null &&
    warnings.length === 0 &&
    notes.length === 0 &&
    decisions.length === 0 &&
    issueCounts == null &&
    sectionCoverage == null &&
    implicationDiversity == null &&
    sectionStatusCount === 0 &&
    claimFlow == null &&
    claimRepairAttempts.length === 0 &&
    hardFailDiagnostics.length === 0
  )
    return null;
  return {
    score: score ?? 0,
    warningCount: warnings.length,
    warnings,
    notes,
    decisions,
    issueCounts,
    sectionCoverage,
    implicationDiversity,
    sectionGenerationStatus,
    sectionStatusCount,
    analyzedSectionCount,
    scaffoldedSectionCount,
    claimFlow,
    claimRepairAttempts,
    hardFailDiagnostics
  };
}

function parseQualityIssueCounts(value: unknown): QualityIssueCounts | null {
  if (!value || typeof value !== "object") return null;
  const record = value as Record<string, unknown>;
  const hardFail = typeof record.hard_fail === "number" ? record.hard_fail : 0;
  const softWarn = typeof record.soft_warn === "number" ? record.soft_warn : 0;
  const info = typeof record.info === "number" ? record.info : 0;
  if (hardFail === 0 && softWarn === 0 && info === 0) return null;
  return { hard_fail: hardFail, soft_warn: softWarn, info };
}

function parseSectionCoverage(value: unknown): QualitySectionCoverage | null {
  if (!value || typeof value !== "object") return null;
  const record = value as Record<string, unknown>;
  const covered = typeof record.covered === "number" ? record.covered : null;
  const required = typeof record.required === "number" ? record.required : null;
  if (covered == null || required == null) return null;
  const missing_sections = Array.isArray(record.missing_sections)
    ? record.missing_sections.filter((section): section is string => typeof section === "string")
    : [];
  const rawClaimsBySection = record.claims_by_section;
  const claims_by_section: Record<string, number> = {};
  if (rawClaimsBySection && typeof rawClaimsBySection === "object") {
    for (const [section, count] of Object.entries(rawClaimsBySection as Record<string, unknown>)) {
      if (typeof count === "number") claims_by_section[section] = count;
    }
  }
  const sections_below_target = Array.isArray(record.sections_below_target)
    ? record.sections_below_target.filter((section): section is string => typeof section === "string")
    : [];
  const min_claims_per_section =
    typeof record.min_claims_per_section === "number" ? record.min_claims_per_section : null;
  const total_claims = typeof record.total_claims === "number" ? record.total_claims : null;
  const total_claim_target =
    typeof record.total_claim_target === "number" ? record.total_claim_target : null;
  return {
    covered,
    required,
    missing_sections,
    claims_by_section,
    sections_below_target,
    min_claims_per_section,
    total_claims,
    total_claim_target
  };
}

function parseClaimFlow(value: unknown): QualityClaimFlow | null {
  if (!value || typeof value !== "object") return null;
  const record = value as Record<string, unknown>;
  const structuredTotal =
    typeof record.deepagents_structured_claims_total === "number"
      ? record.deepagents_structured_claims_total
      : typeof record.deepagents_structured_claims === "number"
        ? record.deepagents_structured_claims
        : null;
  const finalNarrative =
    typeof record.final_narrative_claims === "number" ? record.final_narrative_claims : null;
  if (structuredTotal == null && finalNarrative == null) return null;
  const nonRenderedBySection: Record<string, number> = {};
  const rawNonRenderedBySection = record.deepagents_structured_non_rendered_claims_by_section;
  if (rawNonRenderedBySection && typeof rawNonRenderedBySection === "object") {
    for (const [section, count] of Object.entries(rawNonRenderedBySection as Record<string, unknown>)) {
      if (typeof count === "number") nonRenderedBySection[section] = count;
    }
  }
  return {
    deepagents_structured_claims_total: structuredTotal,
    deepagents_structured_core_claims:
      typeof record.deepagents_structured_core_claims === "number"
        ? record.deepagents_structured_core_claims
        : null,
    deepagents_structured_render_eligible_claims:
      typeof record.deepagents_structured_render_eligible_claims === "number"
        ? record.deepagents_structured_render_eligible_claims
        : null,
    deepagents_structured_non_rendered_claims:
      typeof record.deepagents_structured_non_rendered_claims === "number"
        ? record.deepagents_structured_non_rendered_claims
        : null,
    deepagents_structured_non_rendered_claims_by_section: nonRenderedBySection,
    final_narrative_claims: finalNarrative,
    soft_warning_repairs_accepted:
      typeof record.soft_warning_repairs_accepted === "number"
        ? record.soft_warning_repairs_accepted
        : null
  };
}

function parseImplicationDiversity(value: unknown): QualityImplicationDiversity | null {
  if (!value || typeof value !== "object") return null;
  const record = value as Record<string, unknown>;
  const rawDistribution = record.kind_distribution;
  if (!rawDistribution || typeof rawDistribution !== "object") return null;
  const kind_distribution: Record<string, number> = {};
  for (const kind of IMPLICATION_KIND_ORDER) {
    const count = (rawDistribution as Record<string, unknown>)[kind];
    kind_distribution[kind] = typeof count === "number" ? count : 0;
  }
  const distinct_kind_count =
    typeof record.distinct_kind_count === "number"
      ? record.distinct_kind_count
      : Object.values(kind_distribution).filter((count) => count > 0).length;
  const required_distinct_kind_count =
    typeof record.required_distinct_kind_count === "number"
      ? record.required_distinct_kind_count
      : 0;
  const passed = typeof record.passed === "boolean" ? record.passed : true;
  return { kind_distribution, distinct_kind_count, required_distinct_kind_count, passed };
}

function parseSectionGenerationStatus(value: unknown): Record<string, QualitySectionGenerationStatus> {
  if (!value || typeof value !== "object") return {};
  const output: Record<string, QualitySectionGenerationStatus> = {};
  for (const [section, rawStatus] of Object.entries(value as Record<string, unknown>)) {
    if (!rawStatus || typeof rawStatus !== "object") continue;
    const record = rawStatus as Record<string, unknown>;
    const status = typeof record.status === "string" ? record.status : "analyzed";
    output[section] = {
      status,
      action: typeof record.action === "string" ? record.action : undefined,
      reason: typeof record.reason === "string" ? record.reason : undefined,
      claim_count_before:
        typeof record.claim_count_before === "number" ? record.claim_count_before : undefined,
      claim_count_after:
        typeof record.claim_count_after === "number" ? record.claim_count_after : undefined,
      dropped_hard_failed_claims:
        typeof record.dropped_hard_failed_claims === "number"
          ? record.dropped_hard_failed_claims
          : undefined,
      repaired_claims: typeof record.repaired_claims === "number" ? record.repaired_claims : undefined
    };
  }
  return output;
}

function parseClaimRepairAttempts(value: unknown): ClaimRepairAttempt[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object")
    .map((item) => ({
      claim_index:
        typeof item.claim_index === "number" || typeof item.claim_index === "string"
          ? item.claim_index
          : "?",
      section: typeof item.section === "string" ? item.section : undefined,
      status: typeof item.status === "string" ? item.status : "recorded",
      reason: typeof item.reason === "string" ? item.reason : undefined,
      repair_severity: typeof item.repair_severity === "string" ? item.repair_severity : undefined
    }));
}

function parseHardFailDiagnostics(value: unknown): HardFailDiagnostic[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object")
    .map((item) => ({
      claim_index:
        typeof item.claim_index === "number" || typeof item.claim_index === "string"
          ? item.claim_index
          : "?",
      section: typeof item.section === "string" ? item.section : undefined,
      issues: Array.isArray(item.issues)
        ? item.issues.filter((issue): issue is string => typeof issue === "string")
        : []
    }));
}

function textFromChildren(children: ReactNode): string {
  if (Array.isArray(children)) return children.map(textFromChildren).join("");
  if (typeof children === "string" || typeof children === "number") return String(children);
  return "";
}

function slugify(value: string) {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9가-힣]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

function parseEvidenceHref(href: string | undefined) {
  if (href?.startsWith("harnessgraph-evidence-group://")) {
    return href.replace("harnessgraph-evidence-group://", "").split(",").filter(Boolean);
  }
  if (href?.startsWith("harnessgraph-evidence://")) {
    return [href.replace("harnessgraph-evidence://", "")];
  }
  return [];
}
