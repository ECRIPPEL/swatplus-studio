import { Link, NavLink } from "react-router-dom";
import {
  BarChart3,
  ChevronDown,
  Droplets,
  Folder,
  Settings,
  Sliders,
  Terminal,
} from "lucide-react";
import { getAssistantInfo } from "@/lib/client";
import { useProject } from "@/lib/project";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn, formatNumber } from "@/lib/utils";

type NavItem = {
  to: string;
  label: string;
  icon: typeof Droplets;
  badge?: string | number | null;
};

// No badge until a count comes from the open project.
const NAV: NavItem[] = [
  { to: "/setup", label: "Setup Check", icon: Droplets, badge: null },
  { to: "/calibration", label: "Calibration", icon: Sliders, badge: null },
  { to: "/evaluation", label: "Evaluation", icon: BarChart3, badge: null },
];

const RESOURCES = [
  { label: "Rule catalog", icon: Terminal, hint: undefined },
  { label: "Settings", icon: Settings, hint: undefined },
];

export default function Sidebar() {
  const { state, project, openStep, requestOpen } = useProject();
  const opening = openStep.step === "picking" || openStep.step === "opening";
  const boxTitle = opening
    ? "Opening a project"
    : (project?.name ?? (state.status === "loading" ? "…" : "No project open"));
  const boxDetail = opening
    ? "choose the folder"
    : project
      ? `TxtInOut · ${formatNumber(project.hrus, 0)} HRUs`
      : "click to open a project";
  const assistant = dataOf(useEndpoint(getAssistantInfo));
  const connected = assistant?.connected ?? false;
  const providerLabel = !connected
    ? "Not connected"
    : assistant?.provider === "mock"
      ? "Mock assistant"
      : `Assistant · ${assistant?.provider ?? "LLM"}`;
  const modelLabel = !connected
    ? "start swatplus-ai serve"
    : (assistant?.model ??
      (assistant?.provider === "mock" ? "no API key configured" : "default model"));
  return (
    <aside className="flex h-full w-[232px] shrink-0 flex-col border-r border-border/70 bg-card/60">
      <Link
        to="/"
        className="flex h-14 items-center gap-2.5 border-b border-border/70 px-5 transition-colors hover:bg-accent/30"
      >
        <div className="relative grid h-8 w-8 grid-cols-2 gap-[2px] rounded-[8px] bg-foreground p-[5px]">
          <span className="rounded-[1.5px] bg-background" />
          <span className="rounded-[1.5px] bg-background/55" />
          <span className="rounded-[1.5px] bg-background/55" />
          <span className="rounded-[1.5px] bg-background" />
        </div>
        <div className="leading-tight">
          <div className="text-[13.5px] font-semibold tracking-tight">SWAT+ai</div>
          <div className="font-mono text-[9.5px] uppercase tracking-[0.14em] text-muted-foreground">
            v0.1.0-alpha
          </div>
        </div>
      </Link>

      <div className="px-3 py-3">
        <button
          type="button"
          onClick={requestOpen}
          disabled={opening}
          title={project ? `${project.path}\nClick to open another project` : "Open a project"}
          className="group flex w-full items-center gap-2 rounded-lg border border-border/70 bg-card px-2.5 py-2 text-left transition-colors hover:bg-accent/60 disabled:cursor-wait"
        >
          <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-[6px] bg-gradient-to-br from-primary/80 to-primary/50 text-primary-foreground">
            <Folder className="h-3.5 w-3.5" strokeWidth={2} />
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-[12.5px] font-medium">{boxTitle}</div>
            <div className="truncate font-mono text-[10px] text-muted-foreground">{boxDetail}</div>
          </div>
          <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
        </button>
      </div>

      <nav className="flex-1 space-y-0.5 px-2">
        <div className="px-2 pb-1.5 pt-1 text-[10px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
          Workspace
        </div>
        {NAV.map(({ to, label, icon: Icon, badge }) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              cn(
                "group relative flex h-9 w-full items-center gap-2.5 rounded-lg px-2.5 text-[13px] font-medium transition-all",
                isActive
                  ? "bg-foreground text-background shadow-card"
                  : "text-muted-foreground hover:bg-accent/70 hover:text-foreground"
              )
            }
          >
            {({ isActive }) => (
              <>
                <Icon
                  className={cn(
                    "h-[15px] w-[15px]",
                    isActive
                      ? "text-background"
                      : "text-muted-foreground group-hover:text-foreground"
                  )}
                  strokeWidth={isActive ? 2 : 1.75}
                />
                <span className="flex-1 text-left">{label}</span>
                {badge != null && (
                  <span
                    className={cn(
                      "rounded-md px-1.5 py-0.5 font-mono text-[10px] tabular-nums",
                      isActive
                        ? "bg-background/20 text-background"
                        : "bg-muted text-muted-foreground"
                    )}
                  >
                    {badge}
                  </span>
                )}
              </>
            )}
          </NavLink>
        ))}

        <div className="px-2 pb-1.5 pt-5 text-[10px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
          Resources
        </div>
        {RESOURCES.map(({ label, icon: Icon, hint }) => (
          <button
            key={label}
            className="group flex h-9 w-full items-center gap-2.5 rounded-lg px-2.5 text-[13px] font-medium text-muted-foreground transition-colors hover:bg-accent/70 hover:text-foreground"
          >
            <Icon className="h-[15px] w-[15px]" />
            <span className="flex-1 text-left">{label}</span>
            {hint && (
              <span className="font-mono text-[10px] text-muted-foreground/60">
                {hint}
              </span>
            )}
          </button>
        ))}
      </nav>

      {/* No endpoint reports the configured provider, model or usage
          yet, so the card states the connection honestly instead of
          showing a model, a cost and a live-status dot it cannot know. */}
      <div className="m-3 rounded-xl border border-border/70 bg-card p-3">
        <div className="mb-2 text-[9.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
          LLM provider
        </div>
        <div className="flex items-center gap-2.5">
          <div className="flex h-7 w-7 items-center justify-center rounded-md bg-muted font-mono text-[10px] font-semibold text-muted-foreground">
            Ai
          </div>
          <div className="min-w-0">
            <div className="truncate text-xs font-medium">
              {providerLabel}
            </div>
            <div className="truncate text-[10px] text-muted-foreground">
              {modelLabel}
            </div>
          </div>
        </div>
        <div className="mt-2.5 flex items-center gap-1.5 border-t border-border/60 pt-2.5 text-[10px] text-muted-foreground">
          <span className="h-1.5 w-1.5 rounded-full bg-muted-foreground/40" />
          <span className="truncate">
            keys: <span className="font-mono">swatplus-ai config set-key</span>
          </span>
        </div>
      </div>
    </aside>
  );
}
