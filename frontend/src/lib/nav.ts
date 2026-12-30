/** Where every page sits in the menu. Page addresses don't change, so links from the server and old bookmarks keep working. */
export type Section = "home" | "plan" | "files" | "ok" | "settings";

const PAGES: Record<string, Section> = {
  "": "home", copm: "home",
  plan: "plan", "plan/build": "plan", assignments: "plan", gates: "plan", jobs: "plan", build: "plan", running: "plan",
  kickoff: "files", "kickoff/findings": "files", "kickoff/search": "files", state: "files", assets: "files",
  approvals: "ok",
  settings: "settings", brain: "settings", connectors: "settings", audit: "settings",
};

const below = (pathname: string) => pathname.replace(/^\/p\/[^/]+\/?/, "").replace(/\/$/, "");

export function sectionOf(pathname: string): Section | undefined {
  const page = below(pathname);
  return PAGES[page] ?? PAGES[page.split("/")[0]];
}

/** The pages inside a section, shown as tabs under its heading. */
export const TABS: Partial<Record<Section, Array<{ path: string; label: string }>>> = {
  plan: [{ path: "plan", label: "Steps" }, { path: "gates", label: "Checkpoints" }, { path: "build", label: "Build it" }, { path: "running", label: "Keep it running" }, { path: "jobs", label: "Big jobs" }],
  files: [{ path: "kickoff", label: "Your files" }, { path: "kickoff/findings", label: "Questions" }, { path: "state", label: "What Co-PM goes by" },
    { path: "assets", label: "Pictures, video and voice" }, { path: "kickoff/search", label: "Search" }],
};

/** The tab a page belongs to. A step and the plan builder are opened from Steps. */
export function tabOf(pathname: string): string {
  const page = below(pathname);
  return page.startsWith("assignments") || page === "plan/build" ? "plan" : page.startsWith("build/") ? "build" : page;
}
