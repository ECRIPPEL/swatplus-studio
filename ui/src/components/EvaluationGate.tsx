import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { MinusCircle, Play } from "lucide-react";
import LoadingDots from "@/components/LoadingDots";
import PageHeader from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import {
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
// ready. It holds for every Evaluation screen until another project is opened.

interface Step {
  label: string;
  run: () => Promise<unknown>;
}

const STEPS: Step[] = [
  {
    label: "Water and nutrient balance",
    run: async () => {
      await getBalanceOptions();
      await getBalance("basin", "basin");
    },
  },
  { label: "Streamflow at the gauges", run: () => getGauges() },
  { label: "Evapotranspiration by landscape unit", run: () => getEtComparison() },
  { label: "Plant growth curves", run: () => getLaiCurves() },
  { label: "Model outputs to plot", run: () => getOutputFiles() },
];

// Project versions whose outputs were evaluated in this session.
const evaluated = new Set<number>();

interface EvaluationGateProps {
  overline: string;
  title: string;
  desc: string;
  children: ReactNode;
}

export default function EvaluationGate({ overline, title, desc, children }: EvaluationGateProps) {
  const { version } = useProject();
  const navigate = useNavigate();
  const [ready, setReady] = useState(() => evaluated.has(version));
  // Parts finished (done or without data); null before the button is pressed.
  const [done, setDone] = useState<number | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  if (ready) return <>{children}</>;

  const evaluate = async () => {
    setDone(0);
    let firstError: string | null = null;
    let withData = 0;
    for (const [i, step] of STEPS.entries()) {
      try {
        await step.run();
        withData += 1;
      } catch (err) {
        // A part without data (no observed streamflow, no ET...) is skipped;
        // its screen says why.
        firstError ??= err instanceof Error ? err.message : String(err);
      }
      setDone(i + 1);
    }
    if (withData === 0) {
      setFailed(firstError ?? "The model outputs could not be read.");
      return;
    }
    evaluated.add(version);
    window.setTimeout(() => setReady(true), 350);
  };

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
          {failed !== null ? (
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
                <MinusCircle className="h-4 w-4 text-muted-foreground" />
                Nothing to evaluate yet
              </div>
              <p className="mt-2 text-[13px] text-muted-foreground">
                SWAT+ai found no model outputs to evaluate. Run SWAT+ first, with the outputs to
                print set on Run SWAT+.
              </p>
              <p className="mt-2 break-words font-mono text-[11px] text-muted-foreground">{failed}</p>
              <div className="mt-5 flex justify-end gap-2">
                <Button variant="outline" size="sm" onClick={close}>
                  Close
                </Button>
                <Button size="sm" onClick={() => navigate("/run")} autoFocus>
                  <Play className="h-3.5 w-3.5" />
                  Go to Run SWAT+
                </Button>
              </div>
            </div>
          ) : done === null ? (
            <Button className="gap-1.5 shadow-card" onClick={() => void evaluate()} autoFocus>
              <Play className="h-4 w-4" />
              Evaluate model output
            </Button>
          ) : (
            <PlatingProgress done={done} />
          )}
        </div>
      </div>
    </div>
  );
}

// The same box as the Setup Check's progress: what is happening and its
// share, a bar, and the part being computed.
function PlatingProgress({ done }: { done: number }) {
  const fraction = done / STEPS.length;
  const part = STEPS[Math.min(done, STEPS.length - 1)]?.label ?? "";
  return (
    <div
      role="status"
      aria-live="polite"
      className="w-[440px] max-w-[calc(100%-32px)] rounded-xl border border-border/70 bg-card px-4 py-3 shadow-card"
    >
      <div className="flex items-center justify-between gap-3 text-[12.5px]">
        <span className="font-medium">
          Plating the project outputs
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
        {done < STEPS.length ? part : "Done"}
      </div>
    </div>
  );
}
