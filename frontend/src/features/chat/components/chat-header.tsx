import { Menu, Moon, Sun } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useTheme } from "@/hooks/use-theme";

export function ChatHeader({ onToggleSidebar }: { onToggleSidebar: () => void }) {
  const { isDarkMode, toggleTheme } = useTheme();

  return (
    <header className="flex-none h-14 w-full bg-white dark:bg-[#09090b] border-b border-clinical-rule dark:border-white/10 flex items-center justify-between px-6 z-20">
      <div className="flex items-center gap-6">
        <Button
          variant="ghost"
          size="icon"
          onClick={onToggleSidebar}
          className="text-clinical-ink/60 hover:text-clinical-ink hover:bg-clinical-rule/50 dark:text-zinc-500 dark:hover:text-white dark:hover:bg-white/5 transition-colors rounded-xl"
        >
          <Menu className="w-5 h-5" />
        </Button>
        <div className="flex items-center gap-3 border-l border-clinical-rule dark:border-white/10 pl-6 h-8">
          <h1 className="text-2xl font-serif text-clinical-ink dark:text-white tracking-tight leading-none mt-1">
            Medi-bot
          </h1>
          <span className="text-[10px] uppercase font-bold tracking-widest text-clinical-scrub dark:text-emerald-400 bg-clinical-scrub/10 dark:bg-emerald-400/10 px-2 py-0.5 mt-1">
            Clinical V.2
          </span>
        </div>
      </div>

      <div className="flex items-center gap-4 border-r border-clinical-rule dark:border-white/10 pr-6 h-8">
        <Button
          variant="ghost"
          size="icon"
          onClick={toggleTheme}
          className="text-clinical-ink/60 hover:text-clinical-ink hover:bg-clinical-rule/50 dark:text-zinc-500 dark:hover:text-white dark:hover:bg-white/5 transition-colors rounded-xl"
          title="Toggle environment"
        >
          {isDarkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
        </Button>
      </div>
    </header>
  );
}
