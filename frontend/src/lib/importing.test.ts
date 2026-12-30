import { describe, expect, it } from "vitest";
import { countWords, parts, picked, worthSending } from "./importing";

describe("importing", () => {
  it("leaves installed packages and version control on the computer", () => {
    expect(worthSending("App/node_modules/x/index.js")).toBe(false);
    expect(worthSending("App/.git/config")).toBe(false);
    expect(worthSending("App/.claude/agents/ana.md")).toBe(true);
    expect(worthSending("venv")).toBe(true);            // a file that only shares the name
  });
  it("keeps the folder path of each file", () => {
    const f = new File(["x"], "ana.md");
    Object.defineProperty(f, "webkitRelativePath", { value: "Project/personas/ana.md" });
    expect(picked([f, new File(["y"], "b.md")]).map((p) => p.path)).toEqual(["Project/personas/ana.md", "b.md"]);
  });
  it("splits and counts", () => {
    expect(parts([1, 2, 3, 4, 5], 2)).toEqual([[1, 2], [3, 4], [5]]);
    expect(countWords({ instructions: 1, file: 3, chat: 1 })).toBe("1 set of instructions, 3 files, 1 chat");
  });
});
