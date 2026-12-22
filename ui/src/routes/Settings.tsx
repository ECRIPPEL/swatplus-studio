import { useEffect, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { Cpu, FolderOpen, Info, KeyRound, LayoutDashboard, Monitor, Moon, Sun } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import PageHeader from "@/components/PageHeader";
import AboutDialog from "@/components/AboutDialog";
import AssistantKeyDialog from "@/components/AssistantKeyDialog";
import CalibrationOptionsPanel from "@/components/CalibrationOptionsPanel";
import RuleSettingsPanel from "@/components/RuleSettingsPanel";
import NumberField from "@/components/NumberField";
import { useTheme } from "@/components/ThemeProvider";
import { aiAvailable, useAssistantInfo } from "@/lib/assistant";
import { getComputerSettings, setParallelRuns } from "@/lib/client";
import { useProject } from "@/lib/project";
import type { ComputerSettings } from "@/lib/types";
import { cn } from "@/lib/utils";

const THEMES = [
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
  { id: "system", label: "Same as Windows", icon: Monitor },
] as const;

// The tabs of the screen; ?tab=calibration or ?tab=rules opens another one.
const TABS = [
  { id: "general", label: "General" },
  { id: "calibration", label: "Calibration · advanced options" },
  { id: "rules", label: "Setup Check rules" },
] as const;

// What the screens remember in this browser: which sections are open.
const LAYOUT_PREFIXES = ["swatplusai.section.", "swatplusai.observedStations."];

function resetLayout(): number {
  try {
    const keys = Object.keys(window.localStorage).filter((key) =>
      LAYOUT_PREFIXES.some((prefix) => key.startsWith(prefix))
    );
    keys.forEach((key) => window.localStorage.removeItem(key));
    return keys.length;
  } catch {
    return 0;
  }
}

function Setting({
  icon: Icon,
  title,
  desc,
  children,
}: {
  icon: typeof Sun;
  title: string;
  desc: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-3 py-4">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground">
        <Icon className="h-4 w-4" />
      </div>
      <div className="min-w-[220px] flex-1">
        <div className="text-[13.5px] font-medium">{title}</div>
        <div className="mt-0.5 text-[12px] leading-relaxed text-muted-foreground">{desc}</div>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">{children}</div>
    </div>
  );
}

// How many SWAT+ runs go at once: 4 unless changed, at most this computer's logical cores.
function ParallelRuns() {
  const [settings, setSettings] = useState<ComputerSettings | null>(null);
  const [value, setValue] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getComputerSettings().then(
      (s) => {
        setSettings(s);
        setValue(s.parallelRuns);
      },
      (err: unknown) => setError(err instanceof Error ? err.message : String(err))
    );
  }, []);

  // Kept a moment after the last change, as the Run screen keeps its choices.
  useEffect(() => {
    if (!settings || value === null || value === settings.parallelRuns) return;
    if (!Number.isInteger(value) || value < 1 || value > settings.cores) return;
    const timer = window.setTimeout(() => {
      setParallelRuns(value).then(
        (s) => {
          setSettings(s);
          setError(null);
        },
        (err: unknown) => setError(err instanceof Error ? err.message : String(err))
      );
    }, 400);
    return () => window.clearTimeout(timer);
  }, [settings, value]);

  const cores = settings?.cores ?? null;
  return (
    <Setting
      icon={Cpu}
      title="Parallel runs"
      desc={
        <>
          How many SWAT+ runs go at once in a sensitivity analysis, a calibration block or a
          validation. {settings?.standardParallelRuns ?? 4} by default
          {cores ? `; this computer has ${cores} logical cores, the most it can run at once` : ""}.
          More at once finish sooner but leave less of the computer for other work. A block
          already running keeps its number until it ends.
          {error ? <span className="mt-1 block text-destructive">{error}</span> : null}
        </>
      }
    >
      {settings && value !== null ? (
        <>
          <NumberField
            integer
            value={value}
            onChange={(v) => setValue(Math.min(settings.cores, Math.max(1, Math.round(v))))}
            label="Parallel runs"
            title={`1 to ${settings.cores}`}
            className="h-8 w-[72px] text-[12.5px]"
          />
          <span className="text-[12px] text-muted-foreground">of {settings.cores}</span>
          {value !== settings.standardParallelRuns ? (
            <Button size="sm" variant="outline" onClick={() => setValue(settings.standardParallelRuns)}>
              Default ({settings.standardParallelRuns})
            </Button>
          ) : null}
        </>
      ) : (
        <span className="text-[12px] text-muted-foreground">…</span>
      )}
    </Setting>
  );
}

export default function Settings() {
  const { theme, setTheme } = useTheme();
  const { project, requestOpen } = useProject();
  const assistant = useAssistantInfo();
  const [keyOpen, setKeyOpen] = useState(false);
  const [aboutOpen, setAboutOpen] = useState(false);
  const [layoutReset, setLayoutReset] = useState(false);
  const aiOn = aiAvailable(assistant);
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab");
  const tab = asked === "calibration" || asked === "rules" ? asked : "general";

  return (
    <div className="mx-auto max-w-[860px] space-y-6">
      <PageHeader
        overline="Resources"
        title="Settings"
        desc={
          tab === "general"
            ? "A few choices about how the app looks and works on this computer. Nothing here changes your SWAT+ project."
            : tab === "rules"
              ? "Turn each rule of the Setup Check on or off, and change the limits of the rules that test a value against a range. The defaults are a starting point: an unusual basin or a modified SWAT+ may need others."
              : "How a calibration searches for parameter values: runs, sampling, sensitivity analysis, when a run is accepted and how the ranges narrow. The standard method needs no change here."
        }
      />

      <div className="flex gap-1 border-b border-border/70">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setParams(t.id === "general" ? {} : { tab: t.id }, { replace: true })}
            aria-pressed={tab === t.id}
            className={cn(
              "-mb-px border-b-2 px-3 pb-2 pt-1 text-[13px] font-medium transition-colors",
              tab === t.id
                ? "border-foreground text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "calibration" ? <CalibrationOptionsPanel /> : null}
      {tab === "rules" ? <RuleSettingsPanel /> : null}

      <Card className={cn("shadow-card", tab !== "general" && "hidden")}>
        <CardContent className="divide-y divide-border/60 px-5 py-1">
          <Setting
            icon={Sun}
            title="Appearance"
            desc="Light or dark colours for the whole app."
          >
            {THEMES.map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                onClick={() => setTheme(id)}
                aria-pressed={theme === id}
                className={cn(
                  "inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-[12.5px] font-medium transition-colors",
                  theme === id
                    ? "border-foreground bg-foreground text-background"
                    : "border-border/70 bg-card text-muted-foreground hover:text-foreground"
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            ))}
          </Setting>

          <Setting
            icon={FolderOpen}
            title="Project"
            desc={
              project ? (
                <>
                  <span className="break-all font-mono text-[11.5px]">{project.path}</span>
                  <br />
                  SWAT+ai keeps its own files (observed data, run log, results cache) in the
                  project&apos;s <span className="font-mono text-[11.5px]">swatplusai</span>{" "}
                  folder, next to the SWAT+ files.
                </>
              ) : (
                "No project is open. Open a SWAT+ Editor project folder or its TxtInOut folder."
              )
            }
          >
            <Button size="sm" variant="outline" onClick={requestOpen}>
              {project ? "Open another project" : "Open a project"}
            </Button>
          </Setting>

          <ParallelRuns />

          <Setting
            icon={KeyRound}
            title="AI assistant (optional)"
            desc={
              aiOn
                ? "An API key is set: the assistant can explain findings in plain language. The key is kept in this computer's credential store, not in the project."
                : "The checks, runs, calibration and plots all work without it. With an API key (Anthropic or OpenAI), the assistant can also explain findings in plain language."
            }
          >
            <Button size="sm" variant="outline" onClick={() => setKeyOpen(true)}>
              {aiOn ? "Change the API key" : "Add an API key"}
            </Button>
          </Setting>

          <Setting
            icon={LayoutDashboard}
            title="Screen layout"
            desc="The screens remember which sections you opened or closed. Reset to show them as on first use."
          >
            <Button
              size="sm"
              variant="outline"
              disabled={layoutReset}
              onClick={() => {
                resetLayout();
                setLayoutReset(true);
              }}
            >
              {layoutReset ? "Layout reset" : "Reset the layout"}
            </Button>
          </Setting>

          <Setting
            icon={Info}
            title="About SWAT+ai"
            desc="Version, author, licence, and where to find the source code or report a problem."
          >
            <Button size="sm" variant="outline" onClick={() => setAboutOpen(true)}>
              About
            </Button>
          </Setting>
        </CardContent>
      </Card>

      {keyOpen ? <AssistantKeyDialog info={assistant} onClose={() => setKeyOpen(false)} /> : null}
      {aboutOpen ? <AboutDialog onClose={() => setAboutOpen(false)} /> : null}
    </div>
  );
}
