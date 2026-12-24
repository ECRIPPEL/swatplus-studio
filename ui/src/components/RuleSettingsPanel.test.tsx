import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import * as client from "@/lib/client";
import type { RuleSetting, RuleSettings } from "@/lib/types";
import RuleSettingsPanel, { choicesOf } from "./RuleSettingsPanel";

vi.mock("@/lib/client", async (original) => ({
  ...(await original<typeof import("@/lib/client")>()),
  getRuleSettings: vi.fn(),
  saveRuleSettings: vi.fn(),
}));
vi.mock("@/lib/project", () => ({ useProject: () => ({ project: { path: "C:/p" } }) }));

function rule(id: string, origin: RuleSetting["origin"], parameters: [string, number][] = []): RuleSetting {
  return {
    id, origin, originLabel: "", category: "empirical_screening", categoryLabel: "Empirical screening",
    severity: "warning", stages: ["evaluation"], description: `checks ${id}`, caveat: null, enabled: true,
    parameters: parameters.map(([name, value]) => ({ name, label: name, unit: "", default: value, value })),
  };  // prettier-ignore
}
const view: RuleSettings = {
  changed: false,
  rules: [
    rule("wb.gw_ratio", "swatplus_check_editor_original", [["low", 0.22], ["high", 0.69]]),
    rule("setup.files_present", "swatplus_studio"),
  ],
};

async function open() {
  render(<RuleSettingsPanel />);
  await screen.findByText("wb.gw_ratio");
}
const flush = () => act(async () => vi.advanceTimersByTime(600));

describe("Setup Check rules", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(client.getRuleSettings).mockResolvedValue(view);
    vi.mocked(client.saveRuleSettings).mockImplementation(async () => view);
  });

  it("keeps the SWAT+ Editor's rules in a group of their own", async () => {
    await open();
    const editor = screen.getByText("SWAT+ Editor model check").closest("div")!;
    expect(within(editor).getByText("wb.gw_ratio")).toBeTruthy();
    expect(within(editor).queryByText("setup.files_present")).toBeNull();
    expect(screen.getByText("SWAT+ Studio rules")).toBeTruthy();
  });

  it("keeps a rule turned off, even a structural one", async () => {
    await open();
    fireEvent.click(screen.getByLabelText("setup.files_present on"));
    await flush();
    expect(client.saveRuleSettings).toHaveBeenLastCalledWith({
      disabled: ["setup.files_present"],
      thresholds: {},
    });
  });

  it("keeps a changed limit, and only the ones that differ from the default", async () => {
    await open();
    fireEvent.change(screen.getByLabelText("wb.gw_ratio low"), { target: { value: "0.1" } });
    await flush();
    expect(client.saveRuleSettings).toHaveBeenLastCalledWith({
      disabled: [],
      thresholds: { "wb.gw_ratio": { low: 0.1 } },
    });
    expect(screen.getByText("(default 0.22)")).toBeTruthy();
  });

  it("says why the server refused a change", async () => {
    vi.mocked(client.saveRuleSettings).mockRejectedValue(
      new Error("wb.gw_ratio: low (0.9) is above high (0.69)")
    );
    await open();
    fireEvent.change(screen.getByLabelText("wb.gw_ratio low"), { target: { value: "0.9" } });
    await flush();
    expect(await screen.findByText(/Not kept: wb.gw_ratio: low \(0.9\) is above high/)).toBeTruthy();
    // and under the rule itself, where the value was typed
    expect(screen.getByText("Not kept: low (0.9) is above high (0.69)")).toBeTruthy();
  });

  it("sends nothing while nothing changed", async () => {
    await open();
    await flush();
    expect(client.saveRuleSettings).not.toHaveBeenCalled();
    expect(choicesOf(view.rules)).toEqual({ disabled: [], thresholds: {} });
  });
});
