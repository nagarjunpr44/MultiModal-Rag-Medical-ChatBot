import { useRef, useState } from "react";
import type { ChangeEvent, KeyboardEvent } from "react";
import { ArrowUp, FileUp, ImagePlus, Loader2, Square, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useTextareaResize } from "@/hooks/use-textarea-resize";
import { cn } from "@/lib/utils";
import { describeError, uploadDocument } from "../api";
import type { ChatStatus } from "../hooks/use-chat";

const MAX_CHARS = 2000; // mirrors MAX_QUESTION_CHARS on the server
const MAX_IMAGE_BYTES = 8 * 1024 * 1024; // mirrors app/rag/images.py

interface ChatComposerProps {
  onSend: (text: string, image: string | null) => void;
  onStop: () => void;
  status: ChatStatus;
  /** From /api/config: the PDF button only renders when the server would accept the upload. */
  uploadsEnabled: boolean;
}

type Flash = { tone: "ok" | "error"; text: string };

export function ChatComposer({ onSend, onStop, status, uploadsEnabled }: ChatComposerProps) {
  const [message, setMessage] = useState("");
  const [attachedImage, setAttachedImage] = useState<string | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [flash, setFlash] = useState<Flash | null>(null);

  const textareaRef = useTextareaResize(message);
  const pdfInputRef = useRef<HTMLInputElement>(null);
  const imageInputRef = useRef<HTMLInputElement>(null);

  const busy = status !== "idle";
  const tooLong = message.length > MAX_CHARS;
  const canSend = message.trim().length > 0 && !busy && !tooLong;

  const showFlash = (f: Flash) => {
    setFlash(f);
    setTimeout(() => setFlash(null), 6000);
  };

  const send = () => {
    if (!canSend) return;
    onSend(message.trim(), attachedImage);
    setMessage("");
    setAttachedImage(null);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  };

  const onPdfChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setIsUploading(true);
    try {
      const result = await uploadDocument(file);
      showFlash({
        tone: "ok",
        text: result.status === "skipped" ? `${file.name} is already indexed.` : `Indexed ${file.name} (${result.chunks ?? 0} passages).`,
      });
    } catch (err) {
      showFlash({ tone: "error", text: describeError(err) });
    } finally {
      setIsUploading(false);
    }
  };

  const onImageChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (file.size > MAX_IMAGE_BYTES) {
      showFlash({ tone: "error", text: "That image is over 8 MB. Please attach a smaller one." });
      return;
    }
    const reader = new FileReader();
    reader.onload = () => setAttachedImage(reader.result as string);
    reader.readAsDataURL(file);
  };

  return (
    <div className="shrink-0 px-4 pb-3 pt-2 sm:px-6 sm:pb-4">
      <div className="mx-auto w-full max-w-3xl">
        <input type="file" accept=".pdf,application/pdf" ref={pdfInputRef} className="hidden" onChange={onPdfChange} />
        <input type="file" accept="image/*" ref={imageInputRef} className="hidden" onChange={onImageChange} />

        {flash && (
          <p
            role="status"
            className={cn(
              "mb-2 rounded-lg px-3 py-2 text-[13px]",
              flash.tone === "ok" ? "bg-accent-soft text-accent" : "bg-danger-soft text-danger",
            )}
          >
            {flash.text}
          </p>
        )}

        <div
          className={cn(
            "rounded-xl border bg-surface shadow-[0_1px_2px_rgb(var(--ink)/0.04)] transition-colors focus-within:border-ink-3",
            tooLong ? "border-danger" : "border-line",
          )}
        >
          {attachedImage && (
            <div className="px-3 pt-3">
              <div className="relative inline-block">
                <img src={attachedImage} alt="Attached, will be sent with the question" className="h-16 w-16 rounded-lg border border-line object-cover" />
                <button
                  onClick={() => setAttachedImage(null)}
                  aria-label="Remove attached image"
                  className="absolute -right-1.5 -top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-ink text-bg"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            </div>
          )}

          <textarea
            ref={textareaRef}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={onKeyDown}
            rows={1}
            aria-label="Your question"
            placeholder={attachedImage ? "What would you like to know about this image?" : "Ask a medical question…"}
            className="block max-h-48 w-full resize-none bg-transparent px-4 pb-1 pt-3.5 text-[15px] leading-relaxed text-ink placeholder:text-ink-3 focus:outline-none"
          />

          <div className="flex items-center justify-between px-2 pb-2">
            <div className="flex items-center gap-0.5">
              <Button
                variant="ghost"
                size="iconSm"
                onClick={() => imageInputRef.current?.click()}
                aria-label="Attach an image, such as an X-ray"
                title="Attach an image"
                className="text-ink-3"
              >
                <ImagePlus className="h-4 w-4" strokeWidth={1.75} />
              </Button>
              {uploadsEnabled && (
                <Button
                  variant="ghost"
                  size="iconSm"
                  onClick={() => !isUploading && pdfInputRef.current?.click()}
                  disabled={isUploading}
                  aria-label="Add a PDF to the knowledge base"
                  title="Add a PDF to the knowledge base"
                  className="text-ink-3"
                >
                  {isUploading ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileUp className="h-4 w-4" strokeWidth={1.75} />}
                </Button>
              )}
            </div>

            <div className="flex items-center gap-2">
              {message.length > MAX_CHARS - 200 && (
                <span className={cn("font-mono text-[11px] tabular-nums", tooLong ? "text-danger" : "text-ink-3")}>
                  {message.length.toLocaleString()} / {MAX_CHARS.toLocaleString()}
                </span>
              )}
              {busy ? (
                <Button variant="outline" size="iconSm" onClick={onStop} aria-label="Stop answering" title="Stop">
                  <Square className="h-3 w-3 fill-current" />
                </Button>
              ) : (
                <Button variant="primary" size="iconSm" onClick={send} disabled={!canSend} aria-label="Send question">
                  <ArrowUp className="h-4 w-4" strokeWidth={2.25} />
                </Button>
              )}
            </div>
          </div>
        </div>

        <p className="mt-2 px-1 text-center text-[12px] leading-relaxed text-ink-3">
          Enter sends, Shift + Enter adds a line. Answers are reference material, not medical advice.
        </p>
      </div>
    </div>
  );
}
