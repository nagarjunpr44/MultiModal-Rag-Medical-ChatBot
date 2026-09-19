import { useEffect, useRef } from "react";
import { AlertCircle } from "lucide-react";
import type { ChatStatus } from "../hooks/use-chat";
import type { Message } from "../types";
import { MessageBubble } from "./message-bubble";

interface MessageListProps {
  messages: Message[];
  status: ChatStatus;
  notice: string | null;
  feedbackEnabled: boolean;
  onSuggest: (question: string) => void;
  onRetry: () => void;
}

// Questions the indexed books answer well, so a first click produces a good answer with citations
const SUGGESTIONS = [
  "What are the symptoms of anaphylaxis?",
  "How does blood flow through the chambers of the heart?",
  "What causes bedsores, and how are they prevented?",
  "What are the layers of the epidermis?",
];

export function MessageList({ messages, status, notice, feedbackEnabled, onSuggest, onRetry }: MessageListProps) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickToBottom = useRef(true);

  // Follow the answer as it streams, but only while the reader is already at the bottom.
  // Scrolling up to re-read an earlier answer must not be fought by every new token.
  useEffect(() => {
    const el = scrollRef.current;
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight;
  }, [messages, status]);

  const onScroll = () => {
    const el = scrollRef.current;
    if (el) stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };

  const isEmpty = messages.length === 0;
  const last = messages[messages.length - 1];

  return (
    <div ref={scrollRef} onScroll={onScroll} className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-3xl px-4 sm:px-6">
        {notice && (
          <div role="alert" className="mt-4 flex items-start gap-2 rounded-lg bg-danger-soft px-3 py-2 text-[13px] text-danger">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            {notice}
          </div>
        )}

        {isEmpty ? (
          <EmptyState onSuggest={onSuggest} />
        ) : (
          <div className="flex flex-col gap-7 py-8">
            {messages.map((msg, idx) => (
              <MessageBubble
                key={msg.id ?? idx}
                message={msg}
                streaming={status === "streaming" && msg === last && msg.role === "assistant"}
                feedbackEnabled={feedbackEnabled}
                onRetry={msg === last ? onRetry : undefined}
              />
            ))}
            {status === "thinking" && <Thinking />}
            <div className="h-6" />
          </div>
        )}
      </div>
    </div>
  );
}

function EmptyState({ onSuggest }: { onSuggest: (q: string) => void }) {
  return (
    <section className="animate-rise pb-10 pt-[10vh] sm:pt-[14vh]">
      <ul className="grid gap-2 sm:grid-cols-2">
        {SUGGESTIONS.map((q) => (
          <li key={q}>
            <button
              onClick={() => onSuggest(q)}
              className="w-full rounded-xl border border-line bg-surface px-4 py-3 text-left text-[14px] leading-snug text-ink-2 transition-colors hover:border-ink-3/60 hover:text-ink active:translate-y-px"
            >
              {q}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Shown between sending and the first token: retrieval and reranking take a few hundred milliseconds. */
function Thinking() {
  return (
    // pl-14 = avatar (h-10 w-10) + gap-4, so the dots line up with the answer text column
    <div className="flex items-center gap-2 pl-14 text-[13px] text-ink-3" aria-live="polite">
      <span className="flex gap-1" aria-hidden>
        <i className="h-1.5 w-1.5 rounded-full bg-accent animate-dot" />
        <i className="h-1.5 w-1.5 rounded-full bg-accent animate-dot [animation-delay:200ms]" />
        <i className="h-1.5 w-1.5 rounded-full bg-accent animate-dot [animation-delay:400ms]" />
      </span>
      Reading the sources
    </div>
  );
}
