import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { MinusCircle, Play, RotateCcw, TriangleAlert } from "lucide-react";
import LoadingDots from "@/components/LoadingDots";
import PageHeader from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import {
  EndpointNotImplementedError,
  getBalance,
  getBalanceOptions,
  getEtComparison,
  getGauges,
  getLaiCurves,
} from "@/lib/client";
import { getOutputFiles } from "@/lib/outputs";
import { useProject } from "@/lib/project";

// Evaluation reads the outputs of the last run and computes the balances,
// the fit at the gauges and the curves the first time a screen asks for them,
// which takes a while on a large basin. Before the first Evaluation screen of
// an open project, one button over the dimmed screen starts the evaluation,
// which computes each part in turn under a progress box like the Setup
// Check's; the server keeps the results, so the screens open with their data
// ready. It holds for every Evaluation screen until another project is opened
// (after a new run the server reads the outputs again, and each screen asks
// for its part when it opens).

interface Step {
  label: string;
  run: () => Promise<unknown>;
}

const STEPS: Step[] = [
  {
    label: "Water and nutrient balance",
    run: async () => {
      await getBalanceOptions();
      return getBalance("basin", "basin");
    },
  },
  { label: "Streamflow at the gauges", run: () => getGauges() },
  { label: "Evapotranspiration by landscape unit", run: () => getEtComparison() },
  { label: "Plant growth curves", run: () => getLaiCurves() },
  { label: "Model outputs to plot", run: () => getOutputFiles() },
];

// How a part ended: computed, computed with nothing in it, without the data
// it needs (no observed flow, no ET, an output not printed: the server says
// so with HTTP 501, and the part's screen explains it), or a technical
// failure (the server or the connection).
type Outcome =
  | { kind: "ok" }
  | { kind: "empty" }
  | { kind: "absent"; message: string }
  | { kind: "error"; message: string };

async function runStep(step: Step): Promise<Outcome> {
  try {
    const value = await step.run();
    return Array.isArray(value) && value.length === 0 ? { kind: "empty" } : { kind: "ok" };
  } catch (err) {
    if (err instanceof EndpointNotImplementedError) {
      return { kind: "absent", message: err.detail ?? err.message };
    }
    return { kind: "error", message: err instanceof Error ? err.message : String(err) };
  }
}

// Project versions whose outputs were evaluated in this session.
const evaluated = new Set<number>();

interface EvaluationGateProps {
  overline: string;
  title: string;
  desc?: string;
  children: ReactNode;
}

export default function EvaluationGate({ overline, title, desc, children }: EvaluationGateProps) {
  const { version } = useProject();
  const navigate = useNavigate();
  const [ready, setReady] = useState(() => evaluated.has(version));
  // Parts finished in this pass; null before the button is pressed.
  const [done, setDone] = useState<number | null>(null);
  const [total, setTotal] = useState(STEPS.length);
  const [outcomes, setOutcomes] = useState<(Outcome | null)[]>(() => STEPS.map(() => null));
  const [finished, setFinished] = useState(false);
  const [running, setRunning] = useState<string | null>(null);

  if (ready) return <>{children}</>;

  const open = () => {
    evaluated.add(version);
    setReady(true);
  };

  // Every part the first time; only the failed ones on a retry.
  const evaluate = async (only?: number[]) => {
    const todo = only ?? STEPS.map((_, i) => i);
    setFinished(false);
    setTotal(todo.length);
    setDone(0);
    const next = [...outcomes];
    for (const [n, i] of todo.entries()) {
      setRunning(STEPS[i].label);
      next[i] = await runStep(STEPS[i]);
      setOutcomes([...next]);
      setDone(n + 1);
    }
    setRunning(null);
    setFinished(true);
    if (next.every((o) => o?.kind !== "error") && next.some((o) => o?.kind === "ok")) {
      window.setTimeout(open, 350);
    }
  };

  const failed = outcomes.flatMap((o, i) => (o?.kind === "error" ? [i] : []));
  const computed = outcomes.some((o) => o?.kind === "ok");
  const nothing = finished && failed.length === 0 && !computed;

  const close = () => {
    if (window.history.length > 1) navigate(-1);
    else navigate("/");
  };

  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <PageHeader overline={overline} title={title} desc={desc} />
      <div className="relative min-h-[560px]">
        {/* The screen's place, faint behind the button and the progress. */}
        <div aria-hidden className="space-y-4">
          <div className="grid grid-cols-4 gap-3">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="h-24 rounded-xl border border-border/60 bg-card shadow-card" />
            ))}
          </div>
          <div className="h-[420px] rounded-xl border border-border/60 bg-card shadow-card" />
        </div>

        <div className="absolute inset-0 z-10 flex items-center justify-center rounded-xl bg-background/60 backdrop-blur-[1.5px]">
          {done === null ? (
            <Button className="gap-1.5 shadow-card" onClick={() => void evaluate()} autoFocus>
              <Play className="h-4 w-4" />
              Evaluate model output
            </Button>
          ) : !finished || (failed.length === 0 && computed) ? (
            <EvaluationProgress done={done} total={total} part={running} />
          ) : nothing ? (
            <GateBox icon={<MinusCircle className="h-4 w-4 text-muted-foreground" />} title="Nothing to evaluate yet">
              <p className="mt-2 text-[13px] text-muted-foreground">
                SWAT+ Studio found no model outputs to evaluate. Run SWAT+ first, with the outputs to
                print set on Run SWAT+.
              </p>
              <div className="mt-5 flex justify-end gap-2">
                <Button variant="outline" size="sm" onClick={close}>
                  Close
                </Button>
                <Button size="sm" onClick={() => navigate("/run")} autoFocus>
                  <Play className="h-3.5 w-3.5" />
                  Go to Run SWAT+
                </Button>
              </div>
            </GateBox>
          ) : (
            <GateBox
              icon={<TriangleAlert className="h-4 w-4 text-amber-600" />}
              title={
                computed
                  ? `${failed.length} ${failed.length === 1 ? "part" : "parts"} could not be computed`
                  : "The evaluation could not be computed"
              }
            >
              <p className="mt-2 text-[13px] text-muted-foreground">
                {computed
                  ? "The other parts are ready. The server could not compute these; try again, or open the evaluation without them."
                  : "The server could not compute the evaluation. This is not a missing output: try again, and if it fails again, the app's log has the details."}
              </p>
              <ul className="mt-2 space-y-1">
                {failed.map((i) => {
                  const outcome = outcomes[i];
                  return (
                    <li key={i} className="text-[12px]">
                      <span className="font-medium">{STEPS[i].label}</span>
                      <span className="block break-words font-mono text-[11px] text-muted-foreground">
                        {outcome?.kind === "error" ? outcome.message : ""}
                      </span>
                    </li>
                  );
                })}
              </ul>
              <div className="mt-5 flex justify-end gap-2">
                {computed ? (
                  <Button variant="outline" size="sm" onClick={open}>
                    Open the evaluation
                  </Button>
                ) : (
                  <Button variant="outline" size="sm" onClick={close}>
                    Close
                  </Button>
                )}
                <Button size="sm" onClick={() => void evaluate(failed)} autoFocus>
                  <RotateCcw className="h-3.5 w-3.5" />
                  Retry the failed parts
                </Button>
              </div>
            </GateBox>
          )}
        </div>
      </div>
    </div>
  );
}

// The box of an outcome: an icon, a title, the text and the buttons.
function GateBox({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="evaluation-gate-title"
      className="w-[440px] max-w-[calc(100%-32px)] rounded-xl border border-border/70 bg-card p-5 shadow-card"
    >
      <div
        id="evaluation-gate-title"
        className="flex items-center gap-2 text-[15px] font-semibold tracking-tight"
      >
        {icon}
        {title}
      </div>
      {children}
    </div>
  );
}

// The same box as the Setup Check's progress: what is happening and its
// share, a bar, and the part being computed.
function EvaluationProgress({
  done,
  total,
  part,
}: {
  done: number;
  total: number;
  part: string | null;
}) {
  const fraction = total > 0 ? done / total : 1;
  return (
    <div
      role="status"
      aria-live="polite"
      className="w-[440px] max-w-[calc(100%-32px)] rounded-xl border border-border/70 bg-card px-4 py-3 shadow-card"
    >
      <div className="flex items-center justify-between gap-3 text-[12.5px]">
        <span className="font-medium">
          Evaluating model outputs
          <LoadingDots />
        </span>
        <span className="font-mono tabular-nums text-muted-foreground">
          {Math.round(fraction * 100)}%
        </span>
      </div>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted">
        <div
          className="h-full rounded-full bg-primary transition-[width] duration-300"
          style={{ width: `${Math.max(2, fraction * 100)}%` }}
        />
      </div>
      <div className="mt-1.5 truncate font-mono text-[11px] text-muted-foreground">
        {part ?? "Done"}
      </div>
    </div>
  );
}
