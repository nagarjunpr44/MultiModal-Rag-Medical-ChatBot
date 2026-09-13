import { useRef, useState } from "react";
import type { ChangeEvent } from "react";
import { FileUp, ImagePlus, Loader2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ChatInput, ChatInputSubmit, ChatInputTextArea } from "@/components/ui/chat-input";
import { cn } from "@/lib/utils";
import { uploadDocument } from "../api";

type Status = { type: 'success' | 'error'; message: string };

interface ChatComposerProps {
  onSend: (text: string, image: string | null) => void;
  busy: boolean;
}

/** Message box plus its attachments: a per-turn image for the vision LLM, and PDF ingestion into the knowledge base. */
export function ChatComposer({ onSend, busy }: ChatComposerProps) {
  const [message, setMessage] = useState("");
  const [attachedImage, setAttachedImage] = useState<string | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState<Status | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const imageInputRef = useRef<HTMLInputElement>(null);

  const flashStatus = (status: Status) => {
    setUploadStatus(status);
    setTimeout(() => setUploadStatus(null), 5000);
  };

  const handleSend = () => {
    if (!message.trim() || busy) return;
    onSend(message.trim(), attachedImage);
    setMessage("");
    setAttachedImage(null);
  };

  const handleFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setIsUploading(true);
    setUploadStatus(null);
    try {
      await uploadDocument(file);
      flashStatus({ type: 'success', message: `Successfully processed ${file.name}` });
    } catch (error) {
      console.error(error);
      flashStatus({ type: 'error', message: 'Failed to connect to backend.' });
    } finally {
      setIsUploading(false);
    }

    if (fileInputRef.current) {
      fileInputRef.current.value = ''; // Reset
    }
  };

  const handleImageChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (imageInputRef.current) {
      imageInputRef.current.value = ''; // Reset
    }
    if (!file) return;

    // ponytail: 8MB client-side ceiling to avoid huge base64 payloads; raise if scans need it
    if (file.size > 8 * 1024 * 1024) {
      flashStatus({ type: 'error', message: 'Image is too large (max 8MB).' });
      return;
    }

    const reader = new FileReader();
    reader.onload = () => setAttachedImage(reader.result as string);
    reader.readAsDataURL(file);
  };

  return (
    <div className="w-full max-w-4xl mx-auto mb-8 mt-auto px-6">
      {/* Hidden File Input */}
      <input
        type="file"
        accept=".pdf"
        ref={fileInputRef}
        style={{ display: 'none' }}
        onChange={handleFileChange}
      />
      {/* Hidden Image Input */}
      <input
        type="file"
        accept="image/*"
        ref={imageInputRef}
        style={{ display: 'none' }}
        onChange={handleImageChange}
      />

      {/* Upload Status Toast */}
      {uploadStatus && (
        <div className={cn(
          "mb-4 p-3 text-sm text-center border animate-in fade-in slide-in-from-bottom-2",
          uploadStatus.type === 'success'
            ? "bg-emerald-50 border-emerald-200 text-emerald-800 dark:bg-emerald-900/20 dark:border-emerald-800 dark:text-emerald-300"
            : "bg-clinical-alert/10 border-clinical-alert/20 text-clinical-alert dark:bg-rose-900/20 dark:border-rose-800 dark:text-rose-300"
        )}>
          {uploadStatus.message}
        </div>
      )}

      <div className="relative bg-white dark:bg-zinc-900 border border-clinical-rule dark:border-white/10 rounded-2xl shadow-sm transition-all duration-300 focus-within:border-clinical-ink dark:focus-within:border-zinc-500 focus-within:ring-1 focus-within:ring-clinical-ink dark:focus-within:ring-zinc-500">
        <ChatInput
          variant="default"
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          onSubmit={handleSend}
          loading={busy}
          className="w-full border-none focus-within:ring-0 focus-within:ring-offset-0 bg-transparent p-0"
        >
          {attachedImage && (
            <div className="px-5 pt-4">
              <div className="relative inline-block">
                <img src={attachedImage} alt="Attached" className="h-16 w-16 object-cover rounded-lg border border-clinical-rule dark:border-white/10" />
                <button
                  onClick={() => setAttachedImage(null)}
                  title="Remove image"
                  className="absolute -top-1.5 -right-1.5 w-5 h-5 rounded-full bg-clinical-ink text-white dark:bg-white dark:text-black flex items-center justify-center shadow-sm"
                >
                  <X className="w-3 h-3" />
                </button>
              </div>
            </div>
          )}
          <ChatInputTextArea
            placeholder="Enter clinical query or attach diagnostic report..."
            className="w-full px-5 py-4 min-h-[56px] bg-transparent text-clinical-ink dark:text-white text-base font-mono text-sm placeholder:text-clinical-ink/30 dark:placeholder:text-zinc-600 rounded-none border-none focus-visible:ring-0 focus-visible:ring-offset-0 shadow-none"
          />

          <div className="flex items-center justify-between p-2 w-full">
            <div className="flex items-center gap-1">
              <Button
                variant="ghost"
                size="sm"
                className="h-8 px-2 text-clinical-ink/50 hover:text-clinical-ink dark:text-zinc-500 dark:hover:text-white rounded-full"
                onClick={() => !isUploading && fileInputRef.current?.click()}
                title="Import PDF"
                disabled={isUploading}
              >
                {isUploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <FileUp className="w-4 h-4" />}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                className="h-8 px-2 text-clinical-ink/50 hover:text-clinical-ink dark:text-zinc-500 dark:hover:text-white rounded-full"
                onClick={() => imageInputRef.current?.click()}
                title="Attach Image (e.g. X-ray) for analysis"
              >
                <ImagePlus className="w-4 h-4" />
              </Button>
            </div>
            <ChatInputSubmit
              className={cn(
                "transition-all duration-300 rounded-full",
                message.trim() && !busy
                  ? "bg-clinical-ink text-white hover:bg-black dark:bg-white dark:text-black dark:hover:bg-zinc-200"
                  : "bg-clinical-rule/50 text-clinical-ink/30 dark:bg-zinc-800 dark:text-zinc-600 cursor-not-allowed"
              )}
            />
          </div>
        </ChatInput>
      </div>
    </div>
  );
}
