import { Link, useLocation } from "react-router-dom";
import { Settings } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ThemeToggle } from "@/components/ThemeToggle";
import { useProject } from "@/lib/project";

const TITLES: Record<string, string> = {
  "/setup": "Setup Check",
  "/run": "Run",
  "/calibration": "Calibration",
  "/evaluation": "Evaluation",
  "/rules": "Rule catalog",
  "/settings": "Settings",
};

const CRUMBS: Record<string, string> = {
  "/": "Project overview",
  "/setup": "Step 1 · Check the setup",
  "/run": "Step 2 · Run SWAT+",
  "/calibration": "Step 3 · Calibrate",
  "/evaluation": "Step 4 · Evaluate the results",
  "/rules": "Resources",
  "/settings": "Resources",
};

export default function TopBar() {
  const { pathname } = useLocation();
  const { project } = useProject();
  const title = pathname === "/" ? (project?.name ?? "SWAT+ai") : (TITLES[pathname] ?? "SWAT+ai");
  const crumb = CRUMBS[pathname] ?? "";

  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border/70 bg-background/80 px-5 backdrop-blur-xl">
      <div className="flex min-w-0 items-center gap-3">
        <div className="flex min-w-0 flex-col">
          <span className="text-[10px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
            {crumb}
          </span>
          <span className="truncate text-[14px] font-semibold leading-tight tracking-tight">
            {title}
          </span>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        <ThemeToggle />
        <Button asChild variant="ghost" size="icon" title="Settings">
          <Link to="/settings" aria-label="Settings">
            <Settings className="h-4 w-4" />
          </Link>
        </Button>
      </div>
    </header>
  );
}
