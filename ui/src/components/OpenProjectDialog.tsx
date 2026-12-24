import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { FolderOpen, Layers, Loader2, RotateCcw, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { OpenStep } from "@/lib/project";
import type { ProjectMeta, Subproject } from "@/lib/types";

// The modal of the "open another project" flow: the confirmation (with
// "Restart project", which starts the open project again from zero in a
// new SWAT+ Studio project of its folder), the wait while the Windows folder
// dialog is open and while the project is read, the choice among the
// SWAT+ Studio projects of a folder that has several, and the reason when a
// folder cannot be opened.

export default function OpenProjectDialog({
  step,
  current,
  onChooseFolder,
  onChoose,
  onRestart,
  onConfirmRestart,
  onCancel,
}: {
  step: OpenStep;
  current: ProjectMeta | null;
  onChooseFolder: () => void;
  onChoose: (path: string, subproject: number) => void;
  onRestart: () => void;
  onConfirmRestart: () => void;
  onCancel: () => void;
}) {
  const cancellable = ["confirm", "failed", "choosing", "restart"].includes(step.step);

  useEffect(() => {
    if (!cancellable) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [cancellable, onCancel]);

  if (step.step === "closed") return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 backdrop-blur-sm"
      onMouseDown={(e) => {
        if (cancellable && e.target === e.currentTarget) onCancel();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="open-project-title"
        className="w-[420px] max-w-[calc(100vw-32px)] rounded-xl border border-border/70 bg-card p-5 shadow-card"
      >
        {step.step === "confirm" ? (
          <>
            <Title icon={<FolderOpen className="h-4 w-4" />}>
              {current ? "Open another project?" : "Open a project"}
            </Title>
            <p className="mt-2 text-[13px] text-muted-foreground">
              {current ? (
                <>
                  SWAT+ Studio will close <span className="font-medium text-foreground">{current.name}</span>{" "}
                  and read the folder you choose next.
                </>
              ) : (
                "Choose the SWAT+ project folder in the next window."
              )}{" "}
              A SWAT+ Editor project folder or its TxtInOut folder both work.
            </p>
            <div className="mt-5 flex items-center justify-between gap-2">
              {current ? (
                <Button
                  variant="outline"
                  size="sm"
                  className="gap-1.5 border-destructive/50 text-destructive hover:bg-destructive/10 hover:text-destructive"
                  onClick={onRestart}
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  Restart project
                </Button>
              ) : (
                <span />
              )}
              <div className="flex gap-2">
                <Button variant="outline" size="sm" onClick={onCancel}>
                  Cancel
                </Button>
                <Button size="sm" onClick={onChooseFolder} autoFocus>
                  Choose folder
                </Button>
              </div>
            </div>
          </>
        ) : step.step === "restart" ? (
          <>
            <Title icon={<RotateCcw className="h-4 w-4 text-destructive" />}>Restart project?</Title>
            <p className="mt-2 text-[13px] text-muted-foreground">
              A new SWAT+ Studio project will be created in the current TxtInOut folder.
            </p>
            <Actions>
              <Button variant="outline" size="sm" onClick={onCancel}>
                Cancel
              </Button>
              <Button variant="destructive" size="sm" onClick={onConfirmRestart} autoFocus>
                OK
              </Button>
            </Actions>
          </>
        ) : step.step === "restarting" ? (
          <Waiting title="Starting the new SWAT+ Studio project">
            The input files go back to their original copies.
          </Waiting>
        ) : step.step === "choosing" ? (
          <ChooseSubproject
            path={step.path}
            subprojects={step.subprojects}
            onOpen={(n) => onChoose(step.path, n)}
            onCancel={onCancel}
          />
        ) : step.step === "picking" ? (
          <Waiting title="Choose the project folder">
            The Windows folder dialog is open.
          </Waiting>
        ) : step.step === "opening" ? (
          <Waiting title="Reading the project">
            <span className="break-all font-mono text-[12px]">{step.path}</span>
            <br />A large basin takes a few seconds.
          </Waiting>
        ) : (
          <>
            <Title icon={<TriangleAlert className="h-4 w-4 text-destructive" />}>
              This folder cannot be opened
            </Title>
            {step.path ? (
              <p className="mt-2 break-all font-mono text-[12px] text-muted-foreground">{step.path}</p>
            ) : null}
            <p className="mt-2 text-[13px]">{step.message}</p>
            <Actions>
              <Button variant="outline" size="sm" onClick={onCancel}>
                Cancel
              </Button>
              <Button size="sm" onClick={onChooseFolder} autoFocus>
                Choose another folder
              </Button>
            </Actions>
          </>
        )}
      </div>
    </div>
  );
}

/** "v2 · opened 2026-12-15 · 1 run": what a SWAT+ Studio project of the folder holds. */
function subprojectLine(s: Subproject): string {
  const parts = [`v${s.number}`];
  if (s.lastOpened) parts.push(`opened ${s.lastOpened.slice(0, 10)}`);
  if (s.runs) parts.push(`${s.runs} ${s.runs === 1 ? "run" : "runs"}`);
  if (s.calibrations) parts.push(`${s.calibrations} ${s.calibrations === 1 ? "calibration" : "calibrations"}`);
  return parts.join(" · ");
}

function ChooseSubproject({
  path,
  subprojects,
  onOpen,
  onCancel,
}: {
  path: string;
  subprojects: Subproject[];
  onOpen: (subproject: number) => void;
  onCancel: () => void;
}) {
  // The one opened last comes chosen.
  const latest = [...subprojects].sort((a, b) => (b.lastOpened ?? "").localeCompare(a.lastOpened ?? ""))[0];
  const [chosen, setChosen] = useState(latest?.number ?? 1);
  return (
    <>
      <Title icon={<Layers className="h-4 w-4" />}>Which SWAT+ Studio project?</Title>
      <p className="mt-2 text-[13px] text-muted-foreground">
        This folder has {subprojects.length} SWAT+ Studio projects.
      </p>
      <p className="mt-1 break-all font-mono text-[11.5px] text-muted-foreground">{path}</p>
      <div className="mt-3 space-y-1.5" role="radiogroup" aria-label="SWAT+ Studio project">
        {[...subprojects].reverse().map((s) => (
          <label
            key={s.number}
            className="flex cursor-pointer items-center gap-2.5 rounded-md border border-border/70 px-3 py-2 text-[13px] hover:bg-accent/50"
          >
            <input
              type="radio"
              name="subproject"
              className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
              checked={chosen === s.number}
              onChange={() => setChosen(s.number)}
            />
            {subprojectLine(s)}
          </label>
        ))}
      </div>
      <Actions>
        <Button variant="outline" size="sm" onClick={onCancel}>
          Cancel
        </Button>
        <Button size="sm" onClick={() => onOpen(chosen)} autoFocus>
          Open
        </Button>
      </Actions>
    </>
  );
}

function Title({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <div id="open-project-title" className="flex items-center gap-2 text-[15px] font-semibold tracking-tight">
      {icon}
      {children}
    </div>
  );
}

function Actions({ children }: { children: ReactNode }) {
  return <div className="mt-5 flex justify-end gap-2">{children}</div>;
}

function Waiting({ title, children }: { title: string; children: ReactNode }) {
  return (
    <>
      <Title icon={<Loader2 className="h-4 w-4 animate-spin" />}>{title}</Title>
      <p className="mt-2 text-[13px] text-muted-foreground">{children}</p>
    </>
  );
}
