import type { EvaluationSourceChoice } from "@/lib/useEvaluationSource";

// The Evaluation's "Results of" selector, under the title of both its pages.
// Shown only when there is more than the last run to choose from.

export default function EvaluationSourceSelect({ choice }: { choice: EvaluationSourceChoice }) {
  const { sources, source, wanted, choose } = choice;
  if (!sources || sources.length < 2) return null;
  return (
    <label className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
      Results of
      <select
        value={source ?? wanted}
        onChange={(e) => choose(e.target.value)}
        className="h-8 rounded-md border border-input bg-background px-2 text-[12.5px] text-foreground"
        aria-label="Results of"
      >
        {sources.map((s) => (
          <option key={s.id} value={s.id}>
            {s.label}
          </option>
        ))}
      </select>
    </label>
  );
}
