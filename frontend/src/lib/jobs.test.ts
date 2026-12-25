import { describe, expect, it } from "vitest";
import review from "../../../docs/design/fixtures/job_slice_review.json";
import type { JobCard, JobItem } from "../api/types";
import { problems, progress, resumeCanHelp, splitPieces } from "./jobs";

const card = () => JSON.parse(JSON.stringify(review)) as JobCard;

describe("jobs helpers", () => {
  it("splits pasted text on blank lines and gives each piece a unique, safe key", () => {
    expect(splitPieces("one\r\n\r\n\n two\nstill two \n  \n../three")).toEqual([
      { key: "P001", label: "one", text: "one" },
      { key: "P002", label: "two", text: "two\nstill two" },
      { key: "P003", label: "../three", text: "../three" },
    ]);
    expect(splitPieces(" \n\n ")).toEqual([]);
  });

  it("counts progress across both phases", () => {
    expect(progress(card())).toEqual({ total: 45, done: 3, failed: 0, left: 42 });
  });

  it("flags failed test pieces and check objections, but not unstarted pieces of the full run", () => {
    const c = card();
    const items = c.items as JobItem[];
    expect(problems(c, items)).toEqual([]);
    items[0].status = "failed";
    items[1].critic = { passes: false, issues: ["wrong"] };
    expect(problems(c, items).map((i) => i.key)).toEqual(["SH01", "SH02"]);
  });

  it("offers to resume after a budget stop only when the job's own cap still fits a piece", () => {
    const c = card();
    expect(resumeCanHelp(c)).toBe(true);
    c.job.spent = c.job.llm_cap - 0.01;
    expect(resumeCanHelp(c)).toBe(false);
  });
});
