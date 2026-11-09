import { useEffect, useState } from "react";
import { KeyRound, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { setAssistantInfo } from "@/lib/assistant";
import { setAssistantKey } from "@/lib/client";
import type { AssistantInfo, LlmProvider } from "@/lib/types";
import { cn } from "@/lib/utils";

// The API key of the LLM behind the AI features, given in the app. The
// server keeps it in this computer's credential store and uses it at once.

const PROVIDERS: { id: LlmProvider; label: string; hint: string }[] = [
  { id: "anthropic", label: "Anthropic", hint: "sk-ant-..." },
  { id: "openai", label: "OpenAI", hint: "sk-..." },
];

export default function AssistantKeyDialog({
  info,
  onClose,
}: {
  info: AssistantInfo | null;
  onClose: () => void;
}) {
  const realProvider =
    info?.connected && (info.provider === "anthropic" || info.provider === "openai")
      ? info.provider
      : null;
  const [provider, setProvider] = useState<LlmProvider>(realProvider ?? "anthropic");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onClose]);

  const save = async (value: string | null) => {
    setBusy(true);
    setError(null);
    try {
      setAssistantInfo(await setAssistantKey(provider, value));
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 backdrop-blur-sm"
      onMouseDown={(e) => {
        if (!busy && e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="assistant-key-title"
        className="w-[440px] max-w-[calc(100vw-32px)] rounded-xl border border-border/70 bg-card p-5 shadow-card"
      >
        <div id="assistant-key-title" className="flex items-center gap-2 text-[15px] font-semibold">
          <KeyRound className="h-4 w-4 text-primary" />
          LLM API key
        </div>
        <p className="mt-2 text-[12.5px] text-muted-foreground">
          {realProvider
            ? `The AI features use your ${realProvider === "anthropic" ? "Anthropic" : "OpenAI"} key.`
            : "The AI features (such as “Detail this warning” in the setup check) need an API key."}{" "}
          The key is kept in this computer&apos;s credential store, not in the project.
        </p>
        <div className="mt-4 flex gap-1.5">
          {PROVIDERS.map((p) => (
            <Button
              key={p.id}
              size="sm"
              variant={provider === p.id ? "default" : "outline"}
              onClick={() => setProvider(p.id)}
              disabled={busy}
            >
              {p.label}
            </Button>
          ))}
        </div>
        <input
          type="password"
          value={key}
          onChange={(e) => setKey(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && key.trim().length >= 8) void save(key.trim());
          }}
          placeholder={PROVIDERS.find((p) => p.id === provider)?.hint}
          autoFocus
          disabled={busy}
          aria-label="API key"
          className="mt-3 h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-[12.5px]"
        />
        {error ? <p className="mt-2 text-[12px] text-destructive">{error}</p> : null}
        <div className="mt-4 flex items-center justify-between gap-2">
          <div>
            {realProvider === provider ? (
              <button
                type="button"
                onClick={() => void save(null)}
                disabled={busy}
                className="text-[12px] text-muted-foreground underline-offset-2 hover:text-destructive hover:underline"
              >
                Remove this key
              </button>
            ) : null}
          </div>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button
              size="sm"
              onClick={() => void save(key.trim())}
              disabled={busy || key.trim().length < 8}
              className={cn("gap-1.5")}
            >
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
              Save key
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
