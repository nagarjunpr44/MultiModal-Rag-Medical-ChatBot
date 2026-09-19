export interface Citation {
  source: string;
  page: number;
  /** Figure filename served from /figures, present when the cited source is a figure. */
  image?: string;
}

export interface Message {
  id?: string;
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  /** A data URL on a fresh turn, a stored filename on one loaded from history. */
  image?: string;
  /** LangSmith trace id, used to attach feedback to this exact answer. */
  run_id?: string;
  /** Set when the turn failed; the content is then empty and the UI offers a retry. */
  error?: string;
}

export interface ChatSession {
  id: string;
  title: string;
  created_at: string;
}

/** One SSE event from POST /chat/stream: tokens arrive as `content`, then a single `citations` event.
 *  A failure mid-answer arrives as `error` (the response is already a 200 by then). */
export interface StreamEvent {
  content?: string;
  citations?: Citation[];
  run_id?: string;
  error?: string;
}

export interface AppConfig {
  uploads_enabled: boolean;
  feedback_enabled: boolean;
}

export interface IndexedDocument {
  document_key: string;
  filename: string;
  page_count: number | null;
  chunk_count: number | null;
}
