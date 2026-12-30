import { describe, expect, it } from "vitest";
import type { AssignmentRow } from "../api/types";
import { checkCost, lines, stepNeeds, waitingText } from "./assignments";

const row = (x: Partial<AssignmentRow>) => ({ status: "todo", owner: "tool", assignment: "locked", held: false, check_ins: 0, last_verdict: "", waiting_on: [], ...x }) as AssignmentRow;

describe("assignments", () => {
  it("says what a step needs next", () => {
    expect(stepNeeds(row({ assignment: "none" }))).toBe("Needs instructions");
    expect(stepNeeds(row({ assignment: "none", owner: "me" }))).toBe("Yours to do");
    expect(stepNeeds(row({ held: true }))).toMatch(/Held/);
    expect(stepNeeds(row({ held: true, last_verdict: "drifting", drifting: true }))).toMatch(/off track/);   // drift matters more than waiting
    expect(stepNeeds(row({ check_ins: 2, last_verdict: "", drifting: true }))).toMatch(/On hold/);   // a new report doesn't end the hold by itself
    expect(stepNeeds(row({ last_verdict: "drifting" }))).toMatch(/accepted/);
    expect(stepNeeds(row({ status: "skipped" }))).toMatch(/Skipped/);
    expect(stepNeeds(row({ check_ins: 1 }))).toMatch(/not checked/);
    expect(stepNeeds(row({ status: "done", last_verdict: "drifting" }))).toBe("Done");
  });
  it("splits lines, names what comes first and prices a report", () => {
    expect(lines(" a \n\n b")).toEqual(["a", "b"]);
    expect(waitingText([{ key: "M1.2", title: "Pick", kind: "step" }, { key: "G1", title: "Scope", kind: "gate" }], 1)).toBe("“Pick”; and 1 more");
    expect(waitingText([{ key: "G1", title: "Scope", kind: "gate" }])).toBe("the checkpoint “Scope”");
    expect(checkCost({ base: 0.1, per_1000_chars: 0.01 }, 5000)).toBeCloseTo(0.15);
  });
});
