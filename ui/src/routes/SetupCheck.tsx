import * as React from "react";
import { useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Info,
  Loader2,
  Play,
  Sparkles,
  X,
  XCircle,
} from "lucide-react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import LoadingDots from "@/components/LoadingDots";
import PageHeader from "@/components/PageHeader";
import CitePop from "@/components/CitePop";
import {
  aiAvailable,
  describeAssistant,
  refreshAssistantInfo,
  useAssistantInfo,
} from "@/lib/assistant";
import { getSetupCheck, runSetupCheck, streamFindingDetail } from "@/lib/client";
import { answerKey, askAbout, useFindingAnswer } from "@/lib/findingAnswers";
import { useProject } from "@/lib/project";
import type { Finding, SetupCheckStatus, Severity } from "@/lib/types";
import { cn } from "@/lib/utils";

type FilterKey = "error" | "warning";

const SEVERITY_META: Record<
  Severity,
  {
    label: string;
    badgeVariant: "destructive" | "warning" | "info";
    icon: React.ComponentType<{ className?: string }>;
    railClass: string;
    iconClass: string;
    tintClass: string;
  }
> = {
  error: {
    label: "Error",
    badgeVariant: "destructive",
    icon: XCircle,
    railClass: "bg-red-500",
    iconClass: "text-red-500",
    tintClass: "bg-red-500/10 text-red-600 dark:text-red-300",
  },
  warning: {
    label: "Warning",
    badgeVariant: "warning",
    icon: AlertTriangle,
    railClass: "bg-amber-500",
    iconClass: "text-amber-500",
    tintClass: "bg-amber-500/10 text-amber-600 dark:text-amber-300",
  },
  info: {
    label: "Info",
    badgeVariant: "info",
    icon: Info,
    railClass: "bg-sky-500",
    iconClass: "text-sky-500",
    tintClass: "bg-sky-500/10 text-sky-600 dark:text-sky-300",
  },
};

export default function SetupCheck() {
  const { status, run } = useSetupCheck();
  const aiAvailable = useAiAvailable();
  const findings = status?.state === "done" ? (status.findings ?? []) : null;
  const [selected, setSelected] = useState<Finding | null>(null);
  const [filter, setFilter] = useState<FilterKey>("error");
  const running = status?.state === "running";

  useEffect(() => {
    // A new check opens on its errors (its warnings when it has none).
    const box: FilterKey = findings?.some((f) => f.severity === "error") ? "error" : "warning";
    setFilter(box);
    setSelected(findings?.find((f) => f.severity === box) ?? null);
  }, [status?.checkedAt]);

  const counts = useMemo(() => {
    if (!findings) return { error: 0, warning: 0, info: 0 };
    return findings.reduce(
      (acc, f) => ({ ...acc, [f.severity]: acc[f.severity] + 1 }),
      { error: 0, warning: 0, info: 0 }
    );
  }, [findings]);

  const filtered = useMemo(
    () => (findings ? findings.filter((f) => f.severity === filter) : null),
    [findings, filter]
  );
  const pick = (box: FilterKey) => {
    setFilter(box);
    setSelected(findings?.find((f) => f.severity === box) ?? null);
  };

  const ready = findings !== null && counts.error === 0;
  const shown = (n: number) => (findings ? n : null);

  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <PageHeader
        overline="Step 1 of 5"
        title="Setup Check"
        desc="Reads the project's input files and lists what looks wrong before you run SWAT+."
        status={
          findings ? (
            <div className="flex items-center gap-2">
              {ready ? (
                <Badge variant="success" className="gap-1">
                  <CheckCircle2 className="h-3 w-3" />
                  No errors
                </Badge>
              ) : (
                <Badge variant="destructive" className="gap-1">
                  <XCircle className="h-3 w-3" />
                  {counts.error} {counts.error === 1 ? "error" : "errors"} to fix first
                </Badge>
              )}
            </div>
          ) : null
        }
        actions={
          <div className="flex flex-col items-end gap-1">
            <Button size="sm" className="gap-1.5" onClick={() => void run()} disabled={running}>
              {running ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5" />
              )}
              {running ? "Checking…" : status?.checkedAt ? "Check again" : "Run Setup check"}
            </Button>
            {status?.checkedAt ? (
              <span className="text-[11px] text-muted-foreground">
                Last check {formatAnalysisTime(status.checkedAt)}
              </span>
            ) : null}
          </div>
        }
      />

      {/* Before the first check: what it does and how to start it. */}
      {status !== null && !findings && !running && status.state !== "failed" ? (
        <Card className="shadow-card">
          <CardContent className="mx-auto max-w-[560px] px-6 py-12 text-center">
            <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <CheckCircle2 className="h-5 w-5" />
            </div>
            <h2 className="mt-4 text-[16px] font-semibold tracking-tight">
              This project has not been checked yet
            </h2>
            <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">
              The check reads the input files (it can take a minute on a large basin) and lists
              errors, which stop or distort a run, and warnings, which are worth a look. Each one
              says where it is and what to do about it.
            </p>
            <Button className="mt-5 gap-1.5" size="sm" onClick={() => void run()}>
              <Play className="h-3.5 w-3.5" />
              Run Setup check
            </Button>
            <div className="mt-3 text-[12px] text-muted-foreground">
              Curious about what is checked? See the{" "}
              <Link to="/rules" className="text-primary underline-offset-2 hover:underline">
                rule catalog
              </Link>
              .
            </div>
          </CardContent>
        </Card>
      ) : (
        <div className="relative space-y-6">
          <div className="grid grid-cols-2 gap-3">
            <FilterKpi
              label="Errors"
              count={shown(counts.error)}
              icon={XCircle}
              accent="destructive"
              active={filter === "error"}
              onClick={() => pick("error")}
            />
            <FilterKpi
              label="Warnings"
              count={shown(counts.warning)}
              icon={AlertTriangle}
              accent="warning"
              active={filter === "warning"}
              onClick={() => pick("warning")}
            />
          </div>

          {/* A narrow list (a row is a preview; the detail opens on the right),
              and a detail that scrolls with the page. */}
          <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
            <Card result className="shadow-card">
              <CardContent className="p-0">
                <ScrollArea className="h-[620px]">
                  {filtered ? (
                    filtered.length === 0 ? (
                      <div className="flex h-40 items-center justify-center text-[12.5px] text-muted-foreground">
                        {filter === "error"
                          ? "No errors: nothing here stops a run."
                          : "No warnings."}
                      </div>
                    ) : (
                      <ul>
                        {filtered.map((f) => (
                          <FindingRow
                            key={f.id}
                            f={f}
                            selected={selected?.id === f.id}
                            onClick={() => setSelected(f)}
                          />
                        ))}
                      </ul>
                    )
                  ) : (
                    <div className="h-40" />
                  )}
                </ScrollArea>
              </CardContent>
            </Card>

            <Card result className="shadow-card">
              <CardContent className="p-0">
                {selected && findings ? (
                  <FindingDetail
                    finding={selected}
                    aiAvailable={aiAvailable}
                    onClose={() => setSelected(null)}
                  />
                ) : (
                  <div className="flex h-[620px] items-center justify-center p-8 text-center text-[12.5px] text-muted-foreground">
                    {findings && filtered?.length ? "Select a finding to see its details." : null}
                  </div>
                )}
              </CardContent>
            </Card>
          </div>

          {status?.state !== "done" ? (
            <div className="absolute inset-0 z-10 rounded-xl bg-background/60 backdrop-blur-[1.5px]">
              {status?.state === "running" || status?.state === "failed" ? (
                <CheckProgress status={status} />
              ) : null}
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}

// The setup check of the open project: what the server reports, polled while
// it runs. The result stays on the server until the next run, so it is still
// there when the user comes back to this screen.
function useSetupCheck() {
  const [status, setStatus] = useState<SetupCheckStatus | null>(null);

  useEffect(() => {
    getSetupCheck().then(setStatus, (err: unknown) =>
      setStatus({ state: "failed", error: err instanceof Error ? err.message : String(err) })
    );
  }, []);

  useEffect(() => {
    if (status?.state !== "running") return;
    const timer = window.setTimeout(() => {
      getSetupCheck().then(setStatus, () => undefined);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [status]);

  const run = async () => {
    try {
      setStatus(await runSetupCheck());
    } catch (err) {
      setStatus({ state: "failed", error: err instanceof Error ? err.message : String(err) });
    }
  };
  return { status, run };
}

// "05-Nov-2026 11:53 AM" from the server's local ISO time of the check.
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function formatAnalysisTime(iso: string): string {
  const [date, time = ""] = iso.split("T");
  const [year, month, day] = date.split("-");
  const [hh = "0", mm = "00"] = time.split(":");
  const hour = Number(hh);
  const h12 = hour % 12 === 0 ? 12 : hour % 12;
  return `${day}-${MONTHS[Number(month) - 1] ?? month}-${year} ${h12}:${mm} ${hour < 12 ? "AM" : "PM"}`;
}

// Reading the files takes most of the time, the rules the rest.
const READ_SHARE = 0.8;

function CheckProgress({ status }: { status: SetupCheckStatus }) {
  const done = status.done ?? 0;
  const total = status.total ?? 0;
  const part = total > 0 ? done / total : 0;
  const fraction = status.stage === "rules" ? READ_SHARE + (1 - READ_SHARE) * part : READ_SHARE * part;
  // The line under the bar names the file read or the rule run.
  const step = "Chewing the project inputs";
  return (
    <div
      role="status"
      className="absolute left-1/2 top-3 w-[440px] max-w-[calc(100%-32px)] -translate-x-1/2 rounded-xl border border-border/70 bg-card px-4 py-3 shadow-card"
    >
      {status.state === "failed" ? (
        <>
          <div className="flex items-center gap-2 text-[13px] font-medium">
            <XCircle className="h-4 w-4 text-destructive" />
            The setup check could not run
          </div>
          <p className="mt-1.5 break-words text-[12px] text-muted-foreground">{status.error}</p>
        </>
      ) : (
        <>
          <div className="flex items-center justify-between gap-3 text-[12.5px]">
            <span className="font-medium">
              {step}
              <LoadingDots />
            </span>
            <span className="font-mono tabular-nums text-muted-foreground">{Math.round(fraction * 100)}%</span>
          </div>
          <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted">
            <div
              className="h-full rounded-full bg-primary transition-[width] duration-300"
              style={{ width: `${Math.max(2, fraction * 100)}%` }}
            />
          </div>
          <div className="mt-1.5 truncate font-mono text-[11px] text-muted-foreground">
            {status.item ?? "…"}
          </div>
        </>
      )}
    </div>
  );
}

const ACCENT_CLASSES = {
  primary: {
    ringActive: "ring-primary/35",
    rail: "bg-primary",
    tint: "bg-primary/10 text-primary",
  },
  destructive: {
    ringActive: "ring-red-500/35",
    rail: "bg-red-500",
    tint: "bg-red-500/10 text-red-600 dark:text-red-300",
  },
  warning: {
    ringActive: "ring-amber-500/40",
    rail: "bg-amber-500",
    tint: "bg-amber-500/10 text-amber-600 dark:text-amber-300",
  },
  info: {
    ringActive: "ring-sky-500/35",
    rail: "bg-sky-500",
    tint: "bg-sky-500/10 text-sky-600 dark:text-sky-300",
  },
} as const;

function FilterKpi({
  label,
  count,
  icon: Icon,
  accent,
  active,
  onClick,
}: {
  label: string;
  /** null until a check has run. */
  count: number | null;
  icon: React.ComponentType<{ className?: string }>;
  accent: keyof typeof ACCENT_CLASSES;
  active: boolean;
  onClick: () => void;
}) {
  const a = ACCENT_CLASSES[accent];
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={cn(
        "group relative border bg-card p-4 text-left shadow-card transition-all hover:border-foreground/20",
        active && `border-transparent ring-2 ${a.ringActive}`
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
            {label}
          </div>
          <div className="mt-1.5 text-[26px] font-semibold leading-none tracking-[-0.02em] tabular-nums">
            {count ?? "–"}
          </div>
        </div>
        <div
          className={cn(
            "flex h-8 w-8 shrink-0 items-center justify-center rounded-lg",
            a.tint
          )}
        >
          <Icon className="h-4 w-4" />
        </div>
      </div>
      {active && (
        <div
          className={cn(
            "absolute bottom-0 left-4 right-4 h-[2px] rounded-full",
            a.rail
          )}
        />
      )}
    </button>
  );
}

function FindingRow({
  f,
  selected,
  onClick,
}: {
  f: Finding;
  selected: boolean;
  onClick: () => void;
}) {
  const meta = SEVERITY_META[f.severity];
  const Icon = meta.icon;
  return (
    <li>
      <button
        type="button"
        onClick={onClick}
        className={cn(
          "relative flex w-full items-start gap-2.5 border-b px-4 py-3 text-left transition-colors hover:bg-accent/60",
          selected && "bg-primary/5"
        )}
      >
        <span
          className={cn(
            "absolute left-0 top-0 bottom-0 w-[3px]",
            meta.railClass
          )}
        />
        <Icon className={cn("mt-0.5 h-4 w-4 shrink-0", meta.iconClass)} />
        <div className="min-w-0 flex-1">
          <div className="line-clamp-2 text-[12.5px] font-medium leading-snug">{f.title}</div>
          {f.location ? (
            <div className="mt-1 truncate font-mono text-[10.5px] text-muted-foreground">
              {f.location}
            </div>
          ) : null}
        </div>
      </button>
    </li>
  );
}

function FindingDetail({
  finding,
  aiAvailable,
  onClose,
}: {
  finding: Finding;
  aiAvailable: boolean;
  onClose: () => void;
}) {
  const meta = SEVERITY_META[finding.severity];
  const Icon = meta.icon;
  return (
    <div>
      <div className="flex items-start justify-between border-b px-5 py-4">
        <div className="flex items-start gap-3">
          <div
            className={cn(
              "flex h-9 w-9 shrink-0 items-center justify-center rounded-lg",
              meta.tintClass
            )}
          >
            <Icon className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-[14px] font-semibold leading-snug">{finding.title}</h3>
            <div className="mt-1 font-mono text-[11px] text-muted-foreground">
              {[finding.location, finding.ruleId].filter(Boolean).join(" · ")}
            </div>
          </div>
        </div>
        <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close">
          <X className="h-4 w-4" />
        </Button>
      </div>

      <div>
        <div className="space-y-5 p-5 text-[13px]">
          <Section label="Evidence">
            <pre className="whitespace-pre-wrap border bg-muted/40 p-3 font-mono text-[11.5px] leading-relaxed">
              {finding.evidence}
            </pre>
          </Section>

          <FindingAi key={finding.id} finding={finding} available={aiAvailable} />

          {finding.explanation ? (
            <Section label="Why it matters">
              <p className="leading-relaxed">{finding.explanation}</p>
            </Section>
          ) : null}

          {finding.suggestion ? (
            <Section label="Suggested action">
              <p className="leading-relaxed">{finding.suggestion}</p>
            </Section>
          ) : null}

          {finding.citations.length > 0 && (
            <Section label="Citations">
              <div className="flex flex-wrap items-center gap-1.5">
                {finding.citations.map((c, i) => (
                  <CitePop key={c.id} n={i + 1} citation={c} />
                ))}
                <span className="ml-2 text-[11.5px] text-muted-foreground">
                  click a marker to inspect the source
                </span>
              </div>
            </Section>
          )}
        </div>
      </div>
    </div>
  );
}

// The AI answers only with an API key: without one the server's mock backend
// would give made-up replies, which must not pass for the AI. The UI's own
// mock (VITE_USE_MOCK) shows an example answer.
function useAiAvailable(): boolean {
  return aiAvailable(useAssistantInfo());
}

// One fixed question per finding: the server takes the finding, never text.
// The answer is kept for the session (`findingAnswers`): it is still there
// after another tab or another finding, and one arriving keeps arriving.
export function FindingAi({ finding, available }: { finding: Finding; available: boolean }) {
  const { version } = useProject();
  const key = answerKey(version, finding);
  const kept = useFindingAnswer(key);
  const answer = kept?.text ?? "";
  const state = kept?.state ?? "idle";
  const error = kept?.error ?? null;

  const assistant = useAssistantInfo();

  const kind = finding.severity === "error" ? "error" : "warning";
  const ask = () =>
    askAbout(key, (onChunk, signal) => streamFindingDetail(finding.id, onChunk, signal)).then(
      refreshAssistantInfo // an answer marks the AI in use as checked
    );

  return (
    <Section label="Ask the AI">
      {state === "idle" ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            className="gap-1.5"
            disabled={!available}
            onClick={() => void ask()}
          >
            <Sparkles className="h-3.5 w-3.5" />
            Detail this {kind}
          </Button>
          {!available ? (
            <span className="text-[11.5px] text-muted-foreground">
              Needs an API key or a ChatGPT sign-in (the AI box in the sidebar).
            </span>
          ) : (
            <span className="text-[11.5px] text-muted-foreground" title="Who answers, and how it is paid">
              Answers by: {describeAssistant(assistant)}
            </span>
          )}
        </div>
      ) : (
        <div className="border bg-muted/30 p-3">
          <div className="prose prose-sm max-w-none text-[13px] leading-relaxed text-foreground dark:prose-invert prose-p:my-1.5 prose-ul:my-1.5 prose-li:my-0.5 prose-strong:font-semibold">
            {answer ? (
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{answer}</ReactMarkdown>
            ) : (
              <span className="text-[12px] italic text-muted-foreground">thinking…</span>
            )}
          </div>
          {state === "failed" ? (
            <p className="mt-2 text-[12px] text-destructive">The AI could not answer: {error}</p>
          ) : null}
          {state !== "asking" ? (
            <div className="mt-1 flex items-center gap-1">
              <Button variant="ghost" size="sm" className="h-7 px-2 text-[12px]" onClick={() => void ask()}>
                Ask again
              </Button>
              {answer ? <CopyButton text={answer} /> : null}
            </div>
          ) : null}
        </div>
      )}
    </Section>
  );
}

// Copies the AI's answer as it came (Markdown), for a report or a note.
function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // No clipboard API in this window: copy through a hidden text field.
      const field = document.createElement("textarea");
      field.value = text;
      field.style.position = "fixed";
      field.style.opacity = "0";
      document.body.appendChild(field);
      field.select();
      document.execCommand("copy");
      field.remove();
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };
  return (
    <Button variant="ghost" size="sm" className="h-7 gap-1.5 px-2 text-[12px]" onClick={() => void copy()}>
      {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
      {copied ? "Copied" : "Copy"}
    </Button>
  );
}

function Section({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <div className="mb-2 text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
        {label}
      </div>
      {children}
    </div>
  );
}
