import { sectionOf, TABS, tabOf } from "./nav";

describe("where pages sit in the menu", () => {
  it("puts every page in a section, at its old address", () => {
    const at = (page: string) => sectionOf(`/p/x${page}`);
    expect(["", "/", "/copm"].map(at)).toEqual(["home", "home", "home"]);
    expect(["/plan", "/plan/build", "/assignments", "/assignments/M1.2", "/gates", "/build", "/build/P1", "/running", "/jobs"].map(at)).toEqual(Array(9).fill("plan"));
    expect(["/kickoff", "/kickoff/findings", "/kickoff/search", "/state", "/assets"].map(at)).toEqual(Array(5).fill("files"));
    expect(at("/approvals")).toBe("ok");
    expect(["/settings", "/brain", "/connectors", "/audit"].map(at)).toEqual(Array(4).fill("settings"));
  });
  it("marks the right tab, and every tab is in its own section", () => {
    expect(tabOf("/p/x/assignments/M1.2")).toBe("plan");
    expect(tabOf("/p/x/build/P1")).toBe("build");
    expect(tabOf("/p/x/kickoff/findings")).toBe("kickoff/findings");
    for (const [section, tabs] of Object.entries(TABS)) for (const t of tabs) expect(sectionOf(`/p/x/${t.path}`)).toBe(section);
  });
});
