"use client";

import { Download, Globe, SendHorizontal } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { AssistantMessage, PendingMessage, UserMessage } from "@/components/chat/message-item";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import type { ChatDetail, ChatMessage } from "@/lib/types";

const EXAMPLES = [
  "Which store had the highest revenue in 2025, and who manages it?",
  "What is the return window for Gold members?",
  "Show a bar chart of total revenue by product category for 2025.",
];

interface Props {
  chat: ChatDetail | null;
  hasFiles: boolean;
  onEnsureChat: () => Promise<string>;
  onMessagesChanged: (chatId: string) => void;
}

export function ChatView({ chat, hasFiles, onEnsureChat, onMessagesChanged }: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>(chat?.messages ?? []);
  const [draft, setDraft] = useState("");
  const [webSearch, setWebSearch] = useState(false);
  const [stage, setStage] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => setMessages(chat?.messages ?? []), [chat]);
  useEffect(() => bottom.current?.scrollIntoView({ behavior: "smooth" }), [messages, stage]);

  async function send(text: string) {
    const content = text.trim();
    if (!content || stage) return;
    setDraft("");
    setStage("Sending");
    let chatId: string | null = null;
    try {
      chatId = await onEnsureChat();
      const optimistic: ChatMessage = {
        id: `local-${crypto.randomUUID()}`, role: "user", content, status: "complete", created_at: new Date().toISOString(),
        web_search_enabled: webSearch, route: null, citations: [], chart: null, extra: {},
      };
      setMessages((m) => [...m, optimistic]);
      await api.sendMessage(chatId, content, webSearch, (s) => setStage(s.message));
      onMessagesChanged(chatId); // reload from the server: both stored messages with real ids
    } catch (err) {
      toast.error("Could not get an answer", { description: err instanceof ApiError ? err.message : String(err) });
      setDraft(content);
      if (chatId) onMessagesChanged(chatId);
    } finally {
      setStage(null);
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {chat && messages.length > 0 && (
        <div className="flex items-center justify-between gap-2 border-b px-4 py-2">
          <h2 className="truncate text-sm font-medium">{chat.title}</h2>
          <Button
            variant="outline"
            size="sm"
            className="gap-1.5"
            render={<a href={api.exportUrl(chat.id)} download />}
            disabled={!!stage}
          >
            <Download /> Export PDF
          </Button>
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-3xl flex-col gap-4 px-4 py-6">
          {messages.length === 0 && !stage && (
            <div className="mt-10 text-center">
              <h2 className="text-lg font-semibold">Ask about your data</h2>
              <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">
                {hasFiles
                  ? "Ask about the uploaded tables and documents. Every answer cites the file, date and section, or the tables and SQL it came from."
                  : "Start by uploading CSV tables and PDF, DOCX, TXT or Markdown documents in the sidebar."}
              </p>
              {hasFiles && (
                <div className="mt-5 flex flex-col items-center gap-2">
                  {EXAMPLES.map((q) => (
                    <button
                      key={q}
                      type="button"
                      onClick={() => void send(q)}
                      className="rounded-full border px-3 py-1.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
          {messages.map((m) =>
            m.role === "user" ? <UserMessage key={m.id} message={m} /> : <AssistantMessage key={m.id} message={m} />,
          )}
          {stage && <PendingMessage stage={stage} />}
          <div ref={bottom} />
        </div>
      </div>

      <form
        className="border-t bg-background px-4 py-3"
        onSubmit={(e) => {
          e.preventDefault();
          void send(draft);
        }}
      >
        <div className="mx-auto flex max-w-3xl flex-col gap-2">
          <Textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void send(draft);
              }
            }}
            placeholder="Ask a question... (Enter to send, Shift+Enter for a new line)"
            rows={2}
            className="max-h-40 resize-none"
            aria-label="Message"
          />
          <div className="flex items-center justify-between">
            <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
              <Switch checked={webSearch} onCheckedChange={(v) => setWebSearch(v)} aria-label="Web search" />
              <Globe className="size-3.5" /> Web search {webSearch ? "on" : "off"}
            </label>
            <Button type="submit" size="sm" className="gap-1.5" disabled={!draft.trim() || !!stage}>
              <SendHorizontal /> Send
            </Button>
          </div>
        </div>
      </form>
    </div>
  );
}
