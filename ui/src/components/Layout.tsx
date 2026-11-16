import { Outlet, useLocation } from "react-router-dom";
import { FolderOpen } from "lucide-react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import Sidebar from "@/components/Sidebar";
import AskBar from "@/components/AskBar";
import { aiAvailable, useAssistantInfo } from "@/lib/assistant";
import { ProjectProvider, useProject } from "@/lib/project";

export default function Layout() {
  return (
    <TooltipProvider delayDuration={200}>
      <ProjectProvider>
        <div className="flex h-screen w-screen overflow-hidden bg-background text-foreground">
          <Sidebar />
          <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
            {/* No top bar: each screen's own header names it, and the theme
                and Settings are in the sidebar. */}
            <main className="min-w-0 flex-1 overflow-auto px-8 pb-24 pt-8">
              <Workspace />
            </main>
          </div>
        </div>
        <Assistant />
      </ProjectProvider>
    </TooltipProvider>
  );
}

// The ask bar, only while an AI assistant can answer (an API key is set).
function Assistant() {
  const info = useAssistantInfo();
  return aiAvailable(info) ? <AskBar /> : null;
}

// The screens that do not need a project.
const ALWAYS_OPEN = new Set(["/rules", "/settings"]);

// The routed screens once a project is open, mounted again for each project
// opened; otherwise what to do first.
function Workspace() {
  const { state, version, requestOpen } = useProject();
  const { pathname } = useLocation();
  if (ALWAYS_OPEN.has(pathname)) return <Outlet />;
  if (state.status === "loading") {
    return <Skeleton className="mx-auto h-[220px] w-full max-w-[1280px] rounded-xl" />;
  }
  if (state.status === "open") return <Outlet key={version} />;
  return (
    <div className="mx-auto mt-16 max-w-[460px] rounded-xl border border-border/70 bg-card p-8 text-center shadow-card">
      <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-lg bg-gradient-to-br from-primary/80 to-primary/50 text-primary-foreground">
        <FolderOpen className="h-5 w-5" />
      </div>
      <h1 className="mt-4 text-[17px] font-semibold tracking-tight">
        {state.status === "none" ? "No project open" : "The project cannot be shown"}
      </h1>
      <p className="mt-2 text-[13px] text-muted-foreground">
        {state.status === "none"
          ? "Open a SWAT+ project to check its setup, calibrate it and evaluate its outputs. A SWAT+ Editor project folder or its TxtInOut folder both work."
          : state.message}
      </p>
      <Button className="mt-5" size="sm" onClick={requestOpen}>
        Open a new project
      </Button>
    </div>
  );
}
