"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

const MARKER = /\[([TEW]\d+)\]/g;

/** Markdown answer with [T1]/[E2]/[W1] markers rendered as clickable citation chips. */
export function AnswerMarkdown({ content, onCite }: { content: string; onCite?: (id: string) => void }) {
  const linked = content.replace(MARKER, "[$1](#cite:$1)");
  return (
    <div className="answer-markdown text-sm leading-relaxed">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a({ href, children }) {
            if (href?.startsWith("#cite:")) {
              const id = href.slice(6);
              return (
                <button
                  type="button"
                  onClick={() => onCite?.(id)}
                  className="mx-0.5 inline-flex h-4 items-center rounded bg-primary/10 px-1 align-text-top font-mono text-[10px] font-medium text-primary hover:bg-primary/20"
                  aria-label={`Show source ${id}`}
                >
                  {id}
                </button>
              );
            }
            return (
              <a href={href} target="_blank" rel="noreferrer" className="text-primary underline">
                {children}
              </a>
            );
          },
          table({ children }) {
            return (
              <div className="my-2 overflow-x-auto rounded-md border">
                <table className="w-full text-xs">{children}</table>
              </div>
            );
          },
          th({ children }) {
            return <th className="bg-muted px-2 py-1 text-left font-medium">{children}</th>;
          },
          td({ children }) {
            return <td className="border-t px-2 py-1">{children}</td>;
          },
          code({ children, className }) {
            return className ? (
              <code className={`block overflow-x-auto rounded-md bg-muted p-2 text-xs ${className}`}>{children}</code>
            ) : (
              <code className="rounded bg-muted px-1 py-0.5 text-xs">{children}</code>
            );
          },
          ul({ children }) {
            return <ul className="my-1.5 list-disc space-y-0.5 pl-5">{children}</ul>;
          },
          ol({ children }) {
            return <ol className="my-1.5 list-decimal space-y-0.5 pl-5">{children}</ol>;
          },
          p({ children }) {
            return <p className="my-1.5 first:mt-0 last:mb-0">{children}</p>;
          },
        }}
      >
        {linked}
      </ReactMarkdown>
    </div>
  );
}
