// Which LLM answers the AI features, shared by every component that shows
// or uses it: the sidebar's LLM box, the setup check's "Detail" button.
// Giving a key in the app (AssistantKeyDialog) updates them all at once.

import { useEffect, useState } from "react";
import { getAssistantInfo } from "./client";
import type { AssistantInfo } from "./types";

let current: AssistantInfo | null = null;
let requested = false;
const listeners = new Set<(info: AssistantInfo | null) => void>();

function publish(info: AssistantInfo | null): void {
  current = info;
  listeners.forEach((listener) => listener(info));
}

/** Ask the server again (after a project opens, for one). */
export function refreshAssistantInfo(): void {
  requested = true;
  getAssistantInfo().then(publish, () => publish(null));
}

/** Show `info` everywhere (the answer of a key change). */
export function setAssistantInfo(info: AssistantInfo): void {
  publish(info);
}

export function useAssistantInfo(): AssistantInfo | null {
  const [info, setInfo] = useState(current);
  useEffect(() => {
    listeners.add(setInfo);
    if (!requested) refreshAssistantInfo();
    else setInfo(current);
    return () => {
      listeners.delete(setInfo);
    };
  }, []);
  return info;
}

/** Whether a real LLM (not the offline mock) answers. */
export function aiAvailable(info: AssistantInfo | null): boolean {
  if (import.meta.env.VITE_USE_MOCK === "1") return Boolean(info?.connected);
  return Boolean(info?.connected && info.provider !== "mock");
}

const NAMES: Record<string, string> = {
  anthropic: "Anthropic",
  openai: "OpenAI",
  chatgpt: "ChatGPT",
  mock: "Mock assistant",
};

/** A provider's name as the screens write it. */
export function providerName(provider: string | null | undefined): string {
  return provider ? (NAMES[provider] ?? provider) : "No AI";
}

/**
 * Who answers and how it is paid, said before anything is sent: "ChatGPT
 * plan · gpt-5" or "Anthropic API key, billed per request · claude-haiku",
 * with "not used yet" until it has answered once since the app started.
 */
export function describeAssistant(info: AssistantInfo | null): string {
  if (!info?.connected || !info.provider) return "AI off: nothing is sent";
  const name = providerName(info.provider);
  const how =
    info.use === "plan"
      ? `${name} plan`
      : info.use === "api_key"
        ? `${name} API key, billed per request`
        : name;
  const model = info.model ? ` · ${info.model}` : "";
  // A saved credential is known to work once it has answered (no paid call checks it).
  const unchecked = info.use && info.use !== "offline" && !info.verified;
  return `${how}${model}${unchecked ? " · not used yet" : ""}`;
}
