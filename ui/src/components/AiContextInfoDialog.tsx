import { useEffect } from "react";
import { ArrowRight, CircleHelp, X } from "lucide-react";
import { Button } from "@/components/ui/button";

// What SWAT+ai sends to the LLM, for the user to see before (or after)
// connecting one: opened from the LLM access dialog. Keep it in step with
// the prompts (prompts/chat_system.md, prompts/setup_finding_detail.md and
// what modules/chat.py and the server put in them).

interface Part {
  name: string;
  what: string;
  fresh?: boolean; // read again for every question
}

// The assistant bar's context, by level: what the AI weighs first comes first.
const ASSISTANT_BAR: { group: string; parts: Part[] }[] = [
  {
    group: "Instructions",
    parts: [
      {
        name: "Fixed instructions",
        what: "The assistant's ground rules, the same for every project: the project's status first, whatever the question.",
      },
      {
        name: "The app's screens",
        what: "The screens of SWAT+ Studio and their steps. The model options and their choices are looked up when a question needs them.",
      },
    ],
  },
  {
    group: "Level 1 · The project",
    parts: [
      {
        name: "Project record",
        what: "swatplus_studio_v1/project.json: the versions (SWAT+ Studio, the Editor that wrote the files, the SWAT+ revision they are for), the last Setup Check, and the latest 5 runs, sensitivity analyses and calibrations with what they gave (the parameter rankings, the sets accepted, the best scores, the narrowed ranges), without the folder's path.",
        fresh: true,
      },
      {
        name: "Project settings",
        what: "The model options, what they lack, the period, the warm-up and the outputs printed.",
        fresh: true,
      },
      {
        name: "Project summary",
        what: "The period, the warm-up, the numbers of HRUs, channels, aquifers and subbasins, the PET method and the basin area.",
      },
    ],
  },
  {
    group: "Level 2 · Status, by SWAT+ Studio (first in the prompt)",
    parts: [
      {
        name: "Blocking",
        what: "Errors of the Setup Check; a Setup Check never run, or older than the input files or the model options; a last run that failed or was stopped; a run, analysis or calibration with another SWAT+ revision than the input files'. Raised at the start of every answer, whatever the question.",
        fresh: true,
      },
      {
        name: "Attention",
        what: "The Setup Check's warnings and the findings on the last run's outputs. Raised when they bear on the question.",
        fresh: true,
      },
      {
        name: "Findings",
        what: "The last Setup Check's in full; the rules on the outputs of the last run in one line each (their whole text is looked up when a question needs it).",
      },
    ],
  },
  {
    group: "Level 3 · The screen",
    parts: [{ name: "The screen", what: "The screen you asked the question on." }],
  },
  {
    group: "Level 4 · SWAT+ documentation",
    parts: [
      {
        name: "Passages",
        what: "Up to 5 passages of the SWAT+ input/output documentation that name the SWAT+ names your question uses (esco, cn2, hydrology.hyd). None when it uses none.",
        fresh: true,
      },
    ],
  },
  {
    group: "Lookups, when the answer needs them (at most 2)",
    parts: [
      {
        name: "App guide",
        what: "The part of the guide on a screen or a model option: its steps, its choices and what each needs.",
      },
      {
        name: "SWAT+ documentation",
        what: "Passages on one SWAT+ parameter, file or output the answer needs.",
      },
      {
        name: "A finding's whole text",
        what: "The full message and numbers of a finding given in one line.",
      },
    ],
  },
  {
    group: "Conversation and question",
    parts: [
      { name: "Earlier messages", what: "The last 20 messages of this project's conversation." },
      { name: "Your question", what: "As you typed it, in any language." },
    ],
  },
];

const ASK_THE_AI: Part[] = [
  { name: "Fixed instructions", what: "How to detail one finding, in four short parts." },
  { name: "Project summary", what: "The same numbers as the assistant bar's." },
  {
    name: "The finding",
    what: "Its rule, where it is, its message, its evidence (the values the rule found), references and links.",
  },
  { name: "Documentation", what: "Up to 3 passages of the SWAT+ input/output documentation for that finding." },
];

const NEVER = [
  "The project's input and output files themselves: only what the rules, the summary and the record take from them.",
  "The observed series (the fit statistics a rule computes from them can be in its finding).",
  "Folder paths, and the path of the SWAT+ executable (the record keeps its file name).",
  "Your API key or ChatGPT session: they only sign the request to their own provider.",
];

function PartRow({ part }: { part: Part }) {
  return (
    <li className="rounded-md border border-border/70 bg-background px-3 py-2">
      <div className="flex flex-wrap items-center gap-2 text-[12.5px] font-medium">
        {part.name}
        {part.fresh ? (
          <span className="rounded bg-primary/10 px-1.5 py-0.5 text-[10.5px] font-normal text-primary">
            read again for each question
          </span>
        ) : null}
      </div>
      <p className="mt-0.5 text-[12px] leading-snug text-muted-foreground">{part.what}</p>
    </li>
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
        className="max-h-[calc(100vh-48px)] w-[760px] max-w-[calc(100vw-32px)] overflow-y-auto rounded-xl border border-border/70 bg-card p-5 shadow-card"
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
          {["Your question", "SWAT+ai adds the project's context", "The provider you chose here", "The answer"].map(
            (step, i, all) => (
              <span key={step} className="flex items-center gap-2">
                <span className="rounded-full border border-border/70 bg-muted/40 px-2.5 py-1">{step}</span>
                {i < all.length - 1 ? <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" /> : null}
              </span>
            )
          )}
        </div>
        <p className="mt-2 text-[12px] text-muted-foreground">
          Nothing is sent until you ask. Each question goes, with what is listed here, to Anthropic,
          OpenAI or your ChatGPT plan, as you chose in LLM access. A question sends about 6,000
          tokens on a small project, more when the AI looks something up. The lookups only read
          what SWAT+ai already has; they never run SWAT+ or change a file. The assistant bar&apos;s
          conversation, its lookups included, is kept in the project, in swatplus_studio_v1/app/chats.
        </p>

        <div className="mt-4 grid gap-4 md:grid-cols-[3fr_2fr]">
          <section className="rounded-lg border border-border/70 bg-muted/20 p-3">
            <h3 className="text-[13px] font-semibold">Assistant bar</h3>
            <p className="text-[11.5px] text-muted-foreground">On every screen except Resources.</p>
            {ASSISTANT_BAR.map((block) => (
              <div key={block.group} className="mt-3">
                <div className="mb-1.5 text-[10.5px] font-medium uppercase tracking-[0.1em] text-muted-foreground">
                  {block.group}
                </div>
                <ul className="space-y-1.5">
                  {block.parts.map((part) => (
                    <PartRow key={part.name} part={part} />
                  ))}
                </ul>
              </div>
            ))}
          </section>

          <div className="space-y-4">
            <section className="rounded-lg border border-border/70 bg-muted/20 p-3">
              <h3 className="text-[13px] font-semibold">Ask the AI</h3>
              <p className="text-[11.5px] text-muted-foreground">On one finding of the Setup Check.</p>
              <ul className="mt-3 space-y-1.5">
                {ASK_THE_AI.map((part) => (
                  <PartRow key={part.name} part={part} />
                ))}
              </ul>
            </section>
            <section className="rounded-lg border border-border/70 p-3">
              <h3 className="text-[13px] font-semibold">Never sent</h3>
              <ul className="mt-2 list-disc space-y-1 pl-4 text-[12px] leading-snug text-muted-foreground">
                {NEVER.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </section>
          </div>
        </div>

        <div className="mt-4 flex justify-end">
          <Button variant="outline" size="sm" onClick={onClose}>
            Close
          </Button>
        </div>
      </div>
    </div>
  );
}
