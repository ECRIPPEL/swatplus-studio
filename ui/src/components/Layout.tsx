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
            <main className="min-w-0 flex-1 overflow-auto bg-[hsl(var(--canvas))] px-8 pb-24 pt-8">
              <Workspace />
            </main>
          </div>
        </div>
        <Assistant />
      </ProjectProvider>
    </TooltipProvider>
  );
}

// The ask bar, only while an AI assistant can answer (an API key is set),
// and not on the Resources screens (Rule catalog, Settings), which are
// not about the project. Mounted again for each project, so a
// conversation stays with its project.
function Assistant() {
  const info = useAssistantInfo();
  const { version } = useProject();
  const { pathname } = useLocation();
  if (RESOURCES.has(pathname) || !aiAvailable(info)) return null;
  return <AskBar key={version} />;
}

// The screens that do not need a project: the Resources of the sidebar.
const ALWAYS_OPEN = new Set(["/rules", "/settings"]);
const RESOURCES = ALWAYS_OPEN;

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
  if (state.status === "none") return <NoProject onOpen={requestOpen} />;
  return (
    <div className="mx-auto mt-16 max-w-[460px] rounded-xl border border-border/70 bg-card p-8 text-center shadow-card">
      <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-lg bg-gradient-to-br from-primary/80 to-primary/50 text-primary-foreground">
        <FolderOpen className="h-5 w-5" />
      </div>
      <h1 className="mt-4 text-[17px] font-semibold tracking-tight">The project cannot be shown</h1>
      <p className="mt-2 text-[13px] text-muted-foreground">{state.message}</p>
      <Button className="mt-5" size="sm" onClick={requestOpen}>
        Open a new project
      </Button>
    </div>
  );
}

// No project open yet: the home's place, faint under the dimmed screen, and
// one button to open a project (as Evaluation starts on its button).
function NoProject({ onOpen }: { onOpen: () => void }) {
  const box = "rounded-xl border border-border/60 bg-card shadow-card";
  return (
    <div className="mx-auto max-w-[1280px]">
      <div className="relative min-h-[640px]">
        <div aria-hidden className="space-y-7">
          <div className="space-y-2.5">
            <div className="h-3 w-28 rounded bg-muted" />
            <div className="h-7 w-64 rounded bg-muted" />
            <div className="h-3.5 w-96 rounded bg-muted" />
          </div>
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
            <div className={`h-[360px] lg:col-span-2 ${box}`} />
            <div className={`h-[360px] ${box}`} />
          </div>
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <div className={`h-[180px] ${box}`} />
            <div className={`h-[180px] ${box}`} />
          </div>
        </div>
        <div className="absolute inset-0 z-10 flex items-center justify-center rounded-xl bg-background/60 backdrop-blur-[1.5px]">
          <Button className="gap-1.5 shadow-card" onClick={onOpen}>
            <FolderOpen className="h-4 w-4" />
            Open a new project
          </Button>
        </div>
      </div>
    </div>
  );
}
