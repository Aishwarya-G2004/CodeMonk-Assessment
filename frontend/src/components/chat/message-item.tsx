"use client";

import { Globe, Loader2, TriangleAlert, User, Zap } from "lucide-react";
import { useState } from "react";

import { ChartView } from "@/components/charts/chart-view";
import { AnswerMarkdown } from "@/components/chat/markdown";
import { CitationCard, citationDomId } from "@/components/citations/citation-card";
import type { ChatMessage } from "@/lib/types";

const ROUTE_LABEL: Record<string, string> = {
  sql: "Tables",
  documents: "Documents",
  hybrid: "Tables + documents",
  web: "Web",
  conversation: "Conversation history",
};

function time(iso: string) {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function UserMessage({ message }: { message: ChatMessage }) {
  return (
    <div className="flex justify-end gap-2">
      <div className="max-w-[85%] rounded-2xl rounded-tr-sm bg-primary px-3.5 py-2 text-sm text-primary-foreground">
        <p className="whitespace-pre-wrap">{message.content}</p>
        <p className="mt-1 flex items-center justify-end gap-1 text-[10px] opacity-75">
          {message.web_search_enabled && <Globe className="size-3" aria-label="web search on" />}
          {time(message.created_at)}
        </p>
      </div>
      <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-muted" aria-hidden>
        <User className="size-4" />
      </span>
    </div>
  );
}

export function AssistantMessage({ message }: { message: ChatMessage }) {
  const [focus, setFocus] = useState<{ id: string; n: number } | null>(null);
  const failed = message.status === "error";
  const usage = message.extra.llm_usage;

  function cite(id: string) {
    setFocus((f) => ({ id, n: (f?.n ?? 0) + 1 }));
    document.getElementById(citationDomId(message.id, id))?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  return (
    <div className="flex gap-2">
      <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary" aria-hidden>
        {failed ? <TriangleAlert className="size-4 text-destructive" /> : <Zap className="size-4" />}
      </span>
      <div className={`min-w-0 max-w-[92%] flex-1 rounded-2xl rounded-tl-sm border px-3.5 py-2.5 ${failed ? "border-destructive/40 bg-destructive/5" : "bg-card"}`}>
        <AnswerMarkdown content={message.content} onCite={cite} />
        {message.chart && <ChartView spec={message.chart} onCite={cite} />}

        {message.citations.length > 0 && (
          <div className="mt-3 border-t pt-2">
            <h4 className="mb-1.5 text-xs font-medium text-muted-foreground">Sources</h4>
            <ul className="space-y-1.5">
              {message.citations.map((c) => (
                <CitationCard
                  key={`${c.id}-${focus?.id === c.id ? focus.n : 0}`}
                  citation={c}
                  messageId={message.id}
                  highlighted={focus?.id === c.id}
                />
              ))}
            </ul>
          </div>
        )}

        <p className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[10px] text-muted-foreground">
          <span>{time(message.created_at)}</span>
          {message.route && <span>- answered from {ROUTE_LABEL[message.route] ?? message.route}</span>}
          <span>- web search {message.web_search_enabled ? "on" : "off"}</span>
          {message.extra.model && <span>- {String(message.extra.model)}</span>}
          {usage && usage.calls > 0 && (
            <span>- {(usage.prompt_tokens + usage.completion_tokens).toLocaleString()} tokens</span>
          )}
          {message.extra.elapsed_ms ? <span>- {(message.extra.elapsed_ms / 1000).toFixed(1)}s</span> : null}
        </p>
      </div>
    </div>
  );
}

export function PendingMessage({ stage }: { stage: string }) {
  return (
    <div className="flex gap-2" aria-live="polite">
      <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary" aria-hidden>
        <Zap className="size-4" />
      </span>
      <div className="flex items-center gap-2 rounded-2xl rounded-tl-sm border bg-card px-3.5 py-2.5 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" /> {stage}...
      </div>
    </div>
  );
}
