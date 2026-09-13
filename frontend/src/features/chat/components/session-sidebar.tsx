import { FileText, Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { ChatSession } from "../types";

interface SessionSidebarProps {
  isOpen: boolean;
  onClose: () => void;
  sessions: ChatSession[];
  activeSessionId: string | null;
  onNewChat: () => void;
  onSelect: (sessionId: string) => void;
  onDelete: (sessionId: string) => void;
}

export function SessionSidebar({ isOpen, onClose, sessions, activeSessionId, onNewChat, onSelect, onDelete }: SessionSidebarProps) {
  return (
    <>
      {/* Sidebar Overlay (Mobile) */}
      {isOpen && (
        <div
          className="fixed inset-0 bg-slate-900/20 z-40 md:hidden backdrop-blur-sm"
          onClick={onClose}
        />
      )}

      {/* Slide-out Sidebar */}
      <div
        className={cn(
          "fixed md:relative top-0 left-0 h-full bg-clinical-paper dark:bg-[#09090b] border-r border-clinical-rule dark:border-white/10 z-50 flex flex-col transition-all duration-300 ease-in-out shrink-0",
          isOpen ? "w-72 translate-x-0" : "w-0 -translate-x-full md:translate-x-0 md:opacity-0 md:border-transparent md:pointer-events-none"
        )}
      >
        <div className="p-6 border-b border-clinical-rule dark:border-white/10 min-w-[18rem]">
          <Button
            onClick={onNewChat}
            className="w-full justify-start gap-3 bg-clinical-ink text-white hover:bg-black dark:bg-zinc-800 dark:text-white dark:hover:bg-zinc-700 rounded-xl h-12 text-sm font-medium tracking-wide transition-colors shadow-sm"
          >
            <Plus className="w-4 h-4" /> New Consult
          </Button>
        </div>

        <div className="flex-1 overflow-y-auto p-4 flex flex-col gap-1 min-w-[18rem]" style={{ scrollbarWidth: 'none' }}>
          <h3 className="text-[10px] font-bold text-clinical-ink/40 dark:text-zinc-600 uppercase tracking-widest mb-4 px-2 mt-2">Patient History</h3>
          {sessions.map(s => (
            <div
              key={s.id}
              className={cn(
                "w-full p-3 flex items-center justify-between transition-colors duration-200 border-l-2 group",
                activeSessionId === s.id
                  ? "bg-white dark:bg-zinc-900 border-clinical-scrub dark:border-emerald-400 text-clinical-ink dark:text-white font-medium shadow-sm"
                  : "border-transparent text-clinical-ink/70 hover:bg-white/50 hover:text-clinical-ink dark:text-zinc-400 dark:hover:bg-zinc-900/50 dark:hover:text-zinc-200"
              )}
            >
              <button
                onClick={() => onSelect(s.id)}
                className="flex flex-1 items-center gap-3 overflow-hidden text-left"
              >
                <FileText className="w-4 h-4 shrink-0 opacity-50" />
                <span className="truncate text-sm">{s.title}</span>
              </button>
              <button
                onClick={() => onDelete(s.id)}
                className="opacity-0 group-hover:opacity-100 p-1.5 text-clinical-ink/40 hover:text-clinical-alert dark:text-zinc-500 dark:hover:text-rose-400 transition-all rounded-md hover:bg-clinical-alert/10 dark:hover:bg-rose-400/10"
                title="Delete Session"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}
