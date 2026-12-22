// Run before every test file: unmount what a test rendered, so the next
// test starts from an empty document.
import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

afterEach(() => {
  cleanup();
});

// jsdom has no ResizeObserver, which Recharts' ResponsiveContainer needs.
// A chart under test then has no size and draws nothing, which is enough
// for tests about what the screen says around it.
if (!("ResizeObserver" in globalThis)) {
  class NoResize {
    observe(): void {}
    unobserve(): void {}
    disconnect(): void {}
  }
  (globalThis as { ResizeObserver?: unknown }).ResizeObserver = NoResize;
}
