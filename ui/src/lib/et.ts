// Shared bits of the ET screens (Home's import card, Evaluation's comparison).

const SOURCES: Record<string, string> = { modis: "MODIS", openet: "OpenET", et: "ET" };

/** The name of an observed ET dataset (`modis` is MODIS). */
export function sourceLabel(source: string): string {
  return SOURCES[source] ?? source;
}
