import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as client from "@/lib/client";
import { forgetAnswers } from "@/lib/findingAnswers";
import type { Finding } from "@/lib/types";
import { FindingAi } from "./SetupCheck";

vi.mock("@/lib/client", async (original) => ({
  ...(await original<typeof import("@/lib/client")>()),
  streamFindingDetail: vi.fn(),
}));
let version = 1;
vi.mock("@/lib/project", () => ({ useProject: () => ({ version }) }));

function finding(id: string, evidence = "cn2 = 120"): Finding {
  return {
    id, ruleId: "hru.cn2", severity: "error", title: "CN2 out of range", evidence,
    location: "cntable.lum", explanation: "", suggestion: "", citations: [],
  };  // prettier-ignore
}

// A stream the test feeds chunk by chunk, then ends.
function controlledStream() {
  let push: (chunk: string) => void = () => {};
  let end: () => void = () => {};
  vi.mocked(client.streamFindingDetail).mockImplementation(
    (_id, onChunk) =>
      new Promise<void>((resolve) => {
        push = onChunk;
        end = resolve;
      })
  );
  return {
    push: (chunk: string) => act(async () => push(chunk)),
    end: () => act(async () => end()),
  };
}

describe("the Setup Check's Ask the AI", () => {
  afterEach(() => {
    forgetAnswers();
    version = 1;
  });

  it("keeps the answer after leaving the tab, even one still arriving", async () => {
    const stream = controlledStream();
    const first = render(<FindingAi finding={finding("f1")} available />);
    await userEvent.click(screen.getByRole("button", { name: /detail this error/i }));
    await stream.push("The curve number ");
    expect(screen.getByText(/The curve number/)).toBeTruthy();

    first.unmount(); // another tab
    await stream.push("is above 100.");
    await stream.end();

    render(<FindingAi finding={finding("f1")} available />);
    expect(screen.getByText("The curve number is above 100.")).toBeTruthy();
    expect(screen.getByRole("button", { name: /ask again/i })).toBeTruthy();
    expect(client.streamFindingDetail).toHaveBeenCalledTimes(1);
  });

  it("keeps each finding's answer apart, and asks again when a finding changed", async () => {
    const stream = controlledStream();
    const view = render(<FindingAi finding={finding("f1")} available />);
    await userEvent.click(screen.getByRole("button", { name: /detail this error/i }));
    await stream.push("About f1.");
    await stream.end();

    view.rerender(<FindingAi finding={finding("f2")} available />);
    expect(screen.queryByText("About f1.")).toBeNull();
    expect(screen.getByRole("button", { name: /detail this error/i })).toBeTruthy();

    view.rerender(<FindingAi finding={finding("f1")} available />);
    expect(screen.getByText("About f1.")).toBeTruthy();

    // After a new check, the same finding with other evidence is a new question.
    view.rerender(<FindingAi finding={finding("f1", "cn2 = 130")} available />);
    expect(screen.queryByText("About f1.")).toBeNull();
  });

  it("does not carry answers into another project", async () => {
    const stream = controlledStream();
    const view = render(<FindingAi finding={finding("f1")} available />);
    await userEvent.click(screen.getByRole("button", { name: /detail this error/i }));
    await stream.push("About f1.");
    await stream.end();
    view.unmount();

    version = 2; // another project opened
    render(<FindingAi finding={finding("f1")} available />);
    expect(screen.queryByText("About f1.")).toBeNull();
  });
});
