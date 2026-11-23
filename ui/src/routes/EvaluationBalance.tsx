import BalancePanel from "@/components/BalancePanel";

// Evaluation, first part: the average annual water, nitrogen, phosphorus and
// carbon balance of the last run, on a page of its own; the balance's title
// is the page's header.

export default function EvaluationBalance() {
  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <BalancePanel bare overline="Step 5 of 5" />
    </div>
  );
}
