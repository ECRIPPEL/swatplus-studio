// The two groups the rules are shown in, the same in Settings (Setup Check
// rules) and in the Rule catalog: the rules written for this app, and the
// ones that reproduce the SWAT+ Editor's model check.

export type RuleOrigin = "swatplus_studio" | "swatplus_check_editor_original";

export const RULE_GROUPS: { origin: RuleOrigin; title: string; note: string }[] = [
  {
    origin: "swatplus_studio",
    title: "SWAT+ Studio rules",
    note: "Written for this app, from the SWAT+ source code and modelling practice.",
  },
  {
    origin: "swatplus_check_editor_original",
    title: "SWAT+ Editor model check",
    note: "Reproduced from the SWAT+ Editor's model check, with its limits and its texts as the Editor's code has them (some of its texts quote other numbers than the ones it tests).",
  },
];
