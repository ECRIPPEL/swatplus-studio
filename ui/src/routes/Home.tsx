import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import {
  ArrowRight,
  BarChart3,
  ChevronLeft,
  ChevronRight,
  Droplets,
  FolderOpen,
  Play,
  Sliders,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import PageHeader from "@/components/PageHeader";
import WorldMiniMap from "@/components/WorldMiniMap";
import LanduseDonut from "@/components/LanduseDonut";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import ObservedStationsCard from "@/components/ObservedStationsCard";
import {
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

// The usual order of work, one screen each (the sidebar's order).
const STEPS = [
  {
    to: "/setup",
    title: "Check the setup",
    icon: Droplets,
    desc: "Look for problems in the input files before spending time on a run.",
  },
  {
    to: "/run",
    title: "Run SWAT+",
    icon: Play,
    desc: "Choose the period and the outputs, then run the model from here.",
  },
  {
    to: "/calibration",
    title: "Calibrate",
    icon: Sliders,
    desc: "Choose the criteria and parameters, then calibrate one scale at a time.",
  },
  {
    to: "/evaluation",
    title: "Evaluate",
    icon: BarChart3,
    desc: "See the water and nutrient balance and compare with observed flow.",
  },
] as const;

export default function Home() {
  const { requestOpen } = useProject();
  const projectState = useEndpoint(getProject);
  const landuseState = useEndpoint(getLanduse);
  const soilsState = useEndpoint(getSoils);
  const project = dataOf(projectState);
  const projectLoading = projectState.status === "loading";
  // The observed data of the project: imported and paired here, used by
  // the Evaluation and Calibration screens (their links open /#observed).
  const observedState = useEndpoint(getObservedStations);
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
          project?.name ??
          (projectLoading ? <Skeleton className="h-8 w-48" /> : "Project unavailable")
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
          <div className="flex gap-2">
            <Button variant="outline" size="sm" className="gap-1.5" onClick={requestOpen}>
              <FolderOpen className="h-3.5 w-3.5" />
              Open new project
            </Button>
            <Button asChild size="sm" className="gap-1.5">
              <Link to="/setup">
                Check the setup
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
          </div>
        }
      />

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <Card className="shadow-card lg:col-span-2">
          <CardContent className="p-5">
            <div className="mb-3 text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
              Basin location
            </div>
            {project ? (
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
          <Stat
            label="Warmup"
            value={project ? `${project.warmupYears} yr` : undefined}
            loading={projectLoading}
          />
        </CardContent>
      </Card>

      <section id="observed" className="scroll-mt-4">
        <ObservedStationsCard
          observed={observed ?? dataOf(observedState)}
          onChange={setObserved}
        />
      </section>

      <div>
        <div className="mb-3 text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
          What to do with this project
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {STEPS.map((step, i) => (
            <Link
              key={step.to}
              to={step.to}
              className="group rounded-xl border border-border/70 bg-card p-4 shadow-card transition-colors hover:border-primary/40 hover:bg-accent/30"
            >
              <div className="flex items-center gap-2.5">
                <span className="flex h-6 w-6 items-center justify-center rounded-full bg-muted font-mono text-[11px] font-semibold text-muted-foreground group-hover:bg-primary group-hover:text-primary-foreground">
                  {i + 1}
                </span>
                <step.icon className="h-4 w-4 text-muted-foreground" strokeWidth={1.75} />
                <span className="text-[13.5px] font-semibold">{step.title}</span>
                <ArrowRight className="ml-auto h-3.5 w-3.5 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100" />
              </div>
              <p className="mt-2 text-[12px] leading-relaxed text-muted-foreground">{step.desc}</p>
            </Link>
          ))}
        </div>
      </div>
    </div>
  );
}

// The basin's area by land use or by soil; the arrows flip between them.
const COMPOSITIONS = [
  { title: "Land use composition", label: "Land use" },
  { title: "Soil composition", label: "Soil" },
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
