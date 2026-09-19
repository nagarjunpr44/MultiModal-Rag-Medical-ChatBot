import axios from "axios";
import { API_BASE_URL, apiClient } from "@/lib/api-client";
import type { AppConfig, ChatSession, IndexedDocument, Message, StreamEvent } from "./types";

/** An HTTP failure with the status kept, so the UI can say what actually happened. */
export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** Turns any failure into one sentence a user can act on. Never shows a stack trace fragment. */
export function describeError(err: unknown): string {
  if (axios.isAxiosError(err)) {
    if (!err.response) return "Couldn't reach the server. Check that the API is running.";
    err = new ApiError(err.response.status, err.response.data?.detail ?? "");
  }
  if (err instanceof ApiError) {
    switch (err.status) {
      case 429: return "You're asking faster than the answer budget allows. Wait a minute and try again.";
      case 413: return "That question is too long. Keep it under 2,000 characters.";
      case 503: return "The service isn't ready yet. Try again in a moment.";
      default: return err.message || `The server returned an error (${err.status}).`;
    }
  }
  if (err instanceof TypeError) return "Couldn't reach the server. Check that the API is running.";
  return "Something went wrong. Please try again.";
}

export const getConfig = () => apiClient.get<AppConfig>("/config").then((res) => res.data);

export const listDocuments = () =>
  apiClient.get<IndexedDocument[]>("/documents").then((res) => res.data);

export const listSessions = () =>
  apiClient.get<ChatSession[]>("/sessions").then((res) => res.data);

export const createSession = (title: string) =>
  apiClient.post<ChatSession>("/sessions", { title }).then((res) => res.data);

export const deleteSession = (sessionId: string) =>
  apiClient.delete(`/sessions/${sessionId}`);

export const getSessionMessages = (sessionId: string) =>
  apiClient.get<Message[]>(`/sessions/${sessionId}/messages`).then((res) => res.data);

export const uploadDocument = (file: File) => {
  const formData = new FormData();
  formData.append("file", file);
  return apiClient.post<{ status: string; chunks?: number; pages?: number }>("/upload", formData).then((res) => res.data);
};

/** Records a thumbs up/down against the LangSmith trace that produced an answer. */
export const sendFeedback = (runId: string, helpful: boolean) =>
  apiClient.post("/feedback", { run_id: runId, helpful });

/** POSTs a question and yields parsed SSE events as they arrive. Abort the signal to stop reading. */
export async function* streamChat(
  body: { query: string; session_id: string; image: string | null },
  signal?: AbortSignal,
): AsyncGenerator<StreamEvent> {
  // fetch, not axios: axios can't expose a streaming response body in the browser
  const response = await fetch(`${API_BASE_URL}/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.ok) {
    let detail = "";
    try {
      detail = (await response.json()).detail ?? "";
    } catch {
      /* not JSON; the status is enough */
    }
    throw new ApiError(response.status, typeof detail === "string" ? detail : "");
  }

  const reader = response.body?.getReader();
  if (!reader) return;

  const decoder = new TextDecoder();
  let buffer = "";
  let done = false;
  while (!done) {
    const { value, done: doneReading } = await reader.read();
    done = doneReading;
    if (value) {
      buffer += decoder.decode(value, { stream: true });
    }

    const lines = buffer.split("\n");
    buffer = lines.pop() || ""; // keep incomplete line

    for (const line of lines) {
      const trimmedLine = line.trim();
      if (!trimmedLine.startsWith("data:")) continue;
      const data = trimmedLine.slice(5).trim();
      try {
        yield JSON.parse(data) as StreamEvent;
      } catch (e) {
        console.error("Error parsing stream data", e, data);
      }
    }
  }
}
