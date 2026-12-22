import { describe, expect, it } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { useEndpoint, type EndpointState } from "./useEndpoint";

// A fetcher per key whose answer the test releases when it wants, in any order.
function controlled() {
  const pending = new Map<string, { resolve: (v: string) => void; reject: (e: Error) => void }>();
  const fetch = (key: string) => () =>
    new Promise<string>((resolve, reject) => {
      pending.set(key, { resolve, reject });
    });
  return { fetch, pending };
}

function show(state: EndpointState<string>): string {
  if (state.status === "ready") return `ready:${state.data}`;
  if (state.status === "error") return `error:${state.message}`;
  return state.status;
}

function Probe({
  fetcher,
  k,
  keepPrevious,
}: {
  fetcher: () => Promise<string>;
  k: string;
  keepPrevious?: boolean;
}) {
  const state = useEndpoint(fetcher, k, { keepPrevious });
  return <div data-testid="state">{show(state)}</div>;
}

const text = () => screen.getByTestId("state").textContent;

describe("useEndpoint", () => {
  it("never shows the data of one key under another", async () => {
    const { fetch, pending } = controlled();
    const view = render(<Probe fetcher={fetch("A")} k="A" />);
    await act(async () => pending.get("A")!.resolve("data of A"));
    expect(text()).toBe("ready:data of A");

    view.rerender(<Probe fetcher={fetch("B")} k="B" />);
    // The key changed: loading at once, not A's data under B's name.
    expect(text()).toBe("loading");
    await act(async () => pending.get("B")!.resolve("data of B"));
    expect(text()).toBe("ready:data of B");
  });

  it("ignores a late answer for a key left behind (A, B, A)", async () => {
    const { fetch, pending } = controlled();
    const view = render(<Probe fetcher={fetch("A")} k="A" />);
    const firstA = pending.get("A")!;
    view.rerender(<Probe fetcher={fetch("B")} k="B" />);
    const b = pending.get("B")!;
    view.rerender(<Probe fetcher={fetch("A")} k="A" />);
    const secondA = pending.get("A")!;
    // Answers in the reverse order: B, then the first A, then the second A.
    await act(async () => b.resolve("data of B"));
    expect(text()).toBe("loading");
    await act(async () => firstA.resolve("old A"));
    expect(text()).toBe("loading");
    await act(async () => secondA.resolve("new A"));
    expect(text()).toBe("ready:new A");
  });

  it("reports an error under the key that failed", async () => {
    const { fetch, pending } = controlled();
    const view = render(<Probe fetcher={fetch("A")} k="A" />);
    await act(async () => pending.get("A")!.resolve("data of A"));
    view.rerender(<Probe fetcher={fetch("B")} k="B" />);
    await act(async () => pending.get("B")!.reject(new Error("network error")));
    expect(text()).toBe("error:network error");
  });

  it("keeps the previous data while it reloads, when asked (polling)", async () => {
    const { fetch, pending } = controlled();
    const view = render(<Probe fetcher={fetch("tick 1")} k="tick 1" keepPrevious />);
    await act(async () => pending.get("tick 1")!.resolve("first"));
    view.rerender(<Probe fetcher={fetch("tick 2")} k="tick 2" keepPrevious />);
    expect(text()).toBe("ready:first");
    await act(async () => pending.get("tick 2")!.resolve("second"));
    expect(text()).toBe("ready:second");
  });
});
