import { Link, NavLink, useLocation } from "react-router-dom";
import {
  BarChart3,
  ChevronRight,
  Droplets,
  Folder,
  Moon,
  Play,
  Settings,
  ShieldCheck,
  Sliders,
  Sun,
  Terminal,
} from "lucide-react";
import { useEffect, useState } from "react";
import AboutDialog, { LogoMark } from "@/components/AboutDialog";
import AssistantKeyDialog from "@/components/AssistantKeyDialog";
import { useTheme } from "@/components/ThemeProvider";
import { providerName, refreshAssistantInfo, useAssistantInfo } from "@/lib/assistant";
import { useProject } from "@/lib/project";
import { getAbout } from "@/lib/resources";
import { cn, formatNumber } from "@/lib/utils";

type NavItem = {
  to: string;
  label: string;
  icon: typeof Droplets;
  badge?: string | number | null;
  // what the module does, shown on hover
  hint?: string;
  // the parts of the module, listed below it while it is open
  parts?: { to: string; label: string; end?: boolean }[];
};

// No badge until a count comes from the open project.
const NAV: NavItem[] = [
  {
    to: "/setup",
    label: "Setup Check",
    icon: Droplets,
    badge: null,
    hint: "Reads the project's input files and lists what looks wrong before you run SWAT+.",
  },
  {
    to: "/run",
    label: "Run",
    hint: "Runs the model simulation one time.",
    icon: Play,
    badge: null,
    parts: [
      { to: "/run", label: "Run SWAT+", end: true },
      { to: "/run/sensitivity", label: "Sensitivity Analysis" },
    ],
  },
  {
    to: "/calibration",
    label: "Calibration",
    icon: Sliders,
    badge: null,
    hint: "Choose the data, the criteria and the parameters, then calibrate one scale at a time: the annual water balance, then monthly and daily streamflow.",
  },
  {
    to: "/validation",
    label: "Validation",
    icon: ShieldCheck,
    badge: null,
    hint: "Runs the accepted parameter sets of a calibration over years it did not use, and shows how well they still fit.",
  },
  {
    to: "/evaluation",
    label: "Evaluation",
    hint: "Evaluates the last run, or a calibrated model: water and nutrient balances, the fit to observed data and plant growth.",
    icon: BarChart3,
    badge: null,
    parts: [
      { to: "/evaluation/balance", label: "Water and Nutrient Balance" },
      { to: "/evaluation/streamflow", label: "Time Series" },
    ],
  },
];

// Independent of the open project: they work before one is opened.
const RESOURCES: NavItem[] = [
  {
    to: "/rules",
    label: "Rule catalog",
    icon: Terminal,
    hint: "Evaluation rules for all steps in the project.",
  },
  {
    to: "/settings",
    label: "Settings",
    icon: Settings,
    hint: "General and advanced options for your projects.",
  },
];

/** Light or dark, next to Settings: one click switches. */
function ThemeItem() {
  const { resolvedTheme, setTheme } = useTheme();
  const dark = resolvedTheme === "dark";
  const Icon = dark ? Sun : Moon;
  return (
    <button
      type="button"
      onClick={() => setTheme(dark ? "light" : "dark")}
      className={navClass(false, true)}
      title={dark ? "Switch to the light theme" : "Switch to the dark theme"}
    >
      <Icon className="h-[15px] w-[15px]" strokeWidth={1.75} />
      <span className="flex-1 text-left">{dark ? "Light theme" : "Dark theme"}</span>
    </button>
  );
}

// The mock UI, with example data in place of a project (`VITE_USE_MOCK=1`).
const DEMO = import.meta.env.VITE_USE_MOCK === "1";

/** "v0.5.0" of "0.5.0" (or of "0.5.0a0"): the release number, for the sidebar's first line. */
function shortVersion(version: string | null | undefined): string | null {
  const match = version ? /^\d+\.\d+\.\d+/.exec(version) : null;
  return match ? `v${match[0]}` : null;
}

function navClass(isActive: boolean, small = false): string {
  return cn(
    "group relative flex w-full items-center gap-2.5 rounded-lg px-2.5 font-medium transition-all",
    small ? "h-8 text-[12px]" : "h-9 text-[13px]",
    isActive
      ? "bg-white/[0.12] text-white shadow-card"
      : "text-muted-foreground hover:bg-accent/70 hover:text-foreground"
  );
}

/** A part of the open module: indented under it, on a guide line. */
function partClass(isActive: boolean): string {
  return cn(
    "relative flex h-7 w-full items-center rounded-md pl-3 pr-2 text-[11.5px] transition-colors",
    isActive
      ? "bg-accent font-medium text-foreground before:absolute before:-left-[9px] before:top-1 before:h-5 before:w-[2px] before:rounded-full before:bg-primary"
      : "text-muted-foreground hover:bg-accent/60 hover:text-foreground"
  );
}

export default function Sidebar() {
  const { state, project } = useProject();
  const { pathname } = useLocation();
  const boxTitle = project?.name ?? (state.status === "loading" ? "…" : "No project open");
  const boxDetail = project
    ? `TxtInOut · ${formatNumber(project.hrus, 0)} HRUs`
    : "open one on the home screen";
  const assistant = useAssistantInfo();
  const [keyOpen, setKeyOpen] = useState(false);
  const [aboutOpen, setAboutOpen] = useState(false);
  const [version, setVersion] = useState<string | null>(null);
  useEffect(() => {
    getAbout().then(
      (about) => setVersion(shortVersion(about.version)),
      () => setVersion(null)
    );
  }, []);
  // A project opened since: its routes answer for the assistant now.
  useEffect(() => {
    if (project) refreshAssistantInfo();
  }, [project?.path]);
  const connected = assistant?.connected ?? false;
  const anySaved = (assistant?.saved ?? []).length > 0;
  const providerLabel = !connected
    ? anySaved
      ? "AI off"
      : "No API key"
    : assistant?.provider === "mock"
      ? "Mock assistant"
      : `Assistant · ${providerName(assistant?.provider)}`;
  // How the answers are paid, then the model.
  const how =
    assistant?.use === "plan" ? "ChatGPT plan" : assistant?.use === "api_key" ? "API key, billed per request" : null;
  const modelLabel = !connected
    ? anySaved
      ? "a credential is saved; nothing is sent"
      : "the app works without it"
    : [how, assistant?.model ?? (assistant?.provider === "mock" ? "no API key configured" : "default model")]
        .filter(Boolean)
        .join(" · ");
  return (
    <>
    {/* Dark navy in both themes; its windows open outside it, in the app's theme. */}
    <aside className="dark sidebar-navy flex h-full w-[232px] shrink-0 flex-col border-r border-border/70">
      <button
        type="button"
        onClick={() => setAboutOpen(true)}
        title="About SWAT+ Studio"
        className="flex h-14 items-center gap-2.5 border-b border-border/70 px-5 text-left transition-colors hover:bg-accent/30"
      >
        <LogoMark />
        <div className="min-w-0 leading-tight">
          <div className="flex items-baseline gap-1.5 whitespace-nowrap">
            <span className="text-[13.5px] font-semibold tracking-tight">SWAT+ Studio</span>
            {/* An alpha release, said beside the name; the mock UI (VITE_USE_MOCK=1)
                says Demo instead: example data, never a project's. */}
            <span
              className="rounded bg-amber-400/20 px-1 font-mono text-[9px] uppercase tracking-[0.12em] text-amber-200"
              title={
                DEMO
                  ? "Example data: this window shows no project, its numbers are made up"
                  : "Alpha version: still in development, expect changes"
              }
            >
              {DEMO ? "Demo" : "Alpha"}
            </span>
          </div>
          {/* The version and the way to About, under the name (it no longer fits beside it). */}
          <div className="font-mono text-[9.5px] uppercase tracking-[0.14em] text-muted-foreground">
            {version ? `${version} · ` : ""}About
          </div>
        </div>
      </button>

      <div className="px-3 py-3">
        {/* The project box is the way home: the overview of the open project. */}
        <Link
          to="/"
          title={project ? project.path : "Home"}
          className="group flex w-full items-center gap-2 rounded-lg border border-border/70 bg-card px-2.5 py-2 text-left transition-colors hover:bg-accent/60"
        >
          <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-[6px] bg-gradient-to-br from-primary/80 to-primary/50 text-primary-foreground">
            <Folder className="h-3.5 w-3.5" strokeWidth={2} />
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-[12.5px] font-medium">{boxTitle}</div>
            <div className="truncate font-mono text-[10px] text-muted-foreground">{boxDetail}</div>
          </div>
          <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />
        </Link>
      </div>

      <nav className="flex-1 space-y-0.5 px-2">
        <div className="px-2 pb-1.5 pt-1 text-[10px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
          Workspace
        </div>
        {NAV.map(({ to, label, icon: Icon, badge, parts, hint }) =>
          !project ? (
            // The modules need a project; until one is open they only show.
            <div
              key={to}
              aria-disabled="true"
              title="Open a project first"
              className="flex h-9 w-full cursor-not-allowed items-center gap-2.5 rounded-lg px-2.5 text-[13px] font-medium text-muted-foreground/45"
            >
              <Icon className="h-[15px] w-[15px]" strokeWidth={1.75} />
              <span className="flex-1 text-left">{label}</span>
            </div>
          ) : (
          <div key={to}>
          <NavLink
            to={to}
            title={hint}
            className={({ isActive }) => navClass(isActive)}
          >
            {({ isActive }) => (
              <>
                <Icon
                  className={cn(
                    "h-[15px] w-[15px]",
                    isActive
                      ? "text-white"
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
                        ? "bg-white/20 text-white"
                        : "bg-muted text-muted-foreground"
                    )}
                  >
                    {badge}
                  </span>
                )}
              </>
            )}
          </NavLink>
          {parts && (pathname === to || pathname.startsWith(`${to}/`)) ? (
            <div className="mb-1 ml-[19px] mt-1 space-y-0.5 border-l border-border/80 pl-2">
              {parts.map((part) => (
                <NavLink
                  key={part.to}
                  to={part.to}
                  end={part.end}
                  className={({ isActive }) => partClass(isActive)}
                >
                  {part.label}
                </NavLink>
              ))}
            </div>
          ) : null}
          </div>
          )
        )}

        <div className="px-2 pb-1.5 pt-5 text-[10px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
          Resources
        </div>
        {RESOURCES.map(({ to, label, icon: Icon, hint }) => (
          <NavLink
            key={to}
            to={to}
            title={hint}
            className={({ isActive }) => navClass(isActive, true)}
          >
            <Icon className="h-[14px] w-[14px]" strokeWidth={1.75} />
            <span className="flex-1 text-left">{label}</span>
          </NavLink>
        ))}
        <ThemeItem />
      </nav>

      {/* The AI in use, how it is paid and its model, as GET /api/assistant
          reports them; "AI off" when the user turned it off or signed out,
          with what is saved still listed in LLM access. */}
      <button
        type="button"
        onClick={() => setKeyOpen(true)}
        title="Choose the AI of the assistant, or turn it off (optional)"
        className="m-3 rounded-xl border border-border/70 bg-card p-3 text-left transition-colors hover:bg-accent/30"
      >
        <div className="mb-2 text-[9.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
          <span className="normal-case tracking-normal">SWAT+ai</span> · LLM assistant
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
          <span
            className={cn(
              "h-1.5 w-1.5 rounded-full",
              connected && assistant?.provider !== "mock" ? "bg-emerald-500" : "bg-muted-foreground/40"
            )}
          />
          <span className="truncate">
            {connected ? "change the AI" : anySaved ? "click to choose the AI" : "click to add an API key"}
          </span>
        </div>
      </button>
    </aside>
    {keyOpen ? <AssistantKeyDialog info={assistant} onClose={() => setKeyOpen(false)} /> : null}
    {aboutOpen ? <AboutDialog onClose={() => setAboutOpen(false)} /> : null}
    </>
  );
}
