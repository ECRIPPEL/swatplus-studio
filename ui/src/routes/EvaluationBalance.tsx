import BalancePanel from "@/components/BalancePanel";
import EvaluationSourceSelect from "@/components/EvaluationSourceSelect";
import { useEvaluationSource } from "@/lib/useEvaluationSource";

// Evaluation, first part: the average annual water, nitrogen, phosphorus and
// carbon balance on a page of its own; the balance's title is the page's
// header, with the "Results of" selector (shared with Time Series) under it:
// the last run, or a model's mean of its runs.

export default function EvaluationBalance() {
  const sourceChoice = useEvaluationSource();
  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <BalancePanel
        bare
        overline="Step 5 of 5"
        below={<EvaluationSourceSelect choice={sourceChoice} />}
        source={sourceChoice.source}
      />
    </div>
  );
}
