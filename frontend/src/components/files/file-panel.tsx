"use client";

import { FileSpreadsheet, FileText, FileUp, Loader2, Trash2, TriangleAlert } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { api, ApiError } from "@/lib/api";
import type { UploadedFile } from "@/lib/types";

const ACCEPT = ".csv,.pdf,.docx,.txt,.md";

function describe(f: UploadedFile): string {
  if (f.status === "failed") return f.error ?? "Processing failed";
  if (f.table) return `Table "${f.table.name}" - ${f.table.row_count.toLocaleString()} rows`;
  if (f.document) {
    const d = f.document;
    return [d.document_date && `${d.date_label ?? "Dated"} ${d.document_date}`, d.version_label && `v${d.version_label}`]
      .filter(Boolean)
      .join(" - ") || "Document (no date found)";
  }
  return f.status;
}

function FileRow({ file, onDelete }: { file: UploadedFile; onDelete: (f: UploadedFile) => void }) {
  const Icon = file.kind === "csv" ? FileSpreadsheet : FileText;
  const failed = file.status === "failed";
  return (
    <li className="group flex items-start gap-2 rounded-md px-1.5 py-1.5 hover:bg-muted/60">
      <Icon className={`mt-0.5 size-4 shrink-0 ${failed ? "text-destructive" : "text-muted-foreground"}`} aria-hidden />
      <div className="min-w-0 flex-1">
        <Tooltip>
          <TooltipTrigger
            render={
              <a
                href={api.fileDownloadUrl(file.id)}
                target="_blank"
                rel="noreferrer"
                className="block truncate text-sm hover:underline"
              />
            }
          >
            {file.original_filename}
          </TooltipTrigger>
          <TooltipContent className="max-w-xs">
            Open the original file
            {file.document?.sections.length ? ` - sections: ${file.document.sections.join(", ")}` : ""}
          </TooltipContent>
        </Tooltip>
        <p className={`truncate text-xs ${failed ? "text-destructive" : "text-muted-foreground"}`}>{describe(file)}</p>
      </div>
      <Badge variant={failed ? "destructive" : "secondary"} className="shrink-0 uppercase">
        {failed ? <TriangleAlert className="size-3" /> : null}
        {file.kind}
      </Badge>
      <Button
        variant="ghost"
        size="icon-xs"
        className="opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
        aria-label={`Delete ${file.original_filename}`}
        onClick={() => onDelete(file)}
      >
        <Trash2 />
      </Button>
    </li>
  );
}

export function FilePanel({ files, onChanged }: { files: UploadedFile[]; onChanged: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);

  async function upload(list: FileList | File[]) {
    const selected = Array.from(list);
    if (!selected.length) return;
    setUploading(true);
    const pending = toast.loading(`Uploading and processing ${selected.length} file(s)...`);
    try {
      const results = await api.uploadFiles(selected);
      toast.dismiss(pending);
      for (const r of results) {
        if (r.outcome === "ingested") toast.success(`${r.filename} ready`, { description: r.message ?? undefined });
        else if (r.outcome === "duplicate") toast.info(`${r.filename}: already uploaded`, { description: r.message ?? undefined });
        else toast.error(`${r.filename} ${r.outcome}`, { description: r.message ?? undefined });
      }
    } catch (err) {
      toast.dismiss(pending);
      toast.error("Upload failed", { description: err instanceof ApiError ? err.message : String(err) });
    } finally {
      setUploading(false);
      onChanged();
    }
  }

  async function remove(file: UploadedFile) {
    try {
      await api.deleteFile(file.id);
      toast.success(`Removed ${file.original_filename}`);
    } catch (err) {
      toast.error("Could not delete", { description: err instanceof ApiError ? err.message : String(err) });
    } finally {
      onChanged();
    }
  }

  const tables = files.filter((f) => f.kind === "csv");
  const docs = files.filter((f) => f.kind !== "csv");

  return (
    <section
      className={`flex min-h-0 flex-col rounded-lg border border-dashed p-2 transition-colors ${dragging ? "border-primary bg-primary/5" : "border-transparent"}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        void upload(e.dataTransfer.files);
      }}
      aria-label="Uploaded files"
    >
      <div className="flex items-center justify-between px-1 pb-1">
        <h2 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Files ({files.length})</h2>
      </div>
      <input
        ref={input}
        type="file"
        multiple
        accept={ACCEPT}
        className="hidden"
        onChange={(e) => {
          if (e.target.files) void upload(e.target.files);
          e.target.value = "";
        }}
      />
      <Button variant="outline" className="w-full gap-2" disabled={uploading} onClick={() => input.current?.click()}>
        {uploading ? <Loader2 className="animate-spin" /> : <FileUp />}
        {uploading ? "Processing..." : "Upload files"}
      </Button>
      <p className="px-1 pt-1 text-[11px] text-muted-foreground">CSV, PDF, DOCX, TXT, MD - or drag and drop here</p>

      <div className="mt-2 min-h-0 flex-1 overflow-y-auto">
        {files.length === 0 ? (
          <p className="px-1 py-2 text-sm text-muted-foreground">No files uploaded yet.</p>
        ) : (
          <>
            {tables.length > 0 && (
              <>
                <h3 className="px-1 pt-1 text-[11px] font-medium text-muted-foreground">Tables</h3>
                <ul>{tables.map((f) => <FileRow key={f.id} file={f} onDelete={remove} />)}</ul>
              </>
            )}
            {docs.length > 0 && (
              <>
                <h3 className="px-1 pt-2 text-[11px] font-medium text-muted-foreground">Documents</h3>
                <ul>{docs.map((f) => <FileRow key={f.id} file={f} onDelete={remove} />)}</ul>
              </>
            )}
          </>
        )}
      </div>
    </section>
  );
}
