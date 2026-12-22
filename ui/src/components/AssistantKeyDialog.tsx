import { useEffect, useState } from "react";
import { CircleHelp, ExternalLink, KeyRound, Loader2, TriangleAlert } from "lucide-react";
import AiContextInfoDialog from "@/components/AiContextInfoDialog";
import { Button } from "@/components/ui/button";
import { describeAssistant, setAssistantInfo } from "@/lib/assistant";
import {
  cancelChatGPTSignIn,
  chooseAssistant,
  setAssistantKey,
  signInChatGPT,
  signOutChatGPT,
} from "@/lib/client";
import type { AssistantInfo, LlmProvider } from "@/lib/types";
import { cn } from "@/lib/utils";

// How the AI features reach an LLM, chosen in the app: an API key (the server
// keeps it in this computer's credential store) or a ChatGPT sign-in that
// answers on the user's ChatGPT plan. The AI answers with the credential the
// user chose: signing out or removing the key in use turns the AI off, and
// another saved credential answers only once the user chooses it here. No
// saved value is ever shown.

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

// Where a user ends the app's access to the ChatGPT plan (OpenAI's guide).
const CHATGPT_SETTINGS = "https://chatgpt.com/settings/usage";

function activeOf(info: AssistantInfo | null): Access | null {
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
  const active = activeOf(info);
  const saved = new Set(info?.saved ?? []);
  const [choice, setChoice] = useState<Access>(active ?? "anthropic");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [signingIn, setSigningIn] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showInfo, setShowInfo] = useState(false);

  // Closing while a sign-in waits cancels it: nothing is saved afterwards.
  const close = () => {
    if (signingIn) void cancelChatGPTSignIn();
    setKey("");
    onClose();
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && (!busy || signingIn)) close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // Run a change; the dialog stays open when there is something to read.
  const act = async (call: () => Promise<AssistantInfo>, stayOpen = false) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const answer = await call();
      setAssistantInfo(answer);
      setKey("");
      if (!stayOpen) onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
      setSigningIn(false);
    }
  };

  const pick = (id: Access) => {
    setChoice(id);
    setKey(""); // a key typed for one provider never goes to another
    setError(null);
    setNotice(null);
  };

  const signIn = (newAccount: boolean) => {
    setSigningIn(true);
    void act(() => signInChatGPT(newAccount));
  };

  const signOut = () =>
    void act(async () => {
      const answer = await signOutChatGPT();
      if (answer.signOut && !answer.signOut.revoked) {
        setNotice(
          "Signed out on this computer. OpenAI did not confirm the end of the session: to be sure, disconnect SWAT+ai in your ChatGPT settings."
        );
      }
      return answer;
    }, true);

  const keyChoice = choice === "chatgpt" ? null : KEYS[choice];
  const isSaved = saved.has(choice);
  const inUse = active === choice;
  const account = info?.chatgptAccount ?? null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 backdrop-blur-sm"
      onMouseDown={(e) => {
        if ((!busy || signingIn) && e.target === e.currentTarget) close();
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
        <p className="mt-1 text-[12px] text-muted-foreground">
          In use: <span className="text-foreground">{describeAssistant(info)}</span>
        </p>
        <div className="mt-4 flex justify-center gap-1.5">
          {CHOICES.map((c) => (
            <Button
              key={c.id}
              size="sm"
              variant={choice === c.id ? "default" : "outline"}
              onClick={() => pick(c.id)}
              disabled={busy}
              title={
                active === c.id ? "In use" : saved.has(c.id) ? "Saved on this computer, not in use" : "Not saved"
              }
            >
              {c.label}
              {saved.has(c.id) ? (
                <span
                  aria-label={active === c.id ? "in use" : "saved"}
                  className={cn(
                    "ml-1 inline-block h-1.5 w-1.5 rounded-full",
                    active === c.id ? "bg-emerald-500" : "bg-muted-foreground/60"
                  )}
                />
              ) : null}
            </Button>
          ))}
        </div>

        {keyChoice ? (
          <>
            <p className="mt-4 text-[12.5px] text-muted-foreground">
              {inUse
                ? `In use: the AI features use your ${keyChoice.name} key, billed to your ${keyChoice.name} account per request.`
                : isSaved
                  ? `A ${keyChoice.name} key is saved on this computer, not in use.`
                  : "The AI features (such as “Detail this warning” in the setup check) need an API key or a ChatGPT sign-in."}{" "}
              The key is kept in this computer&apos;s credential store, not in the project.
            </p>
            <input
              type="password"
              value={key}
              onChange={(e) => setKey(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && key.trim().length >= 8 && keyChoice)
                  void act(() => setAssistantKey(choice as LlmProvider, key.trim()));
              }}
              placeholder={isSaved ? "Replace the saved key" : keyChoice.hint}
              autoFocus
              autoComplete="off"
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
            {signingIn
              ? "Finish the sign-in in the browser window that opened. Cancel stops it."
              : inUse
                ? `In use: the AI features use your ChatGPT plan${info?.model ? ` (${info.model})` : ""}.`
                : isSaved
                  ? "Signed in with ChatGPT on this computer, not in use."
                  : account
                    ? `The AI features use your ChatGPT Plus or Pro plan instead of an API key. The sign-in continues with ${account}, in your browser; the session is kept on this computer, not in the project.`
                    : "The AI features use your ChatGPT Plus or Pro plan instead of an API key. The sign-in opens in your browser; the session is kept on this computer, not in the project."}
          </p>
        )}

        {info?.storeProblem ? (
          <p className="mt-2 flex items-start gap-1.5 text-[12px] text-amber-700 dark:text-amber-300">
            <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            The credential store of this computer cannot be read: {info.storeProblem}
          </p>
        ) : null}
        {notice ? (
          <p className="mt-2 text-[12px] text-amber-700 dark:text-amber-300">
            {notice}{" "}
            <a
              href={CHATGPT_SETTINGS}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-0.5 text-primary underline-offset-2 hover:underline"
            >
              ChatGPT settings
              <ExternalLink className="h-3 w-3" />
            </a>
          </p>
        ) : null}
        {error ? <p className="mt-2 text-[12px] text-destructive">{error}</p> : null}

        <div className="mt-4 flex items-center justify-between gap-2">
          <div className="flex flex-col items-start gap-1">
            {keyChoice && isSaved ? (
              <button
                type="button"
                onClick={() => void act(() => setAssistantKey(choice as LlmProvider, null), true)}
                disabled={busy}
                className="text-[12px] text-muted-foreground underline-offset-2 hover:text-destructive hover:underline"
              >
                Remove this key
              </button>
            ) : null}
            {!keyChoice && isSaved && !signingIn ? (
              <button
                type="button"
                onClick={signOut}
                disabled={busy}
                className="text-[12px] text-muted-foreground underline-offset-2 hover:text-destructive hover:underline"
              >
                Sign out
              </button>
            ) : null}
            {!keyChoice && !isSaved && account && !signingIn ? (
              <button
                type="button"
                onClick={() => signIn(true)}
                disabled={busy}
                className="text-[12px] text-muted-foreground underline-offset-2 hover:text-primary hover:underline"
              >
                Use another ChatGPT account
              </button>
            ) : null}
            {active && !signingIn ? (
              <button
                type="button"
                onClick={() => void act(() => chooseAssistant("off"), true)}
                disabled={busy}
                className="text-[12px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
              >
                Turn the AI off
              </button>
            ) : null}
          </div>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={close} disabled={busy && !signingIn}>
              {notice ? "Close" : "Cancel"}
            </Button>
            {keyChoice ? (
              key.trim().length > 0 || !isSaved || inUse ? (
                <Button
                  size="sm"
                  onClick={() => void act(() => setAssistantKey(choice as LlmProvider, key.trim()))}
                  disabled={busy || key.trim().length < 8}
                  className="gap-1.5"
                >
                  {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                  Save key
                </Button>
              ) : (
                <Button
                  size="sm"
                  onClick={() => void act(() => chooseAssistant(choice))}
                  disabled={busy}
                  className="gap-1.5"
                >
                  {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                  Use this key
                </Button>
              )
            ) : inUse ? null : isSaved ? (
              <Button size="sm" onClick={() => void act(() => chooseAssistant("chatgpt"))} disabled={busy}>
                Use ChatGPT
              </Button>
            ) : (
              <Button size="sm" onClick={() => signIn(false)} disabled={busy} className="gap-1.5">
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
