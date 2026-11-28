"use client";

import { PanelLeft, Zap } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { ChatList } from "@/components/chat/chat-list";
import { ChatView } from "@/components/chat/chat-view";
import { FilePanel } from "@/components/files/file-panel";
import { BackendStatus } from "@/components/layout/backend-status";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { api, ApiError } from "@/lib/api";
import type { ChatDetail, ChatSummary, UploadedFile } from "@/lib/types";

const ACTIVE_KEY = "voltkart.activeChat";

function reportError(title: string, err: unknown) {
  toast.error(title, { description: err instanceof ApiError ? err.message : String(err) });
}

export function AppShell() {
  const [files, setFiles] = useState<UploadedFile[]>([]);
  const [chats, setChats] = useState<ChatSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [active, setActive] = useState<ChatDetail | null>(null);
  const [mobileOpen, setMobileOpen] = useState(false);

  const loadFiles = useCallback(async () => {
    try {
      setFiles(await api.listFiles());
    } catch (err) {
      reportError("Could not load files", err);
    }
  }, []);

  const loadChats = useCallback(async () => {
    try {
      setChats(await api.listChats());
    } catch (err) {
      reportError("Could not load chats", err);
    }
  }, []);

  const loadActive = useCallback(async (id: string | null) => {
    if (!id) return setActive(null);
    try {
      setActive(await api.getChat(id));
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setActiveId(null);
        setActive(null);
      } else reportError("Could not load the chat", err);
    }
  }, []);

  useEffect(() => {
    void loadFiles();
    void loadChats();
    try {
      setActiveId(localStorage.getItem(ACTIVE_KEY));
    } catch {
      /* storage unavailable: start without a selected chat */
    }
  }, [loadFiles, loadChats]);

  useEffect(() => {
    void loadActive(activeId);
    try {
      if (activeId) localStorage.setItem(ACTIVE_KEY, activeId);
      else localStorage.removeItem(ACTIVE_KEY);
    } catch {
      /* ignore */
    }
  }, [activeId, loadActive]);

  async function newChat(): Promise<string> {
    const chat = await api.createChat();
    setChats((c) => [{ ...chat, message_count: 0 }, ...c]);
    setActiveId(chat.id);
    setActive(chat);
    setMobileOpen(false);
    return chat.id;
  }

  const sidebar = (
    <div className="flex h-full min-h-0 flex-col gap-3 p-3">
      <div className="flex min-h-0 flex-1 flex-col">
        <ChatList
          chats={chats}
          activeId={activeId}
          onSelect={(id) => {
            setActiveId(id);
            setMobileOpen(false);
          }}
          onNew={() => void newChat().catch((e) => reportError("Could not create a chat", e))}
          onRename={async (id, title) => {
            try {
              await api.renameChat(id, title);
              await loadChats();
              if (id === activeId) await loadActive(id);
            } catch (e) {
              reportError("Could not rename", e);
            }
          }}
          onDelete={async (id) => {
            try {
              await api.deleteChat(id);
              if (id === activeId) setActiveId(null);
              await loadChats();
            } catch (e) {
              reportError("Could not delete", e);
            }
          }}
        />
      </div>
      <Separator />
      <div className="flex max-h-[45%] min-h-0 flex-col">
        <FilePanel files={files} onChanged={() => void loadFiles()} />
      </div>
    </div>
  );

  return (
    <div className="flex h-full min-h-0">
      <aside className="sidebar-surface hidden w-72 shrink-0 bg-sidebar md:block">{sidebar}</aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border/60 bg-background/95 px-4 backdrop-blur-sm">
          <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
            <SheetTrigger render={<Button variant="ghost" size="icon" className="md:hidden" aria-label="Open sidebar" />}>
              <PanelLeft />
            </SheetTrigger>
            <SheetContent side="left" className="sidebar-surface w-72 bg-sidebar p-0">
              <SheetTitle className="sr-only">Chats and files</SheetTitle>
              {sidebar}
            </SheetContent>
          </Sheet>
          <div className="flex items-center gap-2">
            <div className="flex size-7 items-center justify-center rounded-md bg-primary">
              <Zap className="size-4 text-primary-foreground" aria-hidden />
            </div>
            <h1 className="truncate font-semibold tracking-tight">VoltKart Assistant</h1>
          </div>
          <div className="ml-auto">
            <BackendStatus />
          </div>
        </header>

        <ChatView
          chat={active}
          hasFiles={files.some((f) => f.status === "ready")}
          onEnsureChat={async () => activeId ?? (await newChat())}
          onMessagesChanged={(chatId) => {
            void loadActive(chatId);
            void loadChats();
          }}
        />
      </div>
    </div>
  );
}
