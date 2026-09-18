import { API_BASE_URL, apiClient } from "@/lib/api-client";
import type { ChatSession, Message, StreamEvent } from "./types";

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
  return apiClient.post("/upload", formData);
};

/** Records a thumbs up/down against the LangSmith trace that produced an answer. */
export const sendFeedback = (runId: string, helpful: boolean) =>
  apiClient.post("/feedback", { run_id: runId, helpful });

/** POSTs a question and yields parsed SSE events as they arrive. */
export async function* streamChat(body: {
  query: string;
  session_id: string;
  image: string | null;
}): AsyncGenerator<StreamEvent> {
  // fetch, not axios: axios can't expose a streaming response body in the browser
  const response = await fetch(`${API_BASE_URL}/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    throw new Error("Backend Error: Received unexpected status code.");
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
      if (data === "[DONE]") continue;
      let event: StreamEvent;
      try {
        event = JSON.parse(data);
      } catch (e) {
        console.error("Error parsing stream data", e, data);
        continue;
      }
      yield event;
    }
  }
}
