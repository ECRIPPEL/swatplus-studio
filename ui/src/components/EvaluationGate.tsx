import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { CheckCircle2, Circle, Loader2, MinusCircle, Play } from "lucide-react";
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
// which computes each part in turn with its progress shown; the server keeps
// the results, so the screens open with their data ready. It holds for every
// Evaluation screen until another project is opened.

type StepState = "waiting" | "running" | "done" | "skipped";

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
  const [states, setStates] = useState<StepState[] | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  if (ready) return <>{children}</>;

  const evaluate = async () => {
    const next: StepState[] = STEPS.map(() => "waiting");
    setStates([...next]);
    let firstError: string | null = null;
    for (const [i, step] of STEPS.entries()) {
      next[i] = "running";
      setStates([...next]);
      try {
        await step.run();
        next[i] = "done";
      } catch (err) {
        // A part without data (no observed streamflow, no ET...) is skipped;
        // its screen says why.
        next[i] = "skipped";
        firstError ??= err instanceof Error ? err.message : String(err);
      }
      setStates([...next]);
    }
    if (next.every((s) => s === "skipped")) {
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

  const done = states ? states.filter((s) => s === "done" || s === "skipped").length : 0;

  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <PageHeader overline={overline} title={title} desc={desc} />
      <div className="relative min-h-[560px]">
        {/* The screen's place, faint behind the dialog. */}
        <div aria-hidden className="space-y-4">
          <div className="grid grid-cols-4 gap-3">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="h-24 rounded-xl border border-border/60 bg-card shadow-card" />
            ))}
          </div>
          <div className="h-[420px] rounded-xl border border-border/60 bg-card shadow-card" />
        </div>

        <div className="absolute inset-0 z-10 flex items-center justify-center rounded-xl bg-background/60 backdrop-blur-[1.5px]">
          {states === null && failed === null ? (
            <Button className="gap-1.5 shadow-card" onClick={() => void evaluate()} autoFocus>
              <Play className="h-4 w-4" />
              Evaluate model output
            </Button>
          ) : (
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="evaluation-gate-title"
            className="w-[440px] max-w-[calc(100%-32px)] rounded-xl border border-border/70 bg-card p-5 shadow-card"
          >
            {failed !== null ? (
              <>
                <Title icon={<MinusCircle className="h-4 w-4 text-muted-foreground" />}>
                  Nothing to evaluate yet
                </Title>
                <p className="mt-2 text-[13px] text-muted-foreground">
                  SWAT+ai found no model outputs to evaluate. Run SWAT+ first, with the outputs to
                  print set on Run SWAT+.
                </p>
                <p className="mt-2 break-words font-mono text-[11px] text-muted-foreground">{failed}</p>
                <Actions>
                  <Button variant="outline" size="sm" onClick={close}>
                    Close
                  </Button>
                  <Button size="sm" onClick={() => navigate("/run")} autoFocus>
                    <Play className="h-3.5 w-3.5" />
                    Go to Run SWAT+
                  </Button>
                </Actions>
              </>
            ) : states !== null ? (
              <div role="status" aria-live="polite">
                <Title icon={<Loader2 className="h-4 w-4 animate-spin" />}>
                  Evaluating the model outputs
                </Title>
                <div className="mt-3 flex items-center justify-between gap-3 text-[12px] text-muted-foreground">
                  <span>
                    {done < STEPS.length ? `Part ${done + 1} of ${STEPS.length}` : "Done"}
                  </span>
                  <span className="font-mono tabular-nums">
                    {Math.round((done / STEPS.length) * 100)}%
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted">
                  <div
                    className="h-full rounded-full bg-primary transition-[width] duration-300"
                    style={{ width: `${Math.max(2, (done / STEPS.length) * 100)}%` }}
                  />
                </div>
                <ul className="mt-3 space-y-1.5">
                  {STEPS.map((step, i) => (
                    <StepRow key={step.label} label={step.label} state={states[i] ?? "waiting"} />
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
          )}
        </div>
      </div>
    </div>
  );
}

function StepRow({ label, state }: { label: string; state: StepState }) {
  const icon =
    state === "running" ? (
      <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
    ) : state === "done" ? (
      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
    ) : state === "skipped" ? (
      <MinusCircle className="h-3.5 w-3.5 text-muted-foreground" />
    ) : (
      <Circle className="h-3.5 w-3.5 text-muted-foreground/50" />
    );
  return (
    <li className="flex items-center gap-2 text-[12.5px]">
      {icon}
      <span className={state === "waiting" ? "text-muted-foreground" : undefined}>{label}</span>
      {state === "skipped" ? (
        <span className="text-[11.5px] text-muted-foreground">· no data</span>
      ) : null}
    </li>
  );
}

function Title({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <div
      id="evaluation-gate-title"
      className="flex items-center gap-2 text-[15px] font-semibold tracking-tight"
    >
      {icon}
      {children}
    </div>
  );
}

function Actions({ children }: { children: ReactNode }) {
  return <div className="mt-5 flex justify-end gap-2">{children}</div>;
}
