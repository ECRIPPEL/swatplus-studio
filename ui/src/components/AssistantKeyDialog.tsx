import { useEffect, useState } from "react";
import { CircleHelp, ExternalLink, KeyRound, Loader2 } from "lucide-react";
import AiContextInfoDialog from "@/components/AiContextInfoDialog";
import { Button } from "@/components/ui/button";
import { setAssistantInfo } from "@/lib/assistant";
import { setAssistantKey, signInChatGPT, signOutChatGPT } from "@/lib/client";
import type { AssistantInfo, LlmProvider } from "@/lib/types";
import { cn } from "@/lib/utils";

// How the AI features reach an LLM, given in the app: an API key (the server
// keeps it in this computer's credential store and uses it at once) or a
// ChatGPT sign-in that answers on the user's ChatGPT plan.

type Access = LlmProvider | "chatgpt";

const CHOICES: { id: Access; label: string }[] = [
  { id: "anthropic", label: "Anthropic API" },
  { id: "openai", label: "OpenAI API" },
  { id: "chatgpt", label: "ChatGPT" },
];

const KEYS: Record<LlmProvider, { name: string; hint: string; page: string; pageLabel: string }> = {
  anthropic: {
    name: "Anthropic",
    hint: "sk-ant-...",
    page: "https://platform.claude.com/settings/keys",
    pageLabel: "Get a key in the Claude Console",
  },
  openai: {
    name: "OpenAI",
    hint: "sk-...",
    page: "https://platform.openai.com/api-keys",
    pageLabel: "Get a key on the OpenAI platform",
  },
};

function accessOf(info: AssistantInfo | null): Access | null {
  if (!info?.connected) return null;
  return info.provider === "anthropic" || info.provider === "openai" || info.provider === "chatgpt"
    ? info.provider
    : null;
}

export default function AssistantKeyDialog({
  info,
  onClose,
}: {
  info: AssistantInfo | null;
  onClose: () => void;
}) {
  const current = accessOf(info);
  const [choice, setChoice] = useState<Access>(current ?? "anthropic");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [signingIn, setSigningIn] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showInfo, setShowInfo] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && (!busy || signingIn)) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, signingIn, onClose]);

  const act = async (call: () => Promise<AssistantInfo>) => {
    setBusy(true);
    setError(null);
    try {
      setAssistantInfo(await call());
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
      setSigningIn(false);
    }
  };

  const saveKey = (value: string | null) => {
    if (choice !== "chatgpt") void act(() => setAssistantKey(choice, value));
  };

  const signIn = () => {
    setSigningIn(true);
    void act(signInChatGPT);
  };

  const keyChoice = choice === "chatgpt" ? null : KEYS[choice];
  const signedIn = current === "chatgpt";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 backdrop-blur-sm"
      onMouseDown={(e) => {
        if ((!busy || signingIn) && e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="assistant-key-title"
        className="w-[440px] max-w-[calc(100vw-32px)] rounded-xl border border-border/70 bg-card p-5 shadow-card"
      >
        <div className="flex items-center justify-between gap-2">
          <div id="assistant-key-title" className="flex items-center gap-2 text-[15px] font-semibold">
            <KeyRound className="h-4 w-4 text-primary" />
            LLM access
          </div>
          <button
            type="button"
            onClick={() => setShowInfo(true)}
            title="What the AI receives"
            aria-label="What the AI receives"
            className="rounded-full p-1 text-muted-foreground transition-colors hover:bg-muted hover:text-primary"
          >
            <CircleHelp className="h-[18px] w-[18px]" />
          </button>
        </div>
        <div className="mt-4 flex justify-center gap-1.5">
          {CHOICES.map((c) => (
            <Button
              key={c.id}
              size="sm"
              variant={choice === c.id ? "default" : "outline"}
              onClick={() => {
                setChoice(c.id);
                setError(null);
              }}
              disabled={busy}
            >
              {c.label}
            </Button>
          ))}
        </div>

        {keyChoice ? (
          <>
            <p className="mt-4 text-[12.5px] text-muted-foreground">
              {current === choice
                ? `The AI features use your ${keyChoice.name} key.`
                : "The AI features (such as “Detail this warning” in the setup check) need an API key."}{" "}
              The key is kept in this computer&apos;s credential store, not in the project.
            </p>
            <input
              type="password"
              value={key}
              onChange={(e) => setKey(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && key.trim().length >= 8) saveKey(key.trim());
              }}
              placeholder={keyChoice.hint}
              autoFocus
              disabled={busy}
              aria-label="API key"
              className="mt-3 h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-[12.5px]"
            />
            <a
              href={keyChoice.page}
              target="_blank"
              rel="noreferrer"
              className="mt-2 inline-flex items-center gap-1 text-[12px] text-primary underline-offset-2 hover:underline"
            >
              {keyChoice.pageLabel}
              <ExternalLink className="h-3 w-3" />
            </a>
          </>
        ) : (
          <p className="mt-4 text-[12.5px] text-muted-foreground">
            {signedIn
              ? `Signed in with ChatGPT. The AI features use your ChatGPT plan${info?.model ? ` (${info.model})` : ""}.`
              : signingIn
                ? "Finish the sign-in in the browser window that opened."
                : "The AI features use your ChatGPT Plus or Pro plan instead of an API key. The sign-in opens in your browser; the session is kept on this computer, not in the project."}
          </p>
        )}

        {error ? <p className="mt-2 text-[12px] text-destructive">{error}</p> : null}
        <div className="mt-4 flex items-center justify-between gap-2">
          <div>
            {keyChoice && current === choice ? (
              <button
                type="button"
                onClick={() => saveKey(null)}
                disabled={busy}
                className="text-[12px] text-muted-foreground underline-offset-2 hover:text-destructive hover:underline"
              >
                Remove this key
              </button>
            ) : null}
            {!keyChoice && signedIn ? (
              <button
                type="button"
                onClick={() => void act(signOutChatGPT)}
                disabled={busy}
                className="text-[12px] text-muted-foreground underline-offset-2 hover:text-destructive hover:underline"
              >
                Sign out
              </button>
            ) : null}
          </div>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={onClose} disabled={busy && !signingIn}>
              Cancel
            </Button>
            {keyChoice ? (
              <Button
                size="sm"
                onClick={() => saveKey(key.trim())}
                disabled={busy || key.trim().length < 8}
                className={cn("gap-1.5")}
              >
                {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                Save key
              </Button>
            ) : signedIn ? null : (
              <Button size="sm" onClick={signIn} disabled={busy} className="gap-1.5">
                {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                Sign in with ChatGPT
              </Button>
            )}
          </div>
        </div>
      </div>
      {showInfo ? <AiContextInfoDialog onClose={() => setShowInfo(false)} /> : null}
    </div>
  );
}
