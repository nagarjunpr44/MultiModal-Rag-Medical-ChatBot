export interface Citation {
  source: string;
  page: number;
  /** Figure filename served from /figures, present when the cited source is a figure. */
  image?: string;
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

/** One SSE event from POST /chat/stream: tokens arrive as `content`, then a single `citations` event.
 *  A failure mid-answer arrives as `error` (the response is already a 200 by then). */
export interface StreamEvent {
  content?: string;
  citations?: Citation[];
  error?: string;
}
