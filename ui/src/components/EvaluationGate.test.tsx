import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import * as client from "@/lib/client";
import { EndpointNotImplementedError } from "@/lib/client";
import * as outputs from "@/lib/outputs";
import EvaluationGate from "./EvaluationGate";

vi.mock("@/lib/client", async (original) => ({
  ...(await original<typeof import("@/lib/client")>()),
  getBalanceOptions: vi.fn(),
  getBalance: vi.fn(),
  getGauges: vi.fn(),
  getEtComparison: vi.fn(),
  getLaiCurves: vi.fn(),
}));
vi.mock("@/lib/outputs", () => ({ getOutputFiles: vi.fn() }));

let version = 100;
vi.mock("@/lib/project", () => ({ useProject: () => ({ version }) }));

type Answer = "ok" | "empty" | "absent" | "error";
const steps = {
  balance: () => vi.mocked(client.getBalance),
  gauges: () => vi.mocked(client.getGauges),
  et: () => vi.mocked(client.getEtComparison),
  lai: () => vi.mocked(client.getLaiCurves),
  outputs: () => vi.mocked(outputs.getOutputFiles),
};

function answer(kind: Answer): () => Promise<never> {
  return () => {
    if (kind === "absent") return Promise.reject(new EndpointNotImplementedError("/api/x", "needs observed data"));
    if (kind === "error") return Promise.reject(new Error("/api/x failed: 500 Internal Server Error"));
    return Promise.resolve((kind === "empty" ? [] : [{ any: 1 }]) as never);
  };
}

function given(answers: Record<keyof typeof steps, Answer>) {
  vi.mocked(client.getBalanceOptions).mockImplementation(answer("ok"));
  for (const [name, kind] of Object.entries(answers)) {
    steps[name as keyof typeof steps]().mockImplementation(answer(kind));
  }
}

async function evaluate() {
  render(
    <MemoryRouter>
      <EvaluationGate overline="Step 5 of 5" title="Evaluation" desc="">
        <div>the evaluation screens</div>
      </EvaluationGate>
    </MemoryRouter>
  );
  await userEvent.click(screen.getByRole("button", { name: /evaluate model output/i }));
}

const opened = () => screen.queryByText("the evaluation screens") !== null;

describe("EvaluationGate", () => {
  beforeEach(() => {
    version += 1; // a fresh project version: the gate shows again
  });

  it("opens the screens when every part is computed", async () => {
    given({ balance: "ok", gauges: "ok", et: "ok", lai: "ok", outputs: "ok" });
    await evaluate();
    await waitFor(() => expect(opened()).toBe(true));
  });

  it("opens the screens without observed data or ET (expected absences)", async () => {
    given({ balance: "ok", gauges: "absent", et: "absent", lai: "ok", outputs: "ok" });
    await evaluate();
    await waitFor(() => expect(opened()).toBe(true));
  });

  it("says what failed when four parts fail and one answers, and retries only those", async () => {
    given({ balance: "ok", gauges: "error", et: "error", lai: "error", outputs: "error" });
    await evaluate();
    await screen.findByText(/4 parts could not be computed/i);
    expect(screen.getByText(/Streamflow at the gauges/)).toBeTruthy();
    expect(opened()).toBe(false);
    const balanceCalls = steps.balance().mock.calls.length;
    given({ balance: "ok", gauges: "ok", et: "ok", lai: "ok", outputs: "ok" });
    await userEvent.click(screen.getByRole("button", { name: /retry the failed parts/i }));
    await waitFor(() => expect(opened()).toBe(true));
    expect(steps.balance().mock.calls.length).toBe(balanceCalls); // not asked again
  });

  it("lets the user open the parts that worked", async () => {
    given({ balance: "ok", gauges: "error", et: "absent", lai: "ok", outputs: "ok" });
    await evaluate();
    await screen.findByText(/1 part could not be computed/i);
    await userEvent.click(screen.getByRole("button", { name: /open the evaluation/i }));
    expect(opened()).toBe(true);
  });

  it("says nothing was printed only when nothing was there", async () => {
    given({ balance: "absent", gauges: "absent", et: "absent", lai: "empty", outputs: "empty" });
    await evaluate();
    await screen.findByText(/nothing to evaluate yet/i);
    expect(screen.queryByText(/could not be computed/i)).toBeNull();
  });

  it("does not blame the outputs when the server failed", async () => {
    given({ balance: "error", gauges: "error", et: "error", lai: "error", outputs: "error" });
    await evaluate();
    await screen.findByText(/the evaluation could not be computed/i);
    expect(screen.queryByText(/nothing to evaluate yet/i)).toBeNull();
    expect(screen.queryByText(/Run SWAT\+ first/i)).toBeNull();
  });

  it("names the progress for what it does", async () => {
    given({ balance: "ok", gauges: "ok", et: "ok", lai: "ok", outputs: "ok" });
    steps.lai().mockImplementation(() => new Promise(() => {}));
    await evaluate();
    await screen.findByText(/Evaluating model outputs/);
    expect(screen.queryByText(/Plating/)).toBeNull();
  });
});
