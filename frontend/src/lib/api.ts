/** Typed client for the FastAPI backend. */

import { API_BASE_URL } from "@/lib/config";
import type {
  ApiErrorBody,
  ChatDetail,
  ChatMessage,
  ChatSummary,
  HealthReady,
  StreamStage,
  UploadedFile,
  UploadItemResult,
} from "@/lib/types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const DEFAULT_TIMEOUT_MS = 30_000;

export interface ApiFetchOptions extends RequestInit {
  timeoutMs?: number;
  /** Non-2xx statuses whose body should be returned instead of thrown (e.g. 503 from /health/ready). */
  allowStatus?: number[];
}

async function errorFrom(res: Response): Promise<ApiError> {
  const body = (await res.json().catch(() => null)) as ApiErrorBody | null;
  const err = body?.error;
  return new ApiError(err?.message ?? `Request failed (${res.status})`, res.status, err?.code ?? "http_error", err?.details);
}

export async function apiFetch<T>(path: string, init: ApiFetchOptions = {}): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, allowStatus = [], ...rest } = init;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { ...rest, signal: rest.signal ?? controller.signal });
  } catch (err) {
    const aborted = err instanceof DOMException && err.name === "AbortError";
    throw new ApiError(
      aborted ? "The server took too long to respond." : "Cannot reach the backend. Is it running?",
      0,
      aborted ? "timeout" : "network_error",
    );
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok && !allowStatus.includes(res.status)) throw await errorFrom(res);
  return (res.status === 204 ? null : await res.json().catch(() => null)) as T;
}

const json = (body: unknown): RequestInit => ({
  body: JSON.stringify(body),
  headers: { "Content-Type": "application/json" },
});

/** Read a server-sent-events stream from a POST response. */
async function* readSse(res: Response): AsyncGenerator<{ event: string; data: unknown }> {
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data.push(line.slice(6));
      }
      if (data.length) yield { event, data: JSON.parse(data.join("\n")) };
    }
  }
}

export const api = {
  healthReady: () => apiFetch<HealthReady>("/health/ready", { timeoutMs: 8_000, allowStatus: [503] }),

  // files
  listFiles: () => apiFetch<UploadedFile[]>("/files"),
  uploadFiles: async (files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    const res = await apiFetch<{ results: UploadItemResult[] }>("/files", {
      method: "POST",
      body: form,
      timeoutMs: 10 * 60_000, // embedding many documents can take a while on CPU
    });
    return res.results;
  },
  deleteFile: (id: string) => apiFetch<null>(`/files/${id}`, { method: "DELETE" }),
  fileDownloadUrl: (id: string) => `${API_BASE_URL}/files/${id}/download`,

  // chats
  listChats: () => apiFetch<ChatSummary[]>("/chats"),
  createChat: () => apiFetch<ChatDetail>("/chats", { method: "POST", ...json({}) }),
  getChat: (id: string) => apiFetch<ChatDetail>(`/chats/${id}`),
  renameChat: (id: string, title: string) => apiFetch<ChatDetail>(`/chats/${id}`, { method: "PATCH", ...json({ title }) }),
  deleteChat: (id: string) => apiFetch<null>(`/chats/${id}`, { method: "DELETE" }),
  exportUrl: (id: string) => `${API_BASE_URL}/chats/${id}/export.pdf`,

  /** Send a message and receive progress stages, then the assistant message. */
  async sendMessage(
    chatId: string,
    content: string,
    webSearch: boolean,
    onStage: (stage: StreamStage) => void,
    signal?: AbortSignal,
  ): Promise<ChatMessage> {
    let res: Response;
    try {
      res = await fetch(`${API_BASE_URL}/chats/${chatId}/messages/stream`, {
        method: "POST",
        ...json({ content, web_search: webSearch }),
        signal,
      });
    } catch {
      throw new ApiError("Cannot reach the backend. Is it running?", 0, "network_error");
    }
    if (!res.ok || !res.body) throw await errorFrom(res);
    for await (const { event, data } of readSse(res)) {
      if (event === "stage") onStage(data as StreamStage);
      else if (event === "message") return data as ChatMessage;
      else if (event === "error") throw new ApiError((data as { message: string }).message, 500, "stream_error");
    }
    throw new ApiError("The answer stream ended unexpectedly.", 0, "stream_closed");
  },
};
