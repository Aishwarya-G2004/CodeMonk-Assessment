"use client";

import { ChevronDown, Database, ExternalLink, FileText, Globe } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { api } from "@/lib/api";
import type { Citation, DocumentCitation, TableCitation, WebCitation } from "@/lib/types";

export function citationDomId(messageId: string, citationId: string) {
  return `cite-${messageId}-${citationId}`;
}

function VersionBadge({ c }: { c: DocumentCitation }) {
  if (c.version_status === "latest") return <Badge variant="secondary">Latest version</Badge>;
  if (c.version_status === "only_version") return <Badge variant="secondary">Only version</Badge>;
  if (c.version_status === "superseded")
    return (
      <Badge variant="outline" className="border-amber-500/60 text-amber-700 dark:text-amber-400">
        Older version{c.latest_date ? ` - latest is ${c.latest_date}` : ""}
      </Badge>
    );
  if (c.version_status === "not_yet_effective") return <Badge variant="outline">Not yet effective</Badge>;
  return <Badge variant="outline">Undated</Badge>;
}

function DocumentBody({ c }: { c: DocumentCitation }) {
  const where = [c.section && `Section "${c.section}"`, c.page ? `page ${c.page}` : null].filter(Boolean).join(", ");
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <a
          href={api.fileDownloadUrl(c.file_id)}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 font-medium hover:underline"
        >
          {c.filename} <ExternalLink className="size-3" />
        </a>
        <VersionBadge c={c} />
      </div>
      <p className="text-xs text-muted-foreground">
        {c.document_date ? `${c.date_label ?? "Dated"}: ${c.document_date}` : "No document date"}
        {c.version_label ? ` - version ${c.version_label}` : ""}
        {where ? ` - ${where}` : ""}
      </p>
      <blockquote className="mt-1.5 whitespace-pre-line border-l-2 pl-2 text-xs text-muted-foreground">{c.quote}</blockquote>
    </>
  );
}

function TableBody({ c, open }: { c: TableCitation; open: boolean }) {
  return (
    <>
      <p className="font-medium">
        Computed from table{c.tables.length > 1 ? "s" : ""}: {c.tables.join(", ")}
      </p>
      {c.explanation && <p className="text-xs text-muted-foreground">{c.explanation}</p>}
      {c.assumptions.length > 0 && (
        <p className="text-xs text-muted-foreground">Assumptions: {c.assumptions.join("; ")}</p>
      )}
      {c.business_rules.map((r, i) => (
        <p key={i} className="text-xs text-muted-foreground">
          Business rule applied from <span className="font-medium">{r.filename}</span>
          {r.section ? `, section "${r.section}"` : ""}
        </p>
      ))}
      <Collapsible defaultOpen={open}>
        <CollapsibleTrigger className="mt-1.5 inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline">
          <ChevronDown className="size-3" /> Show SQL and result ({c.row_count} row{c.row_count === 1 ? "" : "s"})
        </CollapsibleTrigger>
        <CollapsibleContent>
          <pre className="mt-1.5 overflow-x-auto rounded-md bg-muted p-2 text-[11px] leading-relaxed">{c.sql}</pre>
          <div className="mt-1.5 max-h-56 overflow-auto rounded-md border">
            <table className="w-full text-[11px]">
              <thead className="sticky top-0 bg-muted">
                <tr>
                  {c.columns.map((col) => (
                    <th key={col} className="px-2 py-1 text-left font-medium">
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {c.rows.map((row, i) => (
                  <tr key={i} className="border-t">
                    {row.map((v, j) => (
                      <td key={j} className="whitespace-nowrap px-2 py-1">
                        {v === null ? "-" : String(v)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {c.truncated && <p className="mt-1 text-[11px] text-muted-foreground">Showing the first {c.rows.length} rows.</p>}
        </CollapsibleContent>
      </Collapsible>
    </>
  );
}

function WebBody({ c }: { c: WebCitation }) {
  return (
    <>
      <a href={c.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium hover:underline">
        {c.title} <ExternalLink className="size-3" />
      </a>
      <p className="truncate text-xs text-muted-foreground">{c.url}</p>
      {c.snippet && <p className="mt-1 text-xs text-muted-foreground">{c.snippet}</p>}
    </>
  );
}

const ICON = { table: Database, document: FileText, web: Globe };

export function CitationCard({
  citation,
  messageId,
  highlighted,
}: {
  citation: Citation;
  messageId: string;
  highlighted: boolean;
}) {
  const Icon = ICON[citation.type];
  const [flash, setFlash] = useState(false);
  useEffect(() => {
    if (!highlighted) return;
    setFlash(true);
    const t = setTimeout(() => setFlash(false), 1600);
    return () => clearTimeout(t);
  }, [highlighted]);

  return (
    <li
      id={citationDomId(messageId, citation.id)}
      className={`flex gap-2 rounded-md border p-2 text-sm transition-colors ${flash ? "border-primary bg-primary/5" : ""}`}
    >
      <span className="mt-0.5 inline-flex h-5 shrink-0 items-center gap-1 rounded bg-muted px-1.5 font-mono text-[11px]">
        <Icon className="size-3" aria-hidden />
        {citation.id}
      </span>
      <div className="min-w-0 flex-1">
        {citation.type === "document" && <DocumentBody c={citation} />}
        {citation.type === "table" && <TableBody c={citation} open={highlighted} />}
        {citation.type === "web" && <WebBody c={citation} />}
      </div>
    </li>
  );
}
