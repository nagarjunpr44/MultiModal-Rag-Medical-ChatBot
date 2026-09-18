import { useState } from "react";
import ReactMarkdown from "react-markdown";
import { DOCS_BASE_URL } from "@/lib/api-client";
import { cn } from "@/lib/utils";
import { sendFeedback } from "../api";
import type { Message } from "../types";

/** Thumbs up/down: attaches a rating to this answer's trace so poor answers can be found later. */
function Rating({ runId }: { runId: string }) {
  const [rated, setRated] = useState<boolean | null>(null);

  const rate = (helpful: boolean) => {
    setRated(helpful); // optimistic: a failed rating shouldn't interrupt the conversation
    sendFeedback(runId, helpful).catch((err) => console.error("feedback failed", err));
  };

  if (rated !== null) {
    return <span className="text-[11px] text-clinical-ink/40 dark:text-zinc-600">Thanks for the feedback</span>;
  }
  return (
    <div className="flex items-center gap-1">
      <button
        onClick={() => rate(true)}
        aria-label="This answer was helpful"
        className="text-[13px] px-1.5 py-0.5 rounded hover:bg-clinical-scrub/10 dark:hover:bg-emerald-400/10 transition-colors"
      >
        👍
      </button>
      <button
        onClick={() => rate(false)}
        aria-label="This answer was not helpful"
        className="text-[13px] px-1.5 py-0.5 rounded hover:bg-clinical-scrub/10 dark:hover:bg-emerald-400/10 transition-colors"
      >
        👎
      </button>
    </div>
  );
}

export function MessageBubble({ message: msg }: { message: Message }) {
  return (
    <div className={cn("flex w-full", msg.role === 'user' ? "justify-end" : "justify-start")}>
      <div className={cn(
        "flex gap-4 max-w-[85%] animate-in fade-in slide-in-from-bottom-2 duration-300",
        msg.role === 'user' ? "flex-row-reverse" : "flex-row"
      )}>
        <div className="w-10 h-10 shrink-0">
          <img
            src={msg.role === 'user' ? "/user_icon.png" : "/doctor_icon.png"}
            alt={msg.role}
            className="w-full h-full rounded-full object-cover shadow-sm border border-clinical-rule dark:border-white/10"
          />
        </div>
        <div className={cn(
          "p-4 rounded-2xl shadow-sm dark:shadow-md",
          msg.role === 'user'
            ? "bg-clinical-scrub border border-clinical-scrub text-white dark:bg-emerald-600/30 dark:border-emerald-500/30 dark:text-emerald-50 rounded-tr-sm"
            : "bg-white border border-clinical-rule text-clinical-ink dark:bg-[#18181b] dark:border-white/10 dark:text-zinc-300 rounded-tl-sm"
        )}>
          {msg.image && (
            <img
              /* a fresh message carries a data URL; one loaded from history carries a stored filename */
              src={msg.image.startsWith("data:") ? msg.image : `${DOCS_BASE_URL}/uploads/${msg.image}`}
              alt="Attached"
              className="max-w-[240px] max-h-[240px] rounded-lg mb-3 border border-clinical-rule dark:border-white/10 object-contain"
            />
          )}
          <div className={cn(
            "prose prose-sm max-w-none prose-p:leading-relaxed prose-pre:bg-clinical-paper dark:prose-pre:bg-black/50 prose-pre:border prose-pre:border-clinical-rule dark:prose-pre:border-white/10",
            msg.role === 'user'
              ? "prose-invert prose-p:text-white prose-headings:text-white"
              : "prose-slate dark:prose-invert prose-headings:font-serif prose-headings:font-normal prose-headings:text-clinical-ink dark:prose-headings:text-white prose-a:text-clinical-scrub dark:prose-a:text-emerald-400 prose-strong:text-clinical-ink dark:prose-strong:text-white prose-hr:border-clinical-rule dark:prose-hr:border-white/10"
          )}>
            <ReactMarkdown>{msg.content}</ReactMarkdown>
          </div>
          {msg.role === 'assistant' && msg.run_id && (
            <div className="mt-3 flex justify-end">
              <Rating runId={msg.run_id} />
            </div>
          )}
          {msg.role === 'assistant' && msg.citations && msg.citations.length > 0 && (
            <div className="mt-3 pt-3 border-t border-clinical-rule dark:border-white/10 flex flex-wrap items-center gap-2">
              <span className="text-[10px] uppercase font-bold tracking-widest text-clinical-ink/40 dark:text-zinc-600">Sources</span>
              {msg.citations.map((c, cIdx) => (
                <a
                  key={cIdx}
                  href={`${DOCS_BASE_URL}/documents/${encodeURIComponent(c.source)}#page=${c.page}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1.5 text-[11px] px-2 py-0.5 rounded-full bg-clinical-scrub/10 text-clinical-scrub hover:bg-clinical-scrub/20 dark:bg-emerald-400/10 dark:text-emerald-400 dark:hover:bg-emerald-400/20 transition-colors"
                  title={`Open ${c.source} at page ${c.page}`}
                >
                  {/* a cited figure shows its own thumbnail, so the reader sees what was used */}
                  {c.image && (
                    <img
                      src={`${DOCS_BASE_URL}/figures/${c.image}`}
                      alt=""
                      className="w-8 h-8 rounded object-cover border border-clinical-rule dark:border-white/10"
                    />
                  )}
                  {c.source} · p.{c.page}
                </a>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
