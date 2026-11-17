import PageHeader from "@/components/PageHeader";
import BalancePanel from "@/components/BalancePanel";

// Evaluation, first part: the average annual water, nitrogen, phosphorus and
// carbon balance of the last run, on a page of its own.

export default function EvaluationBalance() {
  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <PageHeader
        overline="Step 4 of 4"
        title="Evaluation"
        desc="Evaluates the last run: water and nutrient balances, the fit to observed data and plant growth."
      />
      <BalancePanel bare />
    </div>
  );
}
