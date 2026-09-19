import { useState } from "react";
import { BookOpen, Plus, Trash2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { bookTitle, cn } from "@/lib/utils";
import type { ChatSession, IndexedDocument } from "../types";

interface SessionSidebarProps {
  isOpen: boolean;
  onClose: () => void;
  sessions: ChatSession[];
  activeSessionId: string | null;
  documents: IndexedDocument[];
  onNewChat: () => void;
  onSelect: (sessionId: string) => void;
  onDelete: (sessionId: string) => void;
}

/** Buckets sessions the way people remember them: today, yesterday, this week, before that. */
function groupByDay(sessions: ChatSession[]): [string, ChatSession[]][] {
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const day = 86_400_000;
  const groups = new Map<string, ChatSession[]>();
  for (const s of sessions) {
    // The API stores UTC without a zone marker; append one so the browser converts to local time
    const t = new Date(s.created_at.endsWith("Z") ? s.created_at : s.created_at + "Z").getTime();
    const label = t >= startOfToday ? "Today"
      : t >= startOfToday - day ? "Yesterday"
      : t >= startOfToday - 6 * day ? "Previous 7 days"
      : "Older";
    groups.set(label, [...(groups.get(label) ?? []), s]);
  }
  return [...groups.entries()];
}

export function SessionSidebar({
  isOpen, onClose, sessions, activeSessionId, documents, onNewChat, onSelect, onDelete,
}: SessionSidebarProps) {
  const [confirmId, setConfirmId] = useState<string | null>(null);

  return (
    <>
      {/* Scrim behind the drawer on small screens */}
      {isOpen && (
        <div className="fixed inset-0 z-30 bg-ink/30 backdrop-blur-[2px] md:hidden" onClick={onClose} aria-hidden />
      )}

      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-[280px] flex-col border-r border-line bg-surface transition-transform duration-200 ease-out md:relative md:z-auto md:transition-[margin]",
          isOpen ? "translate-x-0 md:ml-0" : "-translate-x-full md:-ml-[280px] md:translate-x-0",
        )}
        aria-label="Conversations"
      >
        <div className="flex h-14 items-center justify-between px-4">
          <a href="/" className="flex items-center gap-2.5 rounded-lg" aria-label="Medibot home">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent text-accent-ink">
              <Plus className="h-4 w-4" strokeWidth={3} />
            </span>
            <span className="text-[15px] font-semibold tracking-tight">Medibot</span>
          </a>
          <Button variant="ghost" size="iconSm" className="md:hidden" onClick={onClose} aria-label="Close conversations">
            <X className="h-4 w-4" />
          </Button>
        </div>

        <div className="px-3 pb-2">
          <Button variant="outline" className="w-full justify-start" onClick={onNewChat}>
            <Plus className="h-4 w-4" strokeWidth={2} />
            New conversation
          </Button>
        </div>

        <nav className="min-h-0 flex-1 overflow-y-auto px-3 py-2">
          {sessions.length === 0 && (
            <p className="px-2 py-6 text-[13px] leading-relaxed text-ink-3">
              Your conversations will appear here. Each one keeps its own context for follow-up questions.
            </p>
          )}
          {groupByDay(sessions).map(([label, items]) => (
            <section key={label} className="mb-4">
              <h2 className="px-2 pb-1.5 text-[11px] font-medium text-ink-3">{label}</h2>
              <ul className="flex flex-col gap-px">
                {items.map((s) => {
                  const active = s.id === activeSessionId;
                  const confirming = confirmId === s.id;
                  return (
                    <li key={s.id} className="group relative">
                      {confirming ? (
                        <div className="flex h-9 items-center justify-between rounded-lg bg-danger-soft px-2.5 text-[13px] text-danger">
                          <span>Delete this conversation?</span>
                          <span className="flex gap-1">
                            <button
                              className="rounded-md px-2 py-0.5 font-medium hover:bg-danger/10"
                              onClick={() => { onDelete(s.id); setConfirmId(null); }}
                            >
                              Delete
                            </button>
                            <button className="rounded-md px-2 py-0.5 hover:bg-danger/10" onClick={() => setConfirmId(null)}>
                              Keep
                            </button>
                          </span>
                        </div>
                      ) : (
                        <>
                          <button
                            onClick={() => onSelect(s.id)}
                            aria-current={active ? "page" : undefined}
                            className={cn(
                              "flex h-9 w-full items-center rounded-lg px-2.5 pr-9 text-left text-[13.5px] transition-colors",
                              active ? "bg-surface-2 font-medium text-ink" : "text-ink-2 hover:bg-surface-2 hover:text-ink",
                            )}
                          >
                            <span className="truncate">{s.title}</span>
                          </button>
                          <button
                            onClick={() => setConfirmId(s.id)}
                            aria-label={`Delete "${s.title}"`}
                            className={cn(
                              "absolute right-1.5 top-1/2 -translate-y-1/2 rounded-md p-1.5 text-ink-3 transition-opacity hover:bg-surface hover:text-danger focus-visible:opacity-100",
                              active ? "opacity-100" : "opacity-0 group-hover:opacity-100",
                            )}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </>
                      )}
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </nav>

        {documents.length > 0 && (
          <section className="border-t border-line px-4 py-4">
            <h2 className="flex items-center gap-2 text-[11px] font-medium text-ink-3">
              <BookOpen className="h-3.5 w-3.5" strokeWidth={1.75} />
              Answers come from
            </h2>
            <ul className="mt-2 flex flex-col gap-1.5">
              {documents.map((d) => (
                <li key={d.document_key} className="flex items-baseline justify-between gap-3 text-[13px]">
                  <span className="truncate text-ink-2" title={d.filename}>{bookTitle(d.filename)}</span>
                  {d.page_count && (
                    <span className="shrink-0 font-mono text-[11px] tabular-nums text-ink-3">{d.page_count.toLocaleString()} pp</span>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}
      </aside>
    </>
  );
}
