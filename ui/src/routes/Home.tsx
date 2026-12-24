import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { Check, ChevronLeft, ChevronRight, FolderOpen, Pencil, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import PageHeader from "@/components/PageHeader";
import WorldMiniMap from "@/components/WorldMiniMap";
import BasinNetwork from "@/components/BasinNetwork";
import LanduseDonut from "@/components/LanduseDonut";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import ObservedEtCard from "@/components/ObservedEtCard";
import ObservedStationsCard from "@/components/ObservedStationsCard";
import {
  getBasinNetwork,
  getLanduse,
  getObservedStations,
  getProject,
  getSoils,
} from "@/lib/client";
import type { LanduseClass, ObservedStations } from "@/lib/types";
import { useProject } from "@/lib/project";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import type { EndpointState } from "@/lib/useEndpoint";
import { formatNumber } from "@/lib/utils";

export default function Home() {
  const { requestOpen, project: opened, rename } = useProject();
  const projectState = useEndpoint(getProject);
  const landuseState = useEndpoint(getLanduse);
  const soilsState = useEndpoint(getSoils);
  const project = dataOf(projectState);
  const projectLoading = projectState.status === "loading";
  // The observed data of the project: imported and paired here, used by
  // the Evaluation and Calibration screens (their links open /#observed).
  const observedState = useEndpoint(getObservedStations);
  // The basin drawn from its channels (the world map when the project has no
  // coordinates); drawn again when the observed stations change.
  const [observedVersion, setObservedVersion] = useState(0);
  const network = dataOf(
    useEndpoint(getBasinNetwork, String(observedVersion), { keepPrevious: true })
  );
  const [mapView, setMapView] = useState<"network" | "world">("network");
  const showNetwork = network !== null && mapView === "network";
  const [observed, setObserved] = useState<ObservedStations | null>(null);
  const { hash } = useLocation();
  useEffect(() => {
    if (hash === "#observed") {
      document.getElementById("observed")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [hash]);

  return (
    <div className="mx-auto max-w-[1280px] space-y-7">
      <PageHeader
        overline="Project overview"
        title={
          opened ? (
            <span className="inline-flex items-baseline gap-2">
              <ProjectTitle name={opened.name} onRename={rename} />
              {/* Which SWAT+ Studio project of the folder ("Restart project"): not part of the name. */}
              {(opened.subprojects ?? 1) > 1 ? (
                <span
                  className="text-[15px] font-normal tracking-normal text-muted-foreground"
                  title={`SWAT+ Studio project ${opened.subproject ?? 1} of ${opened.subprojects} in this folder`}
                >
                  v{opened.subproject ?? 1}
                </span>
              ) : null}
            </span>
          ) : (
            project?.name ??
            (projectLoading ? <Skeleton className="h-8 w-48" /> : "Project unavailable")
          )
        }
        desc={
          project ? (
            <>
              {[
                project.climate,
                `${formatNumber(project.areaKm2, 1)} km²`,
                `${formatNumber(project.hrus, 0)} HRUs`,
              ]
                .filter(Boolean)
                .join(" · ")}
              {project.outfallChannel ? (
                <>
                  {" "}
                  · outfall{" "}
                  <span className="font-mono text-[12px]">{project.outfallChannel}</span>
                </>
              ) : null}
            </>
          ) : projectLoading ? (
            <Skeleton className="h-4 w-80" />
          ) : (
            "The project summary could not be loaded; see the cards below."
          )
        }
        actions={
          <Button variant="outline" size="sm" className="gap-1.5" onClick={requestOpen}>
            <FolderOpen className="h-3.5 w-3.5" />
            Open new project
          </Button>
        }
      />

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <Card className="flex flex-col shadow-card lg:col-span-2">
          <CardContent className="flex flex-1 flex-col p-5">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
                {showNetwork ? "River network" : "Basin location"}
              </div>
              {network ? (
                <div className="flex rounded-md border p-0.5 text-[11.5px]" role="group" aria-label="Map">
                  {(["network", "world"] as const).map((view) => (
                    <button
                      key={view}
                      type="button"
                      onClick={() => setMapView(view)}
                      aria-pressed={mapView === view}
                      className={
                        mapView === view
                          ? "rounded bg-muted px-2 py-0.5 font-medium"
                          : "px-2 py-0.5 text-muted-foreground hover:text-foreground"
                      }
                    >
                      {view === "network" ? "Rivers" : "World"}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
            {showNetwork && network ? (
              <BasinNetwork network={network} />
            ) : project ? (
              <WorldMiniMap
                lat={project.outletLat}
                lon={project.outletLon}
                label={`${project.outletLat.toFixed(2)}°, ${project.outletLon.toFixed(
                  2
                )}° · ${project.biome}`}
              />
            ) : (
              <EndpointPlaceholder
                state={projectState}
                label="Basin location"
                className="h-[260px]"
                skeleton={<Skeleton className="h-[260px] w-full" />}
              />
            )}
          </CardContent>
        </Card>

        <CompositionCard landuseState={landuseState} soilsState={soilsState} />
      </div>

      <Card className="shadow-card">
        <CardContent className="flex flex-wrap items-center gap-x-10 gap-y-4 p-5">
          <Stat label="Sub-basins" value={project?.subbasins} loading={projectLoading} />
          <Stat label="HRUs" value={project?.hrus} loading={projectLoading} />
          <Stat label="Channels" value={project?.channels} loading={projectLoading} />
          <Stat
            label="Weather stations"
            value={project?.weatherStations}
            loading={projectLoading}
          />
          <Stat
            label="Model version"
            value={project?.modelVersion}
            loading={projectLoading}
            wide
          />
        </CardContent>
      </Card>

      <section id="observed" className="scroll-mt-4 space-y-4">
        <ObservedStationsCard
          observed={observed ?? dataOf(observedState)}
          onChange={(next) => {
            setObserved(next);
            setObservedVersion((v) => v + 1);
          }}
        />
        <ObservedEtCard />
      </section>
    </div>
  );
}

/** The project's name, with a pencil to change it. */
function ProjectTitle({ name, onRename }: { name: string; onRename: (name: string) => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(name);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setError(null);
    try {
      await onRename(draft);
      setEditing(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  if (!editing) {
    return (
      <span className="group inline-flex items-center gap-2">
        {name}
        <button
          type="button"
          onClick={() => {
            setDraft(name);
            setEditing(true);
          }}
          title="Rename the project"
          aria-label="Rename the project"
          className="rounded-md p-1 text-muted-foreground opacity-60 transition-opacity hover:bg-muted hover:text-foreground group-hover:opacity-100"
        >
          <Pencil className="h-4 w-4" />
        </button>
      </span>
    );
  }
  return (
    <form
      className="flex flex-wrap items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (draft.trim()) void save();
      }}
    >
      <input
        autoFocus
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") setEditing(false);
        }}
        maxLength={80}
        aria-label="Project name"
        className="h-10 w-[min(420px,70vw)] rounded-md border border-input bg-background px-2.5 text-[22px] font-semibold tracking-tight outline-none focus:border-primary/50 focus:ring-2 focus:ring-primary/20"
      />
      <Button type="submit" size="icon" className="h-9 w-9" title="Save the name" disabled={!draft.trim()}>
        <Check className="h-4 w-4" />
      </Button>
      <Button type="button" size="icon" variant="outline" className="h-9 w-9" title="Cancel" onClick={() => setEditing(false)}>
        <X className="h-4 w-4" />
      </Button>
      {error ? <span className="text-[12px] font-normal text-destructive">{error}</span> : null}
    </form>
  );
}

// The basin's area by land use or by soil; the arrows flip between them.
const COMPOSITIONS = [
  { title: "Land use distribution", label: "Land use" },
  { title: "Soil distribution", label: "Soil" },
] as const;

function CompositionCard({
  landuseState,
  soilsState,
}: {
  landuseState: EndpointState<LanduseClass[]>;
  soilsState: EndpointState<LanduseClass[]>;
}) {
  const [shown, setShown] = useState(0);
  const state = shown === 0 ? landuseState : soilsState;
  const data = dataOf(state);
  const { title, label } = COMPOSITIONS[shown];
  const flip = (step: number) =>
    setShown((i) => (i + step + COMPOSITIONS.length) % COMPOSITIONS.length);
  return (
    <Card className="shadow-card">
      <CardContent className="p-5">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div className="text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
            {title}
          </div>
          <div className="flex items-center gap-0.5">
            <span className="mr-1 font-mono text-[10px] text-muted-foreground">
              {shown + 1}/{COMPOSITIONS.length}
            </span>
            <Button
              variant="ghost"
              size="icon"
              className="h-6 w-6"
              title={`Show ${COMPOSITIONS[(shown + 1) % COMPOSITIONS.length].label.toLowerCase()}`}
              onClick={() => flip(-1)}
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="h-6 w-6"
              title={`Show ${COMPOSITIONS[(shown + 1) % COMPOSITIONS.length].label.toLowerCase()}`}
              onClick={() => flip(1)}
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
        {data ? (
          <LanduseDonut data={data} />
        ) : (
          <EndpointPlaceholder
            state={state}
            label={label}
            className="h-[200px]"
            skeleton={<Skeleton className="h-[200px] w-full" />}
          />
        )}
      </CardContent>
    </Card>
  );
}

function Stat({
  label,
  value,
  loading,
  wide,
}: {
  label: string;
  value: number | string | undefined;
  /** Skeleton while true; "n/a" when the value never arrived. */
  loading: boolean;
  wide?: boolean;
}) {
  return (
    <div className={wide ? "min-w-[180px]" : ""}>
      <div className="text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
        {label}
      </div>
      <div className="mt-1 text-[15px] font-semibold tabular-nums">
        {value ??
          (loading ? (
            <Skeleton className="h-5 w-16" />
          ) : (
            <span className="text-muted-foreground">n/a</span>
          ))}
      </div>
    </div>
  );
}
