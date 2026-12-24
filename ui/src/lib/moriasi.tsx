import { Badge } from "@/components/ui/badge";

/**
 * Moriasi et al. (2015) performance ratings for streamflow.
 *
 * Mirrors `swatplus_studio.metrics.classify` (Table 6 thresholds), which is the
 * source of truth: keep the two in sync until the API serves the rating
 * directly. KGE has no Moriasi 2015 threshold, so it is shown but not rated.
 */

export type MetricKind = "nse" | "kge" | "pbias" | "r2";
export type MoriasiClass = "unsatisfactory" | "satisfactory" | "good" | "very_good";

type RatedKind = Exclude<MetricKind, "kge">;

/** (very_good, good, satisfactory) bounds. PBIAS is compared on |value|. */
const THRESHOLDS: Record<RatedKind, readonly [number, number, number]> = {
  nse: [0.8, 0.7, 0.5],
  r2: [0.85, 0.75, 0.6],
  pbias: [5, 10, 15],
};

const RANK: Record<MoriasiClass, number> = {
  unsatisfactory: 0,
  satisfactory: 1,
  good: 2,
  very_good: 3,
};

export function isRated(kind: MetricKind): kind is RatedKind {
  return kind !== "kge";
}

export function thresholdsFor(kind: RatedKind): readonly [number, number, number] {
  return THRESHOLDS[kind];
}

export function classify(value: number, kind: MetricKind): MoriasiClass | null {
  if (!isRated(kind) || !Number.isFinite(value)) return null;
  const [vg, good, sat] = THRESHOLDS[kind];
  if (kind === "pbias") {
    const a = Math.abs(value);
    if (a < vg) return "very_good";
    if (a < good) return "good";
    if (a < sat) return "satisfactory";
    return "unsatisfactory";
  }
  if (value > vg) return "very_good";
  if (value > good) return "good";
  if (value > sat) return "satisfactory";
  return "unsatisfactory";
}

/** Worst rating among the rated metrics, or null when none is rated. */
export function overallClass(classes: (MoriasiClass | null)[]): MoriasiClass | null {
  const rated = classes.filter((c): c is MoriasiClass => c !== null);
  if (rated.length === 0) return null;
  return rated.reduce((worst, c) => (RANK[c] < RANK[worst] ? c : worst));
}

export function classLabel(cls: MoriasiClass | null): string {
  if (cls === "very_good") return "Very good";
  if (cls === "good") return "Good";
  if (cls === "satisfactory") return "Satisfactory";
  if (cls === "unsatisfactory") return "Unsatisfactory";
  return "Not rated";
}

export function classBadgeVariant(
  cls: MoriasiClass | null
): "success" | "warning" | "destructive" | "muted" {
  if (cls === "very_good" || cls === "good") return "success";
  if (cls === "satisfactory") return "warning";
  if (cls === "unsatisfactory") return "destructive";
  return "muted";
}

export function moriasiThresholdsLabel(kind: MetricKind): string {
  if (!isRated(kind)) return "not rated by Moriasi 2015";
  const [vg, good, sat] = THRESHOLDS[kind];
  if (kind === "pbias") return `|PBIAS| < ${vg} VG · < ${good} G · < ${sat} S`;
  const f = (n: number) => n.toFixed(2);
  return `> ${f(vg)} VG · > ${f(good)} G · > ${f(sat)} S`;
}

interface MoriasiBadgeProps {
  value: number;
  kind: MetricKind;
  prefix?: boolean;
  className?: string;
}

export function MoriasiBadge({
  value,
  kind,
  prefix = true,
  className,
}: MoriasiBadgeProps) {
  const cls = classify(value, kind);
  return (
    <Badge variant={classBadgeVariant(cls)} className={className}>
      {prefix ? "Moriasi · " : ""}
      {classLabel(cls)}
    </Badge>
  );
}
