import { useState } from "react";
import ReactMarkdown from "react-markdown";
import { AlertCircle, Check, Copy, RotateCcw, ThumbsDown, ThumbsUp } from "lucide-react";
import { Button } from "@/components/ui/button";
import { DOCS_BASE_URL } from "@/lib/api-client";
import { bookTitle, cn } from "@/lib/utils";
import { sendFeedback } from "../api";
import type { Citation, Message } from "../types";

interface MessageBubbleProps {
  message: Message;
  streaming: boolean;
  feedbackEnabled: boolean;
  onRetry?: () => void;
}

/** The backend appends a fenced disclaimer to every answer; it is shown as a footnote, not as prose. */
function splitDisclaimer(content: string): [string, string | null] {
  const at = content.indexOf("\n---\n");
  if (at === -1) return [content, null];
  const note = content.slice(at + 5).trim().replace(/^\*|\*$/g, "");
  return [content.slice(0, at).trimEnd(), note];
}

/** The round head beside each message: a doctor for the assistant, a patient for the user (files in /public). */
function Avatar({ role }: { role: Message["role"] }) {
  return (
    <img
      src={role === "user" ? "/user_icon.png" : "/doctor_icon.png"}
      alt={role === "user" ? "You" : "Medibot"}
      className="h-10 w-10 shrink-0 rounded-full border border-line object-cover shadow-sm"
    />
  );
}

export function MessageBubble({ message: msg, streaming, feedbackEnabled, onRetry }: MessageBubbleProps) {
  if (msg.role === "user") return <UserTurn message={msg} />;

  const [body, disclaimer] = splitDisclaimer(msg.content);
  const citations = msg.citations ?? [];

  return (
    <article className="flex animate-rise justify-start">
      <div className="flex max-w-[85%] gap-4">
        <Avatar role="assistant" />
        {/* rounded-tl-sm: the corner nearest the avatar is squared off, so the card reads as "spoken by" it */}
        <div
          className={cn(
            "min-w-0 rounded-2xl rounded-tl-sm border p-4 shadow-sm",
            msg.error ? "border-danger/30 bg-danger-soft" : "border-line bg-surface",
          )}
        >
          {msg.error ? (
            <div role="alert" className="flex flex-wrap items-center gap-x-3 gap-y-2 text-[14px] text-danger">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span className="flex-1">{msg.error}</span>
              {onRetry && (
                <Button variant="ghost" size="sm" className="text-danger hover:bg-danger/10 hover:text-danger" onClick={onRetry}>
                  <RotateCcw className="h-3.5 w-3.5" />
                  Retry
                </Button>
              )}
            </div>
          ) : (
            <>
              {/* first/last child margins zeroed: the card's own padding already provides the breathing room */}
              <div className={cn("prose prose-sm max-w-none text-[15px] leading-relaxed prose-p:my-2.5 prose-headings:font-semibold prose-headings:tracking-tight prose-li:my-1 [&>:first-child]:mt-0 [&>:last-child]:mb-0", streaming && "stream-cursor")}>
                <ReactMarkdown>{body}</ReactMarkdown>
              </div>

              {citations.length > 0 && <Sources citations={citations} />}

              {!streaming && (
                <footer className="mt-3 flex flex-wrap items-center gap-x-1 gap-y-1">
                  <CopyButton text={body} />
                  {feedbackEnabled && msg.run_id && <Rating runId={msg.run_id} />}
                  {disclaimer && (
                    <p className="basis-full pt-1 text-[12px] leading-relaxed text-ink-3">
                      {disclaimer.replace(/^Disclaimer:\s*/, "")}
                    </p>
                  )}
                </footer>
              )}
            </>
          )}
        </div>
      </div>
    </article>
  );
}

function UserTurn({ message: msg }: { message: Message }) {
  return (
    <div className="flex animate-rise justify-end">
      <div className="flex max-w-[85%] flex-row-reverse gap-4">
        <Avatar role="user" />
        {/* solid accent fill and a squared top-right corner: the mirror image of the assistant's card */}
        <div className="min-w-0 rounded-2xl rounded-tr-sm border border-accent bg-accent p-4 text-accent-ink shadow-sm">
          {msg.image && (
            <img
              /* a fresh message carries a data URL; one loaded from history carries a stored filename */
              src={msg.image.startsWith("data:") ? msg.image : `${DOCS_BASE_URL}/uploads/${msg.image}`}
              alt="Image attached to this question"
              className="mb-3 max-h-60 max-w-full rounded-lg object-contain"
            />
          )}
          <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed">{msg.content}</p>
        </div>
      </div>
    </div>
  );
}

/** One pill per cited page, deep-linking into the PDF. A cited figure shows its thumbnail. */
function Sources({ citations }: { citations: Citation[] }) {
  return (
    <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-3">
      <span className="text-[10px] font-bold uppercase tracking-widest text-ink-3">Sources</span>
      {citations.map((c) => (
        <a
          key={`${c.source}-${c.page}-${c.image ?? ""}`}
          href={`${DOCS_BASE_URL}/documents/${encodeURIComponent(c.source)}#page=${c.page}`}
          target="_blank"
          rel="noopener noreferrer"
          title={`Open ${c.source} at page ${c.page}`}
          className="flex items-center gap-1.5 rounded-full bg-accent/10 px-2.5 py-0.5 text-[11px] text-accent transition-colors hover:bg-accent/20"
        >
          {/* a cited figure shows its own thumbnail, so the reader sees what was used */}
          {c.image && <img src={`${DOCS_BASE_URL}/figures/${c.image}`} alt="" className="h-8 w-8 rounded border border-line object-cover" />}
          <span className="max-w-[22ch] truncate">{bookTitle(c.source)}</span>
          <span className="font-mono tabular-nums opacity-70">p.{c.page}</span>
        </a>
      ))}
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    }).catch(() => {});
  };
  return (
    <Button variant="ghost" size="iconSm" onClick={copy} aria-label={copied ? "Copied" : "Copy answer"} className="text-ink-3">
      {copied ? <Check className="h-3.5 w-3.5 text-accent" /> : <Copy className="h-3.5 w-3.5" strokeWidth={1.75} />}
    </Button>
  );
}

/** Thumbs up/down: attaches a rating to this answer's trace so poor answers can be found later. */
function Rating({ runId }: { runId: string }) {
  const [rated, setRated] = useState<boolean | null>(null);

  const rate = (helpful: boolean) => {
    setRated(helpful); // optimistic: a failed rating shouldn't interrupt the conversation
    sendFeedback(runId, helpful).catch((err) => console.error("feedback failed", err));
  };

  if (rated !== null) {
    return <span className="px-1 text-[12px] text-ink-3">Thanks, noted.</span>;
  }
  return (
    <span className="flex items-center">
      <Button variant="ghost" size="iconSm" onClick={() => rate(true)} aria-label="This answer was helpful" className="text-ink-3">
        <ThumbsUp className="h-3.5 w-3.5" strokeWidth={1.75} />
      </Button>
      <Button variant="ghost" size="iconSm" onClick={() => rate(false)} aria-label="This answer was not helpful" className="text-ink-3">
        <ThumbsDown className="h-3.5 w-3.5" strokeWidth={1.75} />
      </Button>
    </span>
  );
}
