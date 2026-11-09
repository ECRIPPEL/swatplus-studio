import { useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Droplets,
  FolderOpen,
  Info,
  TrendingUp,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import PageHeader from "@/components/PageHeader";
import WorldMiniMap from "@/components/WorldMiniMap";
import LanduseDonut from "@/components/LanduseDonut";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import {
  getLanduse,
  getProject,
  getRecentActivity,
  getSoils,
} from "@/lib/client";
import type { ActivityEntry, LanduseClass } from "@/lib/types";
import { useProject } from "@/lib/project";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import type { EndpointState } from "@/lib/useEndpoint";
import { formatNumber } from "@/lib/utils";

export default function Home() {
  const { requestOpen } = useProject();
  const projectState = useEndpoint(getProject);
  const landuseState = useEndpoint(getLanduse);
  const soilsState = useEndpoint(getSoils);
  const activityState = useEndpoint(getRecentActivity);
  const project = dataOf(projectState);
  const activity = dataOf(activityState);
  const projectLoading = projectState.status === "loading";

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
                Start analysis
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

      <div>
        <div className="mb-3 text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
          Recent activity
        </div>
        <Card className="shadow-card">
          <CardContent className="space-y-1 p-3">
            {activity ? (
              activity.map((a) => <ActivityRow key={a.id} a={a} />)
            ) : (
              <EndpointPlaceholder
                state={activityState}
                label="Recent activity"
                skeleton={
                  <>
                    <Skeleton className="h-12 w-full" />
                    <Skeleton className="h-12 w-full" />
                    <Skeleton className="h-12 w-full" />
                  </>
                }
              />
            )}
          </CardContent>
        </Card>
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

function ActivityRow({ a }: { a: ActivityEntry }) {
  const iconMap = {
    setup: Droplets,
    calibration: Activity,
    evaluation: TrendingUp,
    chat: Info,
  } as const;
  const Icon = iconMap[a.kind];
  return (
    <div className="flex items-start gap-3 rounded-md px-2 py-1.5 hover:bg-accent">
      <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
        <Icon className="h-3.5 w-3.5" />
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-[13px] leading-snug">{a.summary}</div>
        <div className="text-[11px] text-muted-foreground">
          {new Date(a.timestamp).toLocaleString("en-US", {
            month: "short",
            day: "numeric",
            hour: "numeric",
            minute: "2-digit",
          })}
        </div>
      </div>
    </div>
  );
}
