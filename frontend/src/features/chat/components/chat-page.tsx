import { useEffect, useState } from "react";
import * as api from "../api";
import { useChat } from "../hooks/use-chat";
import type { AppConfig, IndexedDocument } from "../types";
import { ChatComposer } from "./chat-composer";
import { ChatHeader } from "./chat-header";
import { MessageList } from "./message-list";
import { SessionSidebar } from "./session-sidebar";

const MOBILE = 768;

export function ChatPage() {
  const [isSidebarOpen, setIsSidebarOpen] = useState(() => window.innerWidth >= MOBILE);
  const [config, setConfig] = useState<AppConfig>({ uploads_enabled: false, feedback_enabled: false });
  const [documents, setDocuments] = useState<IndexedDocument[]>([]);

  const chat = useChat({
    onNavigate: () => {
      if (window.innerWidth < MOBILE) setIsSidebarOpen(false);
    },
  });

  useEffect(() => {
    // Both are optional decoration: the chat works without them, so a failure is simply ignored
    api.getConfig().then(setConfig).catch(() => {});
    api.listDocuments().then(setDocuments).catch(() => {});
  }, []);

  const activeSession = chat.sessions.find((s) => s.id === chat.activeSessionId);

  return (
    <div className="flex h-[100dvh] w-full overflow-hidden bg-bg text-ink">
      <SessionSidebar
        isOpen={isSidebarOpen}
        onClose={() => setIsSidebarOpen(false)}
        sessions={chat.sessions}
        activeSessionId={chat.activeSessionId}
        documents={documents}
        onNewChat={chat.startNewChat}
        onSelect={chat.loadSession}
        onDelete={chat.removeSession}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <ChatHeader
          title={activeSession?.title ?? "New conversation"}
          sidebarOpen={isSidebarOpen}
          onToggleSidebar={() => setIsSidebarOpen((open) => !open)}
        />
        <MessageList
          messages={chat.messages}
          status={chat.status}
          notice={chat.loadError}
          feedbackEnabled={config.feedback_enabled}
          onSuggest={(question) => chat.sendMessage(question, null)}
          onRetry={chat.retry}
        />
        <ChatComposer
          onSend={chat.sendMessage}
          onStop={chat.stop}
          status={chat.status}
          uploadsEnabled={config.uploads_enabled}
        />
      </div>
    </div>
  );
}
