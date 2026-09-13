import { useState } from "react";
import { useChat } from "../hooks/use-chat";
import { ChatComposer } from "./chat-composer";
import { ChatHeader } from "./chat-header";
import { MessageList } from "./message-list";
import { SessionSidebar } from "./session-sidebar";

export function ChatPage() {
  const [isSidebarOpen, setIsSidebarOpen] = useState(true);

  const chat = useChat({
    onNavigate: () => {
      if (window.innerWidth < 768) {
        setIsSidebarOpen(false);
      }
    },
  });

  return (
    <div className="flex flex-col h-screen w-full bg-clinical-paper dark:bg-[#09090b] text-clinical-ink dark:text-zinc-300 overflow-hidden font-sans transition-colors duration-300">
      {/* Persistent Top Navbar */}
      <ChatHeader onToggleSidebar={() => setIsSidebarOpen(!isSidebarOpen)} />

      {/* Split-Pane Body */}
      <div className="flex-1 flex overflow-hidden relative">
        <SessionSidebar
          isOpen={isSidebarOpen}
          onClose={() => setIsSidebarOpen(false)}
          sessions={chat.sessions}
          activeSessionId={chat.activeSessionId}
          onNewChat={chat.startNewChat}
          onSelect={chat.loadSession}
          onDelete={chat.removeSession}
        />

        {/* Main Content Area */}
        <div className="flex-1 flex flex-col relative min-w-0 bg-white dark:bg-[#0c0c0e]">
          <MessageList messages={chat.messages} isLoading={chat.isLoading} />
          <ChatComposer onSend={chat.sendMessage} busy={chat.isLoading || chat.isStreaming} />
        </div>
      </div>
    </div>
  );
}
