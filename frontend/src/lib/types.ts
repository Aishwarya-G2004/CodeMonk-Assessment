/** Types mirroring the FastAPI responses. */

export interface HealthReady {
  status: "ok" | "degraded";
  database: { connected: boolean; pgvector: boolean; error?: string };
  llm_configured: boolean;
  llm_providers: string[];
  web_search_provider: string;
}

/** Backend error envelope: {"error": {code, message, details}}. */
export interface ApiErrorBody {
  error: { code: string; message: string; details?: Record<string, unknown> };
}

// ---------------------------------------------------------------- files

export interface ColumnInfo {
  name: string;
  original_name: string;
  type: string;
  sql_type: string;
  nullable: boolean;
  unique: boolean;
}

export interface TableInfo {
  name: string;
  row_count: number;
  primary_key: string | null;
  columns: ColumnInfo[];
  relationships: { column: string; references_table: string; references_column: string; match_ratio: number }[];
}

export interface DocumentInfo {
  title: string;
  family_key: string;
  document_date: string | null;
  date_label: string | null;
  date_source: string | null;
  version_label: string | null;
  supersedes: string | null;
  page_count: number | null;
  chunk_count: number;
  sections: string[];
}

export type FileKind = "csv" | "pdf" | "docx" | "txt" | "md";
export type FileStatus = "pending" | "processing" | "ready" | "failed";

export interface UploadedFile {
  id: string;
  original_filename: string;
  kind: FileKind;
  size_bytes: number;
  status: FileStatus;
  error: string | null;
  created_at: string;
  processed_at: string | null;
  table: TableInfo | null;
  document: DocumentInfo | null;
}

export interface UploadItemResult {
  filename: string;
  outcome: "ingested" | "duplicate" | "failed" | "rejected";
  message: string | null;
  replaced_tables: string[];
  file: UploadedFile | null;
}

// ---------------------------------------------------------------- citations

export interface TableCitation {
  id: string;
  type: "table";
  tables: string[];
  sql: string | null;
  explanation: string;
  assumptions: string[];
  columns: string[];
  rows: (string | number | boolean | null)[][];
  row_count: number;
  truncated: boolean;
  business_rules: { filename: string; section: string | null; page: number | null; document_date: string | null; text: string }[];
}

export interface DocumentCitation {
  id: string;
  type: "document";
  file_id: string;
  filename: string;
  title: string;
  document_date: string | null;
  date_label: string | null;
  version_label: string | null;
  section: string | null;
  page: number | null;
  quote: string;
  version_status: "latest" | "superseded" | "not_yet_effective" | "undated" | "only_version";
  latest_filename: string | null;
  latest_date: string | null;
}

export interface WebCitation {
  id: string;
  type: "web";
  title: string;
  url: string;
  snippet: string;
}

export type Citation = TableCitation | DocumentCitation | WebCitation;

// ---------------------------------------------------------------- charts and chats

export interface ChartSpec {
  type: "bar" | "line" | "pie";
  title: string;
  x_key: string;
  x_label: string;
  series: { key: string; label: string }[];
  y_label: string;
  data: Record<string, string | number>[];
  citation_id: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: "complete" | "error";
  created_at: string;
  web_search_enabled: boolean;
  route: string | null;
  citations: Citation[];
  chart: ChartSpec | null;
  extra: {
    standalone_question?: string;
    outcome?: string;
    warnings?: string[];
    model?: string;
    llm_usage?: { calls: number; prompt_tokens: number; completion_tokens: number; models: string[] };
    elapsed_ms?: number;
    [key: string]: unknown;
  };
}

export interface ChatSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ChatDetail {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  messages: ChatMessage[];
}

export interface StreamStage {
  stage: string;
  message: string;
}
