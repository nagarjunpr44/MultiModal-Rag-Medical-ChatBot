import { useEffect, useRef, useState } from "react";
import * as api from "../api";
import type { ChatSession, Message } from "../types";

export type ChatStatus = "idle" | "thinking" | "streaming";

/** A title from the first question: whole words, capped, so the sidebar stays scannable. */
function titleFrom(text: string): string {
  const clean = text.replace(/\s+/g, " ").trim();
  if (clean.length <= 56) return clean;
  return clean.slice(0, 56).replace(/\s+\S*$/, "") + "…";
}

/**
 * Owns chat sessions, the active conversation and the streaming lifecycle.
 * `onNavigate` fires whenever the user switches to another conversation (e.g. to close a mobile drawer).
 */
export function useChat({ onNavigate }: { onNavigate?: () => void } = {}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [status, setStatus] = useState<ChatStatus>("idle");
  const [loadError, setLoadError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    api.listSessions()
      .then(setSessions)
      .catch((err) => setLoadError(api.describeError(err)));
  }, []);

  const updateLastMessage = (update: (msg: Message) => Message) =>
    setMessages((prev) => [...prev.slice(0, -1), update(prev[prev.length - 1])]);

  const loadSession = async (sessionId: string) => {
    if (sessionId === activeSessionId) {
      onNavigate?.();
      return;
    }
    abortRef.current?.abort();
    try {
      setMessages(await api.getSessionMessages(sessionId));
      setActiveSessionId(sessionId);
      setLoadError(null);
      onNavigate?.();
    } catch (err) {
      setLoadError(api.describeError(err));
    }
  };

  const startNewChat = () => {
    abortRef.current?.abort();
    setActiveSessionId(null);
    setMessages([]);
    onNavigate?.();
  };

  const removeSession = async (sessionId: string) => {
    try {
      await api.deleteSession(sessionId);
      setSessions((prev) => prev.filter((s) => s.id !== sessionId));
      if (activeSessionId === sessionId) {
        startNewChat();
      }
    } catch (err) {
      setLoadError(api.describeError(err));
    }
  };

  const sendMessage = async (text: string, image: string | null) => {
    if (status !== "idle") return;
    setMessages((prev) => [...prev, { role: "user", content: text, image: image ?? undefined }]);
    setStatus("thinking");
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      let sessionId = activeSessionId;
      if (!sessionId) {
        const session = await api.createSession(titleFrom(text));
        sessionId = session.id;
        setActiveSessionId(sessionId);
        setSessions((prev) => [session, ...prev]);
      }

      let started = false;
      for await (const { content, citations, run_id, error } of api.streamChat(
        { query: text, session_id: sessionId, image },
        controller.signal,
      )) {
        if (error) {
          // The backend failed after the stream opened; surface it instead of stopping silently
          setMessages((prev) => [...prev, { role: "assistant", content: "", error }]);
          break;
        }
        if (content) {
          if (!started) {
            started = true;
            setStatus("streaming");
            setMessages((prev) => [...prev, { role: "assistant", content }]);
          } else {
            updateLastMessage((msg) => ({ ...msg, content: msg.content + content }));
          }
        } else if (citations) {
          updateLastMessage((msg) => ({ ...msg, citations, run_id }));
        }
      }
    } catch (err) {
      if (!(err instanceof DOMException && err.name === "AbortError")) {
        setMessages((prev) => [...prev, { role: "assistant", content: "", error: api.describeError(err) }]);
      }
      // An abort keeps whatever arrived; the server finishes the answer and saves it for the reload
    } finally {
      abortRef.current = null;
      setStatus("idle");
    }
  };

  /** Stops reading the current answer. The partial text stays on screen. */
  const stop = () => abortRef.current?.abort();

  /** Re-sends the question behind a failed turn, dropping the failed pair from the thread first. */
  const retry = () => {
    const failed = messages[messages.length - 1];
    const question = messages[messages.length - 2];
    if (!failed?.error || question?.role !== "user") return;
    setMessages((prev) => prev.slice(0, -2));
    void sendMessage(question.content, question.image ?? null);
  };

  return {
    messages,
    sessions,
    activeSessionId,
    status,
    loadError,
    loadSession,
    startNewChat,
    removeSession,
    sendMessage,
    stop,
    retry,
  };
}
