import { useEffect, useState } from "react";
import * as api from "../api";
import type { ChatSession, Message } from "../types";

/**
 * Owns chat sessions, the active conversation and the streaming lifecycle.
 * `onNavigate` fires whenever the user switches to another conversation (e.g. to close a mobile drawer).
 */
export function useChat({ onNavigate }: { onNavigate?: () => void } = {}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);

  useEffect(() => {
    api.listSessions()
      .then(setSessions)
      .catch((err) => console.error("Failed to fetch sessions", err));
  }, []);

  const updateLastMessage = (update: (msg: Message) => Message) =>
    setMessages((prev) => [...prev.slice(0, -1), update(prev[prev.length - 1])]);

  const loadSession = async (sessionId: string) => {
    try {
      setIsLoading(true);
      setMessages(await api.getSessionMessages(sessionId));
      setActiveSessionId(sessionId);
      onNavigate?.();
    } catch (err) {
      console.error("Failed to load session", err);
    } finally {
      setIsLoading(false);
    }
  };

  const startNewChat = () => {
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
      console.error("Failed to delete session", err);
    }
  };

  const sendMessage = async (text: string, image: string | null) => {
    setMessages((prev) => [...prev, { role: "user", content: text, image: image ?? undefined }]);
    setIsLoading(true);

    try {
      let sessionId = activeSessionId;
      if (!sessionId) {
        const title = text.slice(0, 30) + (text.length > 30 ? "..." : "");
        const session = await api.createSession(title);
        sessionId = session.id;
        setActiveSessionId(sessionId);
        setSessions((prev) => [session, ...prev]);
      }

      setIsStreaming(true);
      let firstChunkReceived = false;

      for await (const { content, citations, run_id, error } of api.streamChat({ query: text, session_id: sessionId, image })) {
        if (error) {
          // The backend failed after the stream opened; surface it instead of stopping silently
          setMessages((prev) => [...prev, { role: "assistant", content: `⚠️ ${error}` }]);
          break;
        }
        if (content) {
          if (!firstChunkReceived) {
            firstChunkReceived = true;
            setIsLoading(false);
            setMessages((prev) => [...prev, { role: "assistant", content }]);
          } else {
            updateLastMessage((msg) => ({ ...msg, content: msg.content + content }));
          }
        } else if (citations) {
          updateLastMessage((msg) => ({ ...msg, citations, run_id }));
        }
      }
    } catch (error) {
      console.error(error);
      setMessages((prev) => [...prev, { role: "assistant", content: "Failed to connect to the backend server. Is FastAPI running?" }]);
    } finally {
      // Also covers a stream that ends without any tokens, which used to leave the spinner stuck
      setIsLoading(false);
      setIsStreaming(false);
    }
  };

  return {
    messages,
    sessions,
    activeSessionId,
    isLoading,
    isStreaming,
    loadSession,
    startNewChat,
    removeSession,
    sendMessage,
  };
}
