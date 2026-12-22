import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as client from "@/lib/client";
import type { AssistantInfo } from "@/lib/types";
import AssistantKeyDialog from "./AssistantKeyDialog";

vi.mock("@/lib/client", async (original) => ({
  ...(await original<typeof import("@/lib/client")>()),
  setAssistantKey: vi.fn(),
  chooseAssistant: vi.fn(),
  signInChatGPT: vi.fn(),
  cancelChatGPTSignIn: vi.fn(),
  signOutChatGPT: vi.fn(),
}));

function info(changes: Partial<AssistantInfo>): AssistantInfo {
  return {
    connected: true, provider: "openai", model: "gpt-test", use: "api_key",
    saved: ["anthropic", "openai"], choice: "openai", storeProblem: null,
    chatgptAccount: null, verified: false, ...changes,
  };  // prettier-ignore
}
const off = info({ connected: false, provider: null, model: null, use: null, choice: "off" });

describe("LLM access", () => {
  beforeEach(() => {
    vi.mocked(client.chooseAssistant).mockResolvedValue(info({ provider: "anthropic", choice: "anthropic" }));
  });

  it("says who answers and how it is paid, before anything is sent", () => {
    render(<AssistantKeyDialog info={info({})} onClose={() => {}} />);
    expect(screen.getByText("OpenAI API key, billed per request · gpt-test · not used yet")).toBeTruthy();
    expect(screen.getByText(/billed to your OpenAI account per request/)).toBeTruthy();
  });

  it("uses a saved key without typing it again, and never shows it", async () => {
    render(<AssistantKeyDialog info={info({})} onClose={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: /Anthropic API/ }));
    expect(screen.getByText(/key is saved on this computer, not in use/)).toBeTruthy();
    expect((screen.getByLabelText("API key") as HTMLInputElement).value).toBe("");
    await userEvent.click(screen.getByRole("button", { name: "Use this key" }));
    expect(client.chooseAssistant).toHaveBeenCalledWith("anthropic");
  });

  it("clears a typed key when another provider is picked", async () => {
    render(<AssistantKeyDialog info={off} onClose={() => {}} />);
    await userEvent.type(screen.getByLabelText("API key"), "sk-ant-typed-for-anthropic");
    await userEvent.click(screen.getByRole("button", { name: /OpenAI API/ }));
    expect((screen.getByLabelText("API key") as HTMLInputElement).value).toBe("");
    expect(client.setAssistantKey).not.toHaveBeenCalled();
  });

  it("turns the AI off", async () => {
    vi.mocked(client.chooseAssistant).mockResolvedValue(off);
    render(<AssistantKeyDialog info={info({})} onClose={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Turn the AI off" }));
    expect(client.chooseAssistant).toHaveBeenCalledWith("off");
  });

  it("says when OpenAI did not confirm a sign-out, and stays open", async () => {
    vi.mocked(client.signOutChatGPT).mockResolvedValue({ ...off, saved: ["anthropic"], signOut: { revoked: false } });
    const onClose = vi.fn();
    render(
      <AssistantKeyDialog
        info={info({ provider: "chatgpt", use: "plan", saved: ["chatgpt", "anthropic"], choice: "chatgpt" })}
        onClose={onClose}
      />
    );
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByText(/OpenAI did not confirm the end of the session/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /ChatGPT settings/ })).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("cancels a sign-in that waits when the dialog is cancelled", async () => {
    vi.mocked(client.signInChatGPT).mockImplementation(() => new Promise(() => {}));
    const onClose = vi.fn();
    render(<AssistantKeyDialog info={off} onClose={onClose} />);
    await userEvent.click(screen.getByRole("button", { name: /^ChatGPT/ }));
    await userEvent.click(screen.getByRole("button", { name: "Sign in with ChatGPT" }));
    expect(await screen.findByText(/Finish the sign-in in the browser/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(client.cancelChatGPTSignIn).toHaveBeenCalled();
    expect(onClose).toHaveBeenCalled();
  });

  it("continues with the registered ChatGPT account, or registers another", async () => {
    vi.mocked(client.signInChatGPT).mockImplementation(() => new Promise(() => {}));
    render(<AssistantKeyDialog info={{ ...off, chatgptAccount: "someone@example.org" }} onClose={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: /^ChatGPT/ }));
    expect(screen.getByText(/continues with someone@example.org/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Use another ChatGPT account" }));
    expect(client.signInChatGPT).toHaveBeenCalledWith(true);
  });
});
