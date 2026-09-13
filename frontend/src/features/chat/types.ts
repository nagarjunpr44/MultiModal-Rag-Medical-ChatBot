export interface Citation {
  source: string;
  page: number;
}

export interface Message {
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  image?: string;
}

export interface ChatSession {
  id: string;
  title: string;
  created_at: string;
}

/** One SSE event from POST /chat/stream: tokens arrive as `content`, then a single `citations` event. */
export interface StreamEvent {
  content?: string;
  citations?: Citation[];
}
