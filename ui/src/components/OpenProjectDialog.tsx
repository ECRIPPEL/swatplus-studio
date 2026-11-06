import { useEffect } from "react";
import type { ReactNode } from "react";
import { FolderOpen, Loader2, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { OpenStep } from "@/lib/project";
import type { ProjectMeta } from "@/lib/types";

// The modal of the "open another project" flow: the confirmation, the wait
// while the Windows folder dialog is open and while the project is read,
// and the reason when a folder cannot be opened.

export default function OpenProjectDialog({
  step,
  current,
  onChooseFolder,
  onCancel,
}: {
  step: OpenStep;
  current: ProjectMeta | null;
  onChooseFolder: () => void;
  onCancel: () => void;
}) {
  const cancellable = step.step === "confirm" || step.step === "failed";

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
                  SWAT+ai will close <span className="font-medium text-foreground">{current.name}</span>{" "}
                  and read the folder you choose next.
                </>
              ) : (
                "Choose the SWAT+ project folder in the next window."
              )}{" "}
              A SWAT+ Editor project folder or its TxtInOut folder both work.
            </p>
            <Actions>
              <Button variant="outline" size="sm" onClick={onCancel}>
                Cancel
              </Button>
              <Button size="sm" onClick={onChooseFolder} autoFocus>
                Choose folder
              </Button>
            </Actions>
          </>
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
