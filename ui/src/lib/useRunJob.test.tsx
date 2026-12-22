import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, renderHook } from "@testing-library/react";
import * as client from "./client";
import type { RunStatus } from "./types";
import { useRunDraft, DRAFT_DELAY_MS, type KeptDraft } from "./useRunDraft";
import { useRunJob } from "./useRunJob";

vi.mock("./client", async (original) => ({
  ...(await original<typeof import("./client")>()),
  getRunStatus: vi.fn(),
  startRun: vi.fn(),
  stopRun: vi.fn(),
  saveRunDraft: vi.fn(),
}));

const status = (state: RunStatus["state"]) => ({ state }) as RunStatus;

describe("useRunJob", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("polls only while SWAT+ runs", async () => {
    vi.mocked(client.getRunStatus).mockResolvedValue(status("idle"));
    vi.mocked(client.startRun).mockResolvedValue(status("running"));
    const { result } = renderHook(() => useRunJob());
    await act(async () => {});
    expect(result.current.running).toBe(false);
    const before = vi.mocked(client.getRunStatus).mock.calls.length;

    await act(async () => result.current.start({} as never));
    expect(result.current.running).toBe(true);
    vi.mocked(client.getRunStatus).mockResolvedValue(status("done"));
    await act(async () => vi.advanceTimersByTime(1000));
    expect(result.current.status?.state).toBe("done");
    const after = vi.mocked(client.getRunStatus).mock.calls.length;
    await act(async () => vi.advanceTimersByTime(5000));
    expect(vi.mocked(client.getRunStatus).mock.calls.length).toBe(after); // stopped polling
    expect(after).toBe(before + 1);
  });

  it("says why a start failed", async () => {
    vi.mocked(client.getRunStatus).mockResolvedValue(status("idle"));
    vi.mocked(client.startRun).mockRejectedValue(new Error("choose a SWAT+ program"));
    const { result } = renderHook(() => useRunJob());
    await act(async () => result.current.start({} as never));
    expect(result.current.error).toBe("choose a SWAT+ program");
  });
});

describe("useRunDraft", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  function Draft({ draft }: { draft: KeptDraft | null }) {
    useRunDraft(draft);
    return null;
  }
  const draft = (start: string) => ({ start, executable: null }) as unknown as KeptDraft;

  it("keeps a change a moment after it, not the screen as it was read", async () => {
    vi.mocked(client.saveRunDraft).mockResolvedValue(undefined as never);
    const view = render(<Draft draft={null} />);
    view.rerender(<Draft draft={draft("1990-01-01")} />); // as read
    await act(async () => vi.advanceTimersByTime(DRAFT_DELAY_MS * 2));
    expect(client.saveRunDraft).not.toHaveBeenCalled();
    view.rerender(<Draft draft={draft("1991-01-01")} />);
    view.rerender(<Draft draft={draft("1991-01-01")} />); // same choices, new object
    await act(async () => vi.advanceTimersByTime(DRAFT_DELAY_MS));
    expect(client.saveRunDraft).toHaveBeenCalledTimes(1);
  });

  it("keeps a change still waiting when the tab is left", async () => {
    vi.mocked(client.saveRunDraft).mockResolvedValue(undefined as never);
    const view = render(<Draft draft={draft("1990-01-01")} />);
    view.rerender(<Draft draft={draft("1992-01-01")} />);
    view.unmount();
    expect(client.saveRunDraft).toHaveBeenCalledWith(draft("1992-01-01"));
  });
});
