import { useEffect, useRef } from "react";
import type { Message } from "../types";
import { MessageBubble } from "./message-bubble";

export function MessageList({ messages, isLoading }: { messages: Message[]; isLoading: boolean }) {
  const endOfMessagesRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endOfMessagesRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isLoading]);

  if (messages.length === 0) {
    return (
      /* Centered AI Title for empty state */
      <div className="flex-1 w-full flex flex-col items-center justify-center">
        <div className="text-center mt-8 animate-in fade-in duration-700 max-w-lg px-8">
          <div className="w-full border-b-2 border-clinical-ink dark:border-white/20 pb-6 mb-6">
            <h1 className="text-6xl font-serif text-clinical-ink dark:text-white tracking-tight mb-4">
              Clinical Intake
            </h1>
            <p className="text-base text-clinical-ink/60 dark:text-zinc-400 font-medium">
              Secure AI Diagnostic Assistant
            </p>
          </div>
        </div>
      </div>
    );
  }

  return (
    /* Chat Log Area */
    <div className="flex-1 w-full max-w-4xl mx-auto overflow-y-auto px-4 py-8 flex flex-col gap-6" style={{ scrollbarWidth: 'thin' }}>
      {messages.map((msg, idx) => (
        <MessageBubble key={idx} message={msg} />
      ))}
      {isLoading && <TypingIndicator />}
      <div ref={endOfMessagesRef} className="h-12 w-full" />
    </div>
  );
}

function TypingIndicator() {
  return (
    <div className="flex w-full justify-start">
      <div className="flex gap-4 max-w-[85%] flex-row animate-in fade-in slide-in-from-bottom-2 duration-300">
        <div className="w-10 h-10 shrink-0">
          <img src="/doctor_icon.png" alt="Doctor" className="w-full h-full rounded-full object-cover shadow-sm border border-clinical-rule dark:border-white/10" />
        </div>
        <div className="p-4 rounded-2xl bg-white border border-clinical-rule text-clinical-ink dark:bg-[#18181b] dark:border-white/10 dark:text-zinc-300 rounded-tl-sm flex items-center h-[52px] shadow-sm dark:shadow-md">
          <div className="flex items-center gap-3 font-medium">
            <span className="text-xs uppercase tracking-widest text-clinical-ink/50 dark:text-zinc-500">Diagnosing...</span>
            {/* CSS EKG/Scanning Waveform imitation */}
            <div className="flex items-center gap-1">
              <div className="w-1 h-3 bg-clinical-scrub dark:bg-emerald-400 animate-pulse delay-75"></div>
              <div className="w-1 h-6 bg-clinical-scrub dark:bg-emerald-400 animate-pulse delay-150"></div>
              <div className="w-1 h-2 bg-clinical-scrub dark:bg-emerald-400 animate-pulse delay-300"></div>
              <div className="w-1 h-4 bg-clinical-scrub dark:bg-emerald-400 animate-pulse delay-75"></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
