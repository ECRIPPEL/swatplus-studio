// The open project and the "open another project" flow.
//
// The app starts with the project the server has open (the last one used),
// or none. Clicking the project box in the sidebar asks to confirm, then the
// Windows folder dialog asks for the folder, and the server reads it. Every
// screen is mounted again under a new `version` once a project opens, so
// each one fetches the new project's data.

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import OpenProjectDialog from "@/components/OpenProjectDialog";
import ProjectNameDialog from "@/components/ProjectNameDialog";
import { getProject, openProject, pickProjectFolder, setProjectName } from "@/lib/client";
import type { ProjectMeta } from "@/lib/types";

export type OpenStep =
  | { step: "closed" }
  | { step: "confirm" }
  | { step: "picking" }
  | { step: "opening"; path: string }
  | { step: "failed"; path: string; message: string };

type ProjectState =
  | { status: "loading" }
  | { status: "none" }
  | { status: "open"; project: ProjectMeta }
  | { status: "error"; message: string };

interface ProjectContextValue {
  state: ProjectState;
  project: ProjectMeta | null;
  /** Bumped on every project opened; screens remount under it. */
  version: number;
  openStep: OpenStep;
  /** Start the flow: confirm, choose the folder, read it. */
  requestOpen: () => void;
  /** Keep the name the user gives the open project. */
  rename: (name: string) => Promise<void>;
}

const ProjectContext = createContext<ProjectContextValue | null>(null);

export function ProjectProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<ProjectState>({ status: "loading" });
  const [version, setVersion] = useState(0);
  const [openStep, setOpenStep] = useState<OpenStep>({ step: "closed" });

  useEffect(() => {
    getProject().then(
      (project) => setState(project ? { status: "open", project } : { status: "none" }),
      (err: unknown) =>
        setState({ status: "error", message: err instanceof Error ? err.message : String(err) })
    );
  }, []);

  const requestOpen = useCallback(() => setOpenStep({ step: "confirm" }), []);
  const rename = useCallback(async (name: string) => {
    const project = await setProjectName(name);
    setState({ status: "open", project });
  }, []);
  const cancel = useCallback(() => setOpenStep({ step: "closed" }), []);

  const chooseFolder = useCallback(async () => {
    setOpenStep({ step: "picking" });
    let path: string | null;
    try {
      path = await pickProjectFolder();
    } catch (err) {
      setOpenStep({ step: "failed", path: "", message: err instanceof Error ? err.message : String(err) });
      return;
    }
    if (!path) {
      setOpenStep({ step: "closed" });
      return;
    }
    setOpenStep({ step: "opening", path });
    try {
      const project = await openProject(path);
      setState({ status: "open", project });
      setVersion((v) => v + 1);
      setOpenStep({ step: "closed" });
    } catch (err) {
      setOpenStep({ step: "failed", path, message: err instanceof Error ? err.message : String(err) });
    }
  }, []);

  const value = useMemo<ProjectContextValue>(
    () => ({
      state,
      project: state.status === "open" ? state.project : null,
      version,
      openStep,
      requestOpen,
      rename,
    }),
    [state, version, openStep, requestOpen, rename]
  );

  return (
    <ProjectContext.Provider value={value}>
      {children}
      <OpenProjectDialog
        step={openStep}
        current={value.project}
        onChooseFolder={() => void chooseFolder()}
        onCancel={cancel}
      />
      {/* The first time a project opens, its name (the folder is often just TxtInOut). */}
      {state.status === "open" && state.project.named === false && openStep.step === "closed" ? (
        <ProjectNameDialog key={state.project.path} project={state.project} onSave={rename} />
      ) : null}
    </ProjectContext.Provider>
  );
}

export function useProject(): ProjectContextValue {
  const value = useContext(ProjectContext);
  if (value === null) throw new Error("useProject outside ProjectProvider");
  return value;
}
