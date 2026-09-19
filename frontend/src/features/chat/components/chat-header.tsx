import { Moon, PanelLeft, Sun } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useTheme } from "@/hooks/use-theme";

interface ChatHeaderProps {
  title: string;
  sidebarOpen: boolean;
  onToggleSidebar: () => void;
}

export function ChatHeader({ title, sidebarOpen, onToggleSidebar }: ChatHeaderProps) {
  const { isDarkMode, toggleTheme } = useTheme();

  return (
    <header className="flex h-14 shrink-0 items-center gap-2 border-b border-line px-3 sm:px-4">
      <Button
        variant="ghost"
        size="icon"
        onClick={onToggleSidebar}
        aria-label={sidebarOpen ? "Hide conversations" : "Show conversations"}
        aria-expanded={sidebarOpen}
      >
        <PanelLeft className="h-[18px] w-[18px]" strokeWidth={1.75} />
      </Button>
      <h1 className="min-w-0 flex-1 truncate text-[15px] font-medium text-ink">{title}</h1>
      <Button
        variant="ghost"
        size="icon"
        onClick={toggleTheme}
        aria-label={isDarkMode ? "Switch to light theme" : "Switch to dark theme"}
      >
        {isDarkMode ? <Sun className="h-[18px] w-[18px]" strokeWidth={1.75} /> : <Moon className="h-[18px] w-[18px]" strokeWidth={1.75} />}
      </Button>
    </header>
  );
}
