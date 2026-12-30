import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import brainFx from "@fixtures/brain_status.json";
import draft from "@fixtures/plan_build_draft.json";
import { PlanBuild } from "./PlanBuild";

vi.mock("../components/Shell", () => ({ AppShell: ({ children }: any) => <main>{children}</main> }));

const NO_KEY = '"Could not resolve authentication method. Expected one of api_key, auth_token, or credentials to be set."';
let sent: string[] = [];

function show(connected: boolean, error = NO_KEY, done = 0) {
  const brain = { ...(brainFx as any), enabled: true, connected, key_command: "bash /copm/scripts/add-key.sh" };
  const build = { ...(draft as any), status: "read_review", stage: "read", mode: "documents", proposal: null, brain,
    reading: { total: 4, done, failed: [{ label: "playbook.pdf (part 1 of 2)", error }] },
    coverage: [{ document_id: "a", name: "playbook.pdf", sections: 2, read: 0, state: "not_read" },
      { document_id: "b", name: "photo.png", sections: 0, read: 0, state: "unreadable" }] };
  sent = [];
  vi.stubGlobal("fetch", vi.fn(async (url: unknown, init?: RequestInit) => {
    const u = String(url);
    if (init?.method === "POST") sent.push(`${u.split("/").pop()} ${init.body}`);
    const body = u.includes("plan-builds") ? build : u.endsWith("/brain") ? brain : u.endsWith("/documents") ? [] : { plan: { status: "none" }, steps: [] };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={["/p/x/plan/build"]}>
    <Routes><Route path="/p/:id/plan/build" element={<PlanBuild />} /></Routes></MemoryRouter></QueryClientProvider>);
}
afterEach(() => vi.unstubAllGlobals());

describe("a plan build that couldn't read anything", () => {
  it("without a key: says Claude isn't connected and gives the one next step", async () => {
    show(false);
    expect(await screen.findByText(/isn’t connected to Claude yet/)).toBeInTheDocument();
    expect(screen.getByText(/The files are fine/)).toBeInTheDocument();
    expect(screen.getByText("bash /copm/scripts/add-key.sh")).toBeInTheDocument();
    expect(screen.queryByText(/authentication method/)).toBeNull();
    expect(screen.queryByRole("button", { name: /Try those again|Go on without/ })).toBeNull();
    expect(screen.getByText(/1 file with no text to read/)).toBeInTheDocument();
  });

  it("once there is a key: one button carries on", async () => {
    show(true);
    await userEvent.click(await screen.findByRole("button", { name: /Read my files/ }));
    expect(sent).toEqual(['unread {"retry":true}']);
    expect(screen.queryByText(/isn’t connected to Claude yet/)).toBeNull();
  });

  it("offers to go on without a section only when something was read", async () => {
    show(true, "cut off", 0);
    expect(await screen.findByRole("button", { name: /Try those again/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Go on without/ })).toBeNull();
  });
});
