import { useEffect, useRef, useState } from "react";
import { Loader2, Tag } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { ProjectMeta } from "@/lib/types";

// The first time a project is opened, its name: SWAT+ Studio suggests one (the
// project's folder, or the folder above a TxtInOut folder, since every
// SWAT+ project has one called TxtInOut) and the user keeps it or types
// another. Either way the project counts as named and is not asked again;
// the name can be changed later on Home.

export default function ProjectNameDialog({
  project,
  onSave,
}: {
  project: ProjectMeta;
  onSave: (name: string) => Promise<void>;
}) {
  const [name, setName] = useState(project.name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current?.select(), []);

  const save = async (value: string) => {
    setBusy(true);
    setError(null);
    try {
      await onSave(value);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 backdrop-blur-sm">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="project-name-title"
        className="w-[460px] max-w-[calc(100vw-32px)] rounded-xl border border-border/70 bg-card p-5 shadow-card"
      >
        <div id="project-name-title" className="flex items-center gap-2 text-[15px] font-semibold">
          <Tag className="h-4 w-4 text-primary" />
          Name this project
        </div>
        <p className="mt-2 text-[12.5px] leading-relaxed text-muted-foreground">
          SWAT+ Studio shows this name on every screen. You can change it later on Home.
        </p>
        <form
          className="mt-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) void save(name);
          }}
        >
          <input
            ref={input}
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={80}
            aria-label="Project name"
            disabled={busy}
            className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-[13px] outline-none focus:border-primary/50 focus:ring-2 focus:ring-primary/20"
          />
          <div className="mt-1.5 truncate font-mono text-[11px] text-muted-foreground" title={project.path}>
            {project.path}
          </div>
          {error ? <p className="mt-2 text-[12px] text-destructive">{error}</p> : null}
          <div className="mt-4 flex justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => void save(project.name)}
            >
              Keep “{project.name}”
            </Button>
            <Button type="submit" size="sm" className="gap-1.5" disabled={busy || !name.trim()}>
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
              Save
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
