import { describe, expect, it } from "vitest";
import draft from "@fixtures/plan_build_draft.json";
import type { PlanBuild } from "../api/types";
import { buildingText, isOpen, mediaFiles, suggestedCap, unreadSummary } from "./planBuild";
import { uploadBatches } from "./upload";

const build = (x: Partial<PlanBuild>) => ({ ...(draft as unknown as PlanBuild), ...x });

describe("plan build", () => {
  it("suggests a cap that covers the estimate and what is already spent", () => {
    expect(suggestedCap({ estimate: 0.7741, spent: 0, llm_cap: 0 })).toBe("1.00");
    expect(suggestedCap({ estimate: 0.4, spent: 1.3, llm_cap: 1 })).toBe("2.00");
    expect(suggestedCap({ estimate: 0.1, spent: 0.1, llm_cap: 5 })).toBe("5.00");
  });
  it("names every file that wasn't fully read", () => {
    const c = (name: string, state: string) => ({ document_id: name, name, sections: 1, read: 0, state }) as PlanBuild["coverage"][number];
    expect(unreadSummary([c("a.md", "full")])).toEqual([]);
    const out = unreadSummary([c("a.md", "part"), c("b.md", "not_read"), c("scan.pdf", "unreadable"), c("c.png", "unreadable")]);
    expect(out.map((x) => x.split(": ")[1])).toEqual(["a.md", "b.md", "scan.pdf"]);
    expect(mediaFiles([c("scan.pdf", "unreadable"), c("c.png", "unreadable")])).toEqual(["c.png"]);   // a photo is no problem
  });
  it("says what it is doing, and when a build is still open", () => {
    expect(buildingText(build({ stage: "read", reading: { total: 9, done: 4, failed: [] } }))).toContain("4 of 9");
    expect(buildingText(build({ stage: "write", mode: "research", directions: null }))).toContain("point to");
    expect(buildingText(build({ stage: "write" }))).toBe("Writing the plan.");
    expect([isOpen(null), isOpen(build({ status: "completed" })), isOpen(build({ status: "read_review" }))]).toEqual([false, false, true]);
  });
});

describe("uploads", () => {
  it("splits a big drop without losing or reordering files", () => {
    const files = Array.from({ length: 45 }, (_, i) => ({ size: i === 30 ? 90 * 1024 * 1024 : 1024, i }));
    const out = uploadBatches(files);
    expect(out.flat()).toEqual(files);
    expect(out.every((b) => b.length <= 20)).toBe(true);
    expect(uploadBatches([])).toEqual([]);
  });
});
