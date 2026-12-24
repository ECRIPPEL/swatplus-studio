import { useEffect } from "react";
import { ArrowRight, CircleHelp, X } from "lucide-react";
import { Button } from "@/components/ui/button";

// What SWAT+ai sends to the LLM, for the user to see before (or after)
// connecting one: opened from the LLM access dialog. Keep it in step with
// the prompts and what the assistant puts in them.

const STEPS = [
  "Your question",
  "SWAT+ai adds the project's context",
  "The provider you chose",
  "The answer",
];

const SENT_WITH_EACH_QUESTION = [
  "Your question and the last 20 messages of the conversation.",
  "The project: its record, settings and summary (versions, period, warm-up, the latest runs and calibrations).",
  "Its status, first: what blocks or weakens the work (Setup Check errors, a failed run, another SWAT+ revision), and the findings.",
  "The screen you asked on, and the app's screens.",
  "Up to 5 passages of the SWAT+ documentation on the names you use.",
];

const NOT_SHARED = [
  "Your project's files and the observed series.",
  "Folder paths and the path of the SWAT+ executable.",
  "Your API key or ChatGPT session: they are locked in Windows.",
];

function Heading({ children }: { children: string }) {
  return (
    <h3 className="text-[10.5px] font-medium uppercase tracking-[0.1em] text-muted-foreground">{children}</h3>
  );
}

function Bullets({ lines }: { lines: string[] }) {
  return (
    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-[12.5px] leading-snug">
      {lines.map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  );
}

export default function AiContextInfoDialog({ onClose }: { onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopImmediatePropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-background/70 backdrop-blur-sm"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="ai-context-title"
        className="max-h-[calc(100vh-48px)] w-[680px] max-w-[calc(100vw-32px)] overflow-y-auto rounded-xl border border-border/70 bg-card p-5 shadow-card"
      >
        <div className="flex items-start justify-between gap-3">
          <div id="ai-context-title" className="flex items-center gap-2 text-[15px] font-semibold">
            <CircleHelp className="h-4 w-4 text-primary" />
            What the AI receives
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2 text-[12px]">
          {STEPS.map((step, i) => (
            <span key={step} className="flex items-center gap-2">
              <span className="rounded-full border border-border/70 bg-muted/40 px-2.5 py-1">{step}</span>
              {i < STEPS.length - 1 ? <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" /> : null}
            </span>
          ))}
        </div>
        <p className="mt-2 text-[12px] text-muted-foreground">
          Each question goes to the provider you chose in LLM access, about 6,000 tokens on a small project.
        </p>

        <section className="mt-4">
          <Heading>Sent with each question</Heading>
          <Bullets lines={SENT_WITH_EACH_QUESTION} />
          <p className="mt-2 text-[12px] text-muted-foreground">
            The AI can also look further, in the app guide, the documentation or a finding in full.
          </p>
        </section>

        <section className="mt-4">
          <Heading>Ask the AI (Setup Check)</Heading>
          <p className="mt-1.5 text-[12.5px] leading-snug">
            One finding, the project summary and up to 3 documentation passages.
          </p>
        </section>

        <p className="mt-4 text-[12px] text-muted-foreground">
          The conversation is kept in the project (swatplus_studio_v1/app/chats).
        </p>

        <section className="mt-4 rounded-lg border border-border/70 p-3">
          <Heading>Security</Heading>
          <p className="mt-1.5 text-[12.5px]">The software does not share:</p>
          <Bullets lines={NOT_SHARED} />
        </section>

        <div className="mt-4 flex justify-end">
          <Button variant="outline" size="sm" onClick={onClose}>
            Close
          </Button>
        </div>
      </div>
    </div>
  );
}
