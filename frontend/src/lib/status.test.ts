import { STATUS, statusDef } from "./status";
import { summarize } from "./audit";
import { invalidationFor } from "../live/LiveProvider";

describe("status vocabulary", () => {
  it("covers every value the backend emits, with icon or text", () => {
    for (const v of ["PASSED", "READY", "NOT_READY", "BLOCKED"]) expect(statusDef("gate", v).label).toBeTruthy();
    for (const v of ["pending_approval", "auto_approved", "approved", "executing", "succeeded", "blocked", "failed",
      "rejected", "expired", "superseded"]) expect(STATUS.action[v as keyof typeof STATUS.action]).toBeDefined();
    expect(statusDef("step", "cut").strike).toBe(true);
    expect(statusDef("gate", "UNKNOWN").label).toBe("UNKNOWN");
  });
});

describe("audit summarizer + SSE invalidation", () => {
  it("writes plain words", () => {
    expect(summarize({ event: "gate.passed", data: { gate: "G1", note: "ok" } })).toBe("Checkpoint G1 passed with YES: “ok”.");
    expect(summarize({ event: "something.new", data: {} })).toBe("something new");
  });
  it("invalidates by event prefix and always audit", () => {
    const keys = invalidationFor("action.approved", "p").map((k) => k[0]);
    expect(keys).toEqual(expect.arrayContaining(["audit", "inbox", "actions", "overview"]));
    expect(invalidationFor("state.updated", "p").map((k) => k[0])).toEqual(expect.arrayContaining(["audit", "state"]));
  });
});
